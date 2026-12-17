"""Issue 886: where photos, voice notes and files from Wizard-to-Wizard chats are uploaded (already encrypted).

The default is the AI Wizards media server (`https://blossom.aiwizards.com`, DECISIONS #87), which deletes blobs
after 30 days, never MDK's three public defaults. `MESSENGER_MEDIA_SERVERS` (comma list) overrides the default for
test rigs. The owner may pick his own Blossom server in Settings › Wizard chats › Media server; it is kept in
`/data/media-servers.json`. `check()` proves a server answers BUD-01 (HEAD/GET by hash) and BUD-02 (upload with a
kind-24242 auth event) by uploading a small random blob from a throwaway key, reading it back and deleting it.
"""
from __future__ import annotations
import base64
import hashlib
import ipaddress
import json
import os
import secrets
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_SERVERS = ('https://blossom.aiwizards.com',)
FILE = 'media-servers.json'
INVALID = 'Type a media server address like https://blossom.example.com'


class MediaServerError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def loopback_allowed():
    # Same test-rig knob as the relays (and wnd's loopback blob endpoints): never set on an owner's box.
    return os.environ.get('WN_ALLOW_LOOPBACK_RELAYS') == '1'


def _is_loopback(host):
    if host == 'localhost':
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def normalize(url):
    """https://host[:port][/path], lower-case host, no trailing slash, no query or credentials."""
    if not isinstance(url, str) or not url.strip() or len(url) > 200:
        raise MediaServerError('invalid_media_server', INVALID)
    url = url.strip()
    if '://' not in url:
        url = 'https://' + url
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise MediaServerError('invalid_media_server', INVALID) from None
    host = (parts.hostname or '').lower()
    if parts.scheme not in ('https', 'http') or not host or parts.username or parts.password or parts.query \
            or parts.fragment or any(c.isspace() for c in url):
        raise MediaServerError('invalid_media_server', INVALID)
    if parts.scheme == 'http' and not (loopback_allowed() and _is_loopback(host)):
        raise MediaServerError('invalid_media_server', 'Media servers must use https:// (encrypted)')
    netloc = ('[' + host + ']' if ':' in host else host) + (f':{port}' if port else '')
    return f'{parts.scheme}://{netloc}{parts.path.rstrip("/")}'


def defaults():
    env = [s.strip() for s in os.environ.get('MESSENGER_MEDIA_SERVERS', '').split(',') if s.strip()]
    out = []
    for server in (env or DEFAULT_SERVERS):
        server = normalize(server)
        if server not in out:
            out.append(server)
    return out


def load(data):
    """The servers new uploads go to: the owner's own server, or the defaults when he never chose one."""
    try:
        return [normalize(json.loads((Path(data) / FILE).read_text())['server'])]
    except (OSError, ValueError, KeyError, TypeError):
        return defaults()


def customized(data):
    return (Path(data) / FILE).exists()


def save(data, server):
    server = normalize(server)
    path = Path(data) / FILE
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps({'server': server, 'changed_at': int(time.time())}))
    os.chmod(tmp, 0o600)
    tmp.replace(path)
    return [server]


def reset(data):
    (Path(data) / FILE).unlink(missing_ok=True)
    return load(data)


# ---------- BIP-340 Schnorr, only to sign the throwaway Blossom auth events of check() ----------
_P = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F
_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
_G = (0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798,
      0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8)


def _add(a, b):
    if a is None: return b
    if b is None: return a
    if a[0] == b[0] and (a[1] + b[1]) % _P == 0: return None
    if a == b: lam = 3 * a[0] * a[0] * pow(2 * a[1], -1, _P) % _P
    else: lam = (b[1] - a[1]) * pow(b[0] - a[0], -1, _P) % _P
    x = (lam * lam - a[0] - b[0]) % _P
    return x, (lam * (a[0] - x) - a[1]) % _P


def _mul(k, point=_G):
    out = None
    while k:
        if k & 1: out = _add(out, point)
        point, k = _add(point, point), k >> 1
    return out


def _tagged(tag, data):
    t = hashlib.sha256(tag.encode()).digest()
    return hashlib.sha256(t + t + data).digest()


def public_key(secret):
    point = _mul(int.from_bytes(secret, 'big'))
    assert point is not None
    return point[0].to_bytes(32, 'big')


