"""Usage: AGENT_STAGE_DIR=<dir> BOX_ROOT=<data dir> SYNAPSE_URL=http://<ip>:8008 python tests/big_files_stage.py <port>
then node tests/big_files_browser.cjs (issue 524).

A REAL Synapse, run the way a box runs it: start it on BOX_ROOT/matrix after `python unified_setup.py` and
`connector_setup.setup_connectors(BOX_ROOT, ['whatsapp', 'signal'])` wrote its config (homeserver.yaml with
max_upload_size, TMPDIR=/data/tmp as runtipi/docker-compose.yml sets it, /tmp a 64 MB tmpfs, 768 MB memory), e.g.

  docker run -d --name syn524 --user $(id -u):$(id -g) --read-only \\
    --tmpfs /tmp:rw,noexec,nosuid,size=64m --memory 768m -e TMPDIR=/data/tmp -v $BOX_ROOT/matrix:/data \\
    --entrypoint /bin/sh <synapse image from runtipi/docker-compose.yml> -c \\
    'mkdir -p /data/tmp && rm -rf /data/tmp/*; exec python -m synapse.app.homeserver --config-path /data/homeserver.yaml'

The stage is the real ViewServer + UnifiedInbox upload, send and media path against that Synapse (no fake Matrix).
It plays each bridge: with the bridge's own appservice token it makes one chat each on Telegram, WhatsApp and Signal
(Signal's room says file max_size 100 MB in com.beeper.room_features, like mautrix-signal; Telegram 2 GB), uploads
the received files to Synapse exactly as a bridge does (POST /_matrix/media/v3/upload as the ghost) and sends them as
m.video / m.file events, which the inbox ingests. Received files (made here, sizes from env, MB):
  BIG_VIDEO_MB (180): a VP9 MP4, moov first, padded with a free box (Playwright's Chromium has no H.264);
  BIG_FILE_MB (1536): random bytes; WA_FILE_MB (60): random bytes, over WhatsApp.
No network account, no bridge binary. Writes <dir>/state.json (cookie, people, rooms, files with sha256, stage pid).
"""
import hashlib, hmac, json, os, subprocess, sys, tempfile, time
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR') or tempfile.mkdtemp(prefix='big-files-stage-'); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
from web import ViewServer
from unified import UnifiedInbox
from drafts import Drafts

BOX = os.environ['BOX_ROOT']
SYN = os.environ['SYNAPSE_URL'].rstrip('/')
FFMPEG = os.environ.get('FFMPEG', 'ffmpeg')
secrets_main = json.load(open(os.path.join(BOX, 'unified', 'secrets.json')))
secrets_conn = json.load(open(os.path.join(BOX, 'unified', 'connector-secrets.json')))
AS = {'telegram': secrets_main['as_token'], 'whatsapp': secrets_conn['whatsapp']['as_token'], 'signal': secrets_conn['signal']['as_token']}
DOMAIN = 'messenger.internal'


def call(path, method='GET', body=None, token=None, user=None, raw=None, ctype='application/json', timeout=600):
    url = SYN + path
    if user:
        url += ('&' if '?' in url else '?') + urlencode({'user_id': user})
    headers = {'Content-Type': ctype}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    if hasattr(raw, 'read'):
        headers['Content-Length'] = str(os.fstat(raw.fileno()).st_size)
    with urlopen(Request(url, data=data, method=method, headers=headers), timeout=timeout) as r:
        return json.load(r)


def owner_token():
    try:
        nonce = call('/_synapse/admin/v1/register')['nonce']
        mac = hmac.new(secrets_main['registration'].encode(), '\0'.join([nonce, 'owner', secrets_main['owner_password'], 'notadmin']).encode(), hashlib.sha1).hexdigest()
        return call('/_synapse/admin/v1/register', 'POST', {'nonce': nonce, 'username': 'owner', 'password': secrets_main['owner_password'], 'admin': False, 'mac': mac})['access_token']
    except Exception:  # already registered
        return call('/_matrix/client/v3/login', 'POST', {'type': 'm.login.password', 'identifier': {'type': 'm.id.user', 'user': '@owner:' + DOMAIN},
                                                         'password': secrets_main['owner_password']})['access_token']


def ghost(network, local):
    mxid = '@%s_%s:%s' % (network, local, DOMAIN)
    try:
        call('/_matrix/client/v3/register', 'POST', {'type': 'm.login.application_service', 'username': '%s_%s' % (network, local)}, AS[network])
    except Exception:
        pass
    return mxid


