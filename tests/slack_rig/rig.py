"""Issue 562 rig: a real Synapse + the real mautrix-slack image + a stand-in Slack, set up by Messenger's own code.

Nothing here talks to the real Slack: the bridge resolves slack.com to tests/slack_rig/fake_slack.py on a private
Docker network and trusts a throwaway CA made for the rig. Every container is named *-562, the network rig-562.

  python tests/slack_rig/rig.py up <bridge image> <root>   new rig (fresh data root made by unified_setup + connector_setup)
  python tests/slack_rig/rig.py login <root>               sign James's Slack in through the bridge's provisioning API
  python tests/slack_rig/rig.py update <bridge image> <root>   connector-init again (this checkout) and restart the bridge
  python tests/slack_rig/rig.py stop <root> | start <bridge image> <root>
  python tests/slack_rig/rig.py send <text> | fail <method> <count> <mode> | drop <refuse seconds>
  python tests/slack_rig/rig.py whoami <root> | texts <root> | info <root> | down
Images: the pinned Synapse from runtipi/docker-compose.yml, `fake-slack-562` (built from this folder on `up`).
"""
import hashlib
import hmac
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = Path(os.environ.get('SRC', HERE.parents[1]))
NET = 'rig-562'
OWNER = '@owner:messenger.internal'


