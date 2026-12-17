"""Issue 884: the relays Wizard-to-Wizard chats use, kept on the box and changed in Settings › Wizard chats › Relays.

The default list has two operators (docs/relays.md says why each was chosen), so one operator's outage or shutdown
no longer stops every Wizard chat. The owner may keep up to four. The engine reads the list each time it starts
`wnd` and publishes it as the account's relay lists (kind 10002 and the kind 10050 inbox list).
"""
from __future__ import annotations
import ipaddress
import json
import os
from pathlib import Path
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit
import urllib.request

# Internet Privacy Foundation's EU relay, plus one relay run by someone else in another jurisdiction (docs/relays.md).
DEFAULT_RELAYS = ('wss://relay.eu.whitenoise.chat', 'wss://nostr.21crypto.ch')
MAX_RELAYS = 4
FILE = 'relays.json'


class RelayError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def loopback_allowed():
    return os.environ.get('WN_ALLOW_LOOPBACK_RELAYS') == '1'


def defaults():
    """The default list. MESSENGER_RELAYS (a comma list) still overrides it for test rigs."""
    env = [r.strip() for r in os.environ.get('MESSENGER_RELAYS', '').split(',') if r.strip()]
    return [normalize(r) for r in env][:MAX_RELAYS] if env else list(DEFAULT_RELAYS)


def normalize(url):
    """A relay address as wnd takes it: wss://host[:port][/path], lower-case host, no trailing slash."""
    if not isinstance(url, str) or not url.strip() or len(url) > 200:
        raise RelayError('invalid_relay', 'Type a relay address like wss://relay.example.com')
    url = url.strip()
    if '://' not in url:
        url = 'wss://' + url
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise RelayError('invalid_relay', 'Type a relay address like wss://relay.example.com') from None
    host = (parts.hostname or '').lower()
    if parts.scheme not in ('wss', 'ws') or not host or parts.username or parts.password or parts.query or parts.fragment \
            or any(c.isspace() for c in url):
        raise RelayError('invalid_relay', 'Type a relay address like wss://relay.example.com')
    if parts.scheme == 'ws' and not (loopback_allowed() and _is_loopback(host)):
        raise RelayError('invalid_relay', 'Relays must use wss:// (encrypted)')
    netloc = ('[' + host + ']' if ':' in host else host) + (f':{port}' if port else '')
    return f'{parts.scheme}://{netloc}{parts.path.rstrip("/")}'


def _is_loopback(host):
    if host == 'localhost':
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def clean(relays):
    """Validated, de-duplicated, order kept; between one and MAX_RELAYS."""
    if not isinstance(relays, list):
        raise RelayError('invalid_relay', 'Send the relays as a list')
    out = []
    for relay in relays:
        relay = normalize(relay)
        if relay not in out:
            out.append(relay)
    if not out:
        raise RelayError('relays_empty', 'Keep at least one relay, or Wizard chats cannot reach anyone')
    if len(out) > MAX_RELAYS:
        raise RelayError('relays_full', f'Wizard chats use at most {MAX_RELAYS} relays. Remove one first.')
    return out


def load(data):
    """The owner's list, or the defaults when he never changed it (or the file is unreadable)."""
    try:
        stored = json.loads((Path(data) / FILE).read_text())
        return clean(stored['relays'])
    except (OSError, ValueError, KeyError, TypeError):
        return defaults()


def customized(data):
    return (Path(data) / FILE).exists()


def save(data, relays):
    relays = clean(relays)
    path = Path(data) / FILE
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps({'relays': relays, 'changed_at': int(time.time())}))
    os.chmod(tmp, 0o600)
    tmp.replace(path)
    return relays


def reset(data):
    (Path(data) / FILE).unlink(missing_ok=True)
    return load(data)


def change(data, action, url=None):
    """add / remove / reset, as the Settings page sends them. Returns the new list."""
    current = load(data)
    if action == 'reset':
        return reset(data)
    if action == 'add':
        relay = normalize(url)
        if relay in current:
            return current
        if len(current) >= MAX_RELAYS:
            raise RelayError('relays_full', f'Wizard chats use at most {MAX_RELAYS} relays. Remove one first.')
        return save(data, current + [relay])
    if action == 'remove':
        relay = normalize(url)
        return save(data, [r for r in current if r != relay]) if relay in current else current
    raise RelayError('invalid_relay_action', 'Use add, remove or reset')


# ---------- reachable / unreachable: a live NIP-11 fetch ----------
_probe_cache = {}
_probe_lock = threading.Lock()
PROBE_TTL = 30.0


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _public(host, port):
    """Only addresses on the internet are probed (the owner's page must not reach into the box's own network)."""
    if loopback_allowed() and _is_loopback(host):
        return True
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        return False
    return bool(infos) and all(ipaddress.ip_address(info[4][0]).is_global for info in infos)


def probe(relay, timeout=4.0):
    """{'url','reachable','name','software','nips','error'} from the relay's NIP-11 document."""
    now = time.monotonic()
    with _probe_lock:
        hit = _probe_cache.get(relay)
        if hit and now - hit[0] < PROBE_TTL:
            return dict(hit[1])
    parts = urlsplit(relay)
    http = ('https' if parts.scheme == 'wss' else 'http') + '://' + parts.netloc + (parts.path or '/')
    result = {'url': relay, 'reachable': False, 'name': '', 'software': '', 'nips': [], 'error': ''}
    if not _public(parts.hostname, parts.port or (443 if parts.scheme == 'wss' else 80)):
        result['error'] = 'not found'
    else:
        try:
            opener = urllib.request.build_opener(_NoRedirect)
            request = urllib.request.Request(http, headers={'Accept': 'application/nostr+json', 'User-Agent': 'WizardMessenger'})
            with opener.open(request, timeout=timeout) as response:
                doc = json.loads(response.read(65536))
            if not isinstance(doc, dict):
                raise ValueError('not a relay')
            nips = doc.get('supported_nips')
            nips = nips if isinstance(nips, list) else []
            result.update(reachable=True, name=str(doc.get('name') or '')[:80], software=str(doc.get('software') or '')[:120],
                          nips=[n for n in nips if isinstance(n, int)][:60])
        except Exception as error:  # any failure reads as unreachable, with a short reason
            result['error'] = 'not a relay' if isinstance(error, ValueError) else 'no answer'
    with _probe_lock:
        _probe_cache[relay] = (now, dict(result))
    return result


def probe_all(relays, timeout=4.0):
    with ThreadPoolExecutor(max_workers=max(1, min(len(relays), MAX_RELAYS))) as pool:
        return list(pool.map(lambda r: probe(r, timeout), relays))


def first_reachable(relays):
    """The first relay of the list that answers now, or None when it is the only one or none answers."""
    if len(relays) < 2:
        return None
    # Runs at every wnd start (unlock, recycle, a relay change), so it waits less than the Settings page does.
    return next((r['url'] for r in probe_all(relays, timeout=2.0) if r['reachable']), None)


def forget_probe(relay=None):
    with _probe_lock:
        if relay is None:
            _probe_cache.clear()
        else:
            _probe_cache.pop(relay, None)