def make(path, mb, video=False):
    size = mb * 1048576
    if os.path.exists(path) and os.path.getsize(path) == size:
        return path
    if video:
        clip = path + '.clip.mp4'
        subprocess.run([FFMPEG, '-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:d=60:r=24', '-f', 'lavfi',
                        '-i', 'sine=f=440:d=60', '-c:v', 'libvpx-vp9', '-b:v', '1500k', '-deadline', 'realtime', '-cpu-used', '8', '-c:a', 'libopus',
                        '-shortest', '-movflags', '+faststart', clip], check=True)
        head = open(clip, 'rb').read()
        os.unlink(clip)
        pad = size - len(head)
        with open(path, 'wb') as f:  # moov first, then mdat, then one free box up to the size (players skip it)
            f.write(head)
            f.write(pad.to_bytes(4, 'big') + b'free')
            left = pad - 8
            while left:
                n = min(left, 8 << 20); f.write(b'\0' * n); left -= n
    else:
        with open(path, 'wb') as f:
            left = size
            while left:
                n = min(left, 8 << 20); f.write(os.urandom(n)); left -= n
    return path


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(8 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


engine = fx.FakeEngine(); engine.ready = True
engine.dms = lambda: {'dms': []}; engine.invites = lambda: {'invites': []}; engine.messages = lambda *a, **k: {'messages': []}
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18524
origin = 'http://127.0.0.1:%d' % port
data_dir = tempfile.mkdtemp(dir=OUT); engine.data = data_dir
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(data_dir, engine); server.unified = inbox
server.drafts = Drafts(data_dir)
token = owner_token()
inbox.matrix = SYN
inbox.matrix_token = lambda: token
inbox.owner = '@owner:' + DOMAIN

FEATURES = {'telegram': 2 * 1024 ** 3, 'whatsapp': 2000 * 1024 ** 2, 'signal': 100 * 1024 ** 2}
CHATS = {'telegram': ('zoe', 'Zoe (Telegram)'), 'whatsapp': ('bram', 'Bram (WhatsApp)'), 'signal': ('sam', 'Sam (Signal)')}
people, rooms, ghosts = {}, {}, {}
for network, (local, name) in CHATS.items():
    who = ghosts[network] = ghost(network, local)
    room = call('/_matrix/client/v3/createRoom', 'POST', {'preset': 'private_chat', 'is_direct': True, 'name': name, 'invite': ['@owner:' + DOMAIN],
                'initial_state': [{'type': 'm.bridge', 'state_key': network, 'content': {'protocol': {'id': network}, 'com.beeper.room_type.v2': 'dm'}},
                                  {'type': 'com.beeper.room_features', 'state_key': '', 'content': {'file': {
                                      t: {'max_size': FEATURES[network]} for t in ('m.file', 'm.video', 'm.image', 'm.audio')}}}]},
                AS[network], who)['room_id']
    call('/_matrix/client/v3/join/' + quote(room, safe=''), 'POST', {}, token)
    rooms[network] = room
    ident = inbox.store.identity(network, room, name)
    meta = {'network': network, 'kind': 'person', 'label': name, 'names': {who: name}}
    with inbox.store.db() as db:
        db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', (room, json.dumps(meta)))
    inbox.rooms[room] = meta
    people[network] = ident['person_id']
    hello = call('/_matrix/client/v3/rooms/%s/send/m.room.message/%s' % (quote(room, safe=''), 'hi' + str(time.time_ns())), 'PUT',
                 {'msgtype': 'm.text', 'body': 'sending you the big ones'}, AS[network], who)['event_id']
    inbox.ingest(ident, meta, call('/_matrix/client/v3/rooms/%s/event/%s' % (quote(room, safe=''), quote(hello, safe='')), token=token))

files = {}


def receive(network, path, name, msgtype, mime):
    """What a bridge does with a file from the network: upload it to Synapse as the ghost, send it as an event."""
    who = ghosts[network]
    started = time.time()
    size = os.path.getsize(path)
    limit = call('/_matrix/client/v1/media/config', token=AS[network], user=who).get('m.upload.size') or 0
    if size > limit:
        # What mautrix-go does when the homeserver's limit is lower (UploadMediaStream -> ErrMediaTooLarge): no upload,
        # and mautrix-telegram posts this notice instead of the file (tomatrix.go). Only an old homeserver.yaml gets here.
        content = {'msgtype': 'm.notice', 'body': 'Too large file %s (%.2f MiB)' % (name, size / 1024 / 1024)}
        mxc, took = None, 0
    else:
        with open(path, 'rb') as f:
            mxc = call('/_matrix/media/v3/upload?' + urlencode({'filename': name}), 'POST', token=AS[network], user=who, raw=f, ctype=mime)['content_uri']
        took = time.time() - started
        content = {'msgtype': msgtype, 'body': name, 'filename': name, 'url': mxc, 'info': {'mimetype': mime, 'size': size}}
    if msgtype == 'm.video' and mxc:
        content['info'].update(w=640, h=360, duration=60000)
    event_id = call('/_matrix/client/v3/rooms/%s/send/m.room.message/%s' % (quote(rooms[network], safe=''), 'in' + str(time.time_ns())), 'PUT', content,
                    AS[network], who)['event_id']
    event = call('/_matrix/client/v3/rooms/%s/event/%s' % (quote(rooms[network], safe=''), quote(event_id, safe='')), token=token)
    inbox.ingest(inbox.store.identity(network, rooms[network], CHATS[network][1]), inbox.rooms[rooms[network]], event)
    files[name] = {'network': network, 'size': size, 'sha256': sha(path), 'mxc': mxc, 'event': event_id, 'synapse_upload_s': round(took, 1)}
    print('received %s %s (%d bytes) in %.1fs%s' % (network, name, size, took, '' if mxc else ': over the homeserver limit %d, a notice' % limit), flush=True)


receive('telegram', make(os.path.join(OUT, 'big-video.mp4'), int(os.environ.get('BIG_VIDEO_MB', '180')), video=True),
        'Bitcoin Bold Case - X long cut (noir gold).mp4', 'm.video', 'video/mp4')
receive('telegram', make(os.path.join(OUT, 'big-file.bin'), int(os.environ.get('BIG_FILE_MB', '1536'))), 'archive-1.5GB.zip', 'm.file', 'application/zip')
receive('whatsapp', make(os.path.join(OUT, 'wa-file.bin'), int(os.environ.get('WA_FILE_MB', '60'))), 'scan-60MB.pdf', 'm.file', 'application/pdf')

cookie, session = server.auth.create()
state = {'port': port, 'origin': origin, 'cookie': cookie, 'people': people, 'rooms': rooms, 'files': files, 'pid': os.getpid(),
         'synapse': SYN, 'owner_token': token, 'out': OUT}
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps(state))
print('ready', flush=True)
server.serve_forever()