def docker(*args, check=True):
    r = subprocess.run(['docker', *args], capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError('docker ' + ' '.join(args[:3]) + ': ' + r.stderr.strip())
    return r.stdout.strip()


def synapse_image():
    for line in (SRC / 'runtipi' / 'docker-compose.yml').read_text().splitlines():
        if 'element-hq/synapse' in line:
            return line.split('image:', 1)[1].strip()
    raise RuntimeError('no synapse image in the recipe')


def ip(name):
    return docker('inspect', '-f', '{{(index .NetworkSettings.Networks "%s").IPAddress}}' % NET, name)


def http(method, url, body=None, headers=None, timeout=30):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method, headers={'Content-Type': 'application/json', **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw.decode(errors='replace')


def wait(url, seconds=120):
    end = time.time() + seconds
    while time.time() < end:
        try:
            with urllib.request.urlopen(url, timeout=3) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(1)
    raise RuntimeError('not live: ' + url)


def connector_init(root):
    """What the connector-init job runs on a box, with this checkout's code (SRC), in its own process."""
    code = ('import os, sys; sys.path.insert(0, %r); from pathlib import Path; from unittest.mock import patch\n'
            'from unified_setup import setup; from connector_setup import setup_connectors\n'
            'root = Path(%r)\n'
            'if not (root / "unified").exists():\n'
            '    with patch.dict(os.environ, {"TELEGRAM_API_ID": "1", "TELEGRAM_API_HASH": "0" * 32}): setup(root)\n'
            'setup_connectors(root, ("slack",))\n') % (str(SRC), str(root))
    subprocess.run([sys.executable, '-c', code], check=True)


def tls(root):
    d = Path(root) / 'rig-tls'
    if (d / 'slack.pem').exists():
        return d
    d.mkdir(parents=True, exist_ok=True)
    run = lambda *a: subprocess.run(['openssl', *a], check=True, capture_output=True)
    run('req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-keyout', str(d / 'ca.key'), '-out', str(d / 'ca.pem'), '-days', '30', '-subj', '/CN=rig-562 CA')
    run('req', '-newkey', 'rsa:2048', '-nodes', '-keyout', str(d / 'slack.key'), '-out', str(d / 'slack.csr'), '-subj', '/CN=slack.com')
    (d / 'ext').write_text('subjectAltName=DNS:slack.com,DNS:*.slack.com\nbasicConstraints=CA:FALSE\nextendedKeyUsage=serverAuth\n')
    run('x509', '-req', '-in', str(d / 'slack.csr'), '-CA', str(d / 'ca.pem'), '-CAkey', str(d / 'ca.key'), '-CAcreateserial',
        '-out', str(d / 'slack.pem'), '-days', '30', '-extfile', str(d / 'ext'))
    for f in d.iterdir():
        f.chmod(0o644)
    return d


def start(image, root):
    """The recipe's slack service: same entrypoint, read-only, uid 1000-style user, its /data folder."""
    root = Path(root).resolve()
    docker('rm', '-f', 'slack-562', check=False)
    docker('run', '-d', '--name', 'slack-562', '--network', NET, '--network-alias', 'slack', '--user', '%d:%d' % (os.getuid(), os.getgid()),
           '-e', 'TMPDIR=/data/tmp', '-e', 'SSL_CERT_FILE=/tls/ca.pem', '-v', str(tls(root)) + ':/tls:ro', '-v', str(root / 'slack') + ':/data',
           '--read-only', '--tmpfs', '/tmp', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges:true', '--entrypoint', '/bin/sh', image, '-c',
           'until [ -f /data/configured ]; do sleep 2; done; mkdir -p /data/tmp && rm -rf /data/tmp/*; exec /usr/bin/mautrix-slack -c /data/config.yaml')
    wait('http://%s:29335/_matrix/mau/live' % ip('slack-562'))


def stop(root=None):
    docker('stop', '-t', '10', 'slack-562', check=False)


def up(image, root):
    root = Path(root).resolve()
    connector_init(root)
    docker('build', '-q', '-t', 'fake-slack-562', str(HERE))
    docker('network', 'create', NET, check=False)
    docker('rm', '-f', 'matrix-562', 'fakeslack-562', check=False)
    aliases = []
    for host in ('slack.com', 'app.slack.com', 'wss-primary.slack.com', 'wizard562.slack.com', 'edgeapi.slack.com'):
        aliases += ['--network-alias', host]
    docker('run', '-d', '--name', 'fakeslack-562', '--network', NET, *aliases, '-v', str(tls(root)) + ':/tls:ro', 'fake-slack-562')
    docker('run', '-d', '--name', 'matrix-562', '--network', NET, '--network-alias', 'matrix', '--user', '%d:%d' % (os.getuid(), os.getgid()),
           '--read-only', '--tmpfs', '/tmp', '-v', str(root / 'matrix') + ':/data', '--entrypoint', 'python', synapse_image(),
           '-m', 'synapse.app.homeserver', '--config-path', '/data/homeserver.yaml')
    wait('http://%s:8008/_matrix/client/versions' % ip('matrix-562'))
    wait('http://%s:8562/ctl/log' % ip('fakeslack-562'))
    start(image, root)
    owner_token(root)
    return info(root)


def info(root):
    return {'matrix': 'http://%s:8008' % ip('matrix-562'), 'slack': 'http://%s:29335' % ip('slack-562'),
            'fake_slack': 'http://%s:8562' % ip('fakeslack-562'), 'owner_token': owner_token(root)}


def owner_token(root):
    """The owner's Matrix account, registered the way Messenger's engine does (shared-secret HMAC)."""
    root = Path(root)
    tok = root / 'rig-owner-token'
    if tok.exists():
        return tok.read_text()
    keys = json.loads((root / 'unified' / 'secrets.json').read_text())
    base = 'http://%s:8008' % ip('matrix-562')
    _, n = http('GET', base + '/_synapse/admin/v1/register')
    mac = hmac.new(keys['registration'].encode(), b'\x00'.join([n['nonce'].encode(), b'owner', keys['owner_password'].encode(), b'notadmin']), hashlib.sha1).hexdigest()
    code, r = http('POST', base + '/_synapse/admin/v1/register', {'nonce': n['nonce'], 'username': 'owner', 'password': keys['owner_password'], 'admin': False, 'mac': mac})
    if code != 200:
        code, r = http('POST', base + '/_matrix/client/v3/login', {'type': 'm.login.password', 'identifier': {'type': 'm.id.user', 'user': 'owner'}, 'password': keys['owner_password']})
    tok.write_text(r['access_token'])
    return r['access_token']


def prov(root, method, path, body=None):
    secret = json.loads((Path(root) / 'unified' / 'connector-secrets.json').read_text())['slack']['provisioning']
    sep = '&' if '?' in path else '?'
    return http(method, 'http://%s:29335/_matrix/provision/v3%s%suser_id=%s' % (ip('slack-562'), path, sep, OWNER), body,
                {'Authorization': 'Bearer ' + secret}, timeout=60)


def login(root):
    code, step = prov(root, 'POST', '/login/start/token')
    assert code == 200, step
    code, done = prov(root, 'POST', '/login/step/%s/%s/cookies' % (step['login_id'], step['step_id']),
                      {'auth_token': 'xoxc-562-rig', 'cookie_token': 'xoxd-562-rig'})
    assert code == 200 and done.get('type') == 'complete', done
    return done


def whoami(root):
    _, r = prov(root, 'GET', '/whoami')
    return [{'id': l.get('id'), **{k: (l.get('state') or {}).get(k) for k in ('state_event', 'error', 'message')}} for l in (r or {}).get('logins', [])]


def ctl(method, path, body=None):
    return http(method, 'http://%s:8562/ctl/%s' % (ip('fakeslack-562'), path), body)[1]


def texts(root):
    """Every Slack message text in the owner's Matrix rooms (what Messenger reads)."""
    base, h = 'http://%s:8008' % ip('matrix-562'), {'Authorization': 'Bearer ' + owner_token(root)}
    _, rooms = http('GET', base + '/_matrix/client/v3/joined_rooms', headers=h)
    found = []
    for rid in rooms.get('joined_rooms', []):
        _, msgs = http('GET', base + '/_matrix/client/v3/rooms/%s/messages?dir=b&limit=200' % rid, headers=h)
        found += [e['content'].get('body') for e in msgs.get('chunk', []) if e.get('type') == 'm.room.message' and e['sender'].startswith('@slack_')]
    return sorted(t for t in found if t)


def down():
    docker('rm', '-f', 'slack-562', 'matrix-562', 'fakeslack-562', check=False)
    docker('network', 'rm', NET, check=False)


if __name__ == '__main__':
    a = sys.argv[1:]
    out = {
        'up': lambda: up(a[1], a[2]), 'login': lambda: login(a[1]), 'start': lambda: start(a[1], a[2]), 'stop': lambda: stop(),
        'update': lambda: (stop(), connector_init(Path(a[2]).resolve()), start(a[1], a[2])) and None,
        'send': lambda: ctl('POST', 'send', {'text': a[1]}), 'fail': lambda: ctl('POST', 'fail', {'method': a[1], 'count': int(a[2]), 'mode': a[3]}),
        'drop': lambda: ctl('POST', 'drop', {'refuse': float(a[1])}), 'whoami': lambda: whoami(a[1]), 'texts': lambda: texts(a[1]),
        'info': lambda: info(a[1]), 'down': lambda: down(),
    }[a[0]]()
    print(json.dumps(out))