def sign(secret, message, aux=None):
    d0 = int.from_bytes(secret, 'big')
    if not 0 < d0 < _N: raise ValueError('bad key')
    pub = _mul(d0)
    assert pub is not None
    d = d0 if pub[1] % 2 == 0 else _N - d0
    px = pub[0].to_bytes(32, 'big')
    t = (d ^ int.from_bytes(_tagged('BIP0340/aux', aux if aux is not None else secrets.token_bytes(32)), 'big')).to_bytes(32, 'big')
    k0 = int.from_bytes(_tagged('BIP0340/nonce', t + px + message), 'big') % _N
    if k0 == 0: raise ValueError('bad nonce')
    r = _mul(k0)
    assert r is not None
    k = k0 if r[1] % 2 == 0 else _N - k0
    rx = r[0].to_bytes(32, 'big')
    e = int.from_bytes(_tagged('BIP0340/challenge', rx + px + message), 'big') % _N
    return rx + ((k + e * d) % _N).to_bytes(32, 'big')


def auth_header(secret, verb, sha256, now=None):
    """`Authorization: Nostr <base64 kind-24242 event>` for one BUD-02 upload or delete of `sha256`."""
    now = int(now or time.time())
    event = {'pubkey': public_key(secret).hex(), 'created_at': now, 'kind': 24242,
             'tags': [['t', verb], ['x', sha256], ['expiration', str(now + 300)]], 'content': 'Wizard Messenger media server check'}
    serial = json.dumps([0, event['pubkey'], event['created_at'], event['kind'], event['tags'], event['content']],
                        separators=(',', ':'), ensure_ascii=False).encode()
    event['id'] = hashlib.sha256(serial).hexdigest()
    event['sig'] = sign(secret, bytes.fromhex(event['id'])).hex()
    return 'Nostr ' + base64.b64encode(json.dumps(event).encode()).decode()


# ---------- Test: does this server take and give back encrypted media? ----------
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _public(host, port):
    """Only servers on the internet are checked (the owner's page must not reach into the box's own network)."""
    if loopback_allowed() and _is_loopback(host):
        return True
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        return False
    return bool(infos) and all(ipaddress.ip_address(info[4][0]).is_global for info in infos)


def _request(url, method, body=None, headers=None, timeout=8.0):
    request = urllib.request.Request(url, data=body, method=method, headers={'User-Agent': 'WizardMessenger', **(headers or {})})
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=timeout) as response:
            return response.status, response.read(1 << 16) if method != 'HEAD' else b''
    except urllib.error.HTTPError as error:
        return error.code, error.read(4096) if method != 'HEAD' else b''


def check(server, timeout=8.0):
    """{'server','ok','error'}: a random 512-byte blob, sent the way wnd sends encrypted media
    (application/octet-stream), must upload, come back byte for byte by its hash, and is deleted afterwards."""
    server = normalize(server)
    parts = urlsplit(server)
    result = {'server': server, 'ok': False, 'error': ''}
    if not _public(parts.hostname, parts.port or (443 if parts.scheme == 'https' else 80)):
        result['error'] = 'Server not found'
        return result
    blob = secrets.token_bytes(512)
    digest = hashlib.sha256(blob).hexdigest()
    key = secrets.token_bytes(32)
    try:
        status, _ = _request(f'{server}/{secrets.token_hex(32)}', 'HEAD', timeout=timeout)
        if status not in (200, 404):
            result['error'] = f'Not a Blossom server (HEAD answered {status})'
            return result
        status, body = _request(f'{server}/upload', 'PUT', blob, {
            'Authorization': auth_header(key, 'upload', digest), 'X-SHA-256': digest,
            'Content-Type': 'application/octet-stream', 'Content-Length': str(len(blob))}, timeout)
        if not 200 <= status < 300:
            try: said = json.loads(body); reason = str(said.get('error') or said.get('message') or '')
            except Exception: reason = body.decode('utf-8', 'replace').strip()
            reason = ' '.join(reason.split())[:120]
            result['error'] = f'Upload refused ({status}' + (': ' + reason if reason else '') + ')'
            return result
        status, back = _request(f'{server}/{digest}', 'GET', timeout=timeout)
        if status != 200 or hashlib.sha256(back).hexdigest() != digest:
            result['error'] = 'The upload could not be read back'
            return result
        result['ok'] = True
        try: _request(f'{server}/{digest}', 'DELETE', None, {'Authorization': auth_header(key, 'delete', digest)}, timeout)
        except Exception: pass  # best effort: the test blob is random bytes either way
    except (OSError, ValueError) as error:
        result['error'] = 'No answer' if not isinstance(error, ValueError) else 'Not a Blossom server'
    return result
