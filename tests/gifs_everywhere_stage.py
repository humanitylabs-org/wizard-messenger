"""Usage: AGENT_STAGE_DIR=<dir> [NO_TELEGRAM=1] python tests/gifs_everywhere_stage.py <port>, then
node tests/gifs_everywhere_browser.cjs.
Issue 855 staging (switch gifs-everywhere): Telegram GIFs and stickers in every chat. Real ViewServer + real
UnifiedInbox send path and Marmot mirror, with a Telegram chat (Zoe), a WhatsApp chat (Bram), a Signal chat (Sid), a
Slack chat whose bridge publishes room features that take no stickers (Sam) and a Wizard-to-Wizard chat (Ana Wizard).
The Telegram bridge's picker routes (provision) and Matrix (mx) are stand-ins; every Matrix send is appended to
<dir>/sends.jsonl. The stand-in Marmot engine answers like wnd (send_media names the attachment after the file and the
send comes back in the timeline; <dir>/sent.json lists what it got). NO_TELEGRAM=1: the bridge answers as with no
Telegram account (M_FORBIDDEN). Media bytes are generated with ffmpeg. No homeserver, relay or real account.
Writes <dir>/state.json."""
import hashlib, itertools, json, os, subprocess, sys, tempfile, time, urllib.parse
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR') or sys.exit('AGENT_STAGE_DIR required'); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
from web import ViewServer
from unified import UnifiedInbox, fail
from drafts import Drafts
from engine import timeline_attachments

NOW = time.time()
ANA, GROUP = 'a1' * 32, 'aa' * 32
tmp = tempfile.mkdtemp(dir=OUT)
media_dir = os.path.join(tmp, 'gen'); os.makedirs(media_dir)


def ff(name, *args):
    path = os.path.join(media_dir, name)
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', *args, path], check=True)
    return path


cache = os.path.join(tmp, 'unified', 'media-cache'); os.makedirs(cache, exist_ok=True)


def seed(mxc, path, mime):
    for kind in ('full', 'thumb'):
        key = hashlib.sha256((mxc + '|' + kind).encode()).hexdigest()
        with open(path, 'rb') as src, open(os.path.join(cache, key), 'wb') as dst:
            dst.write(src.read())
        open(os.path.join(cache, key + '.type'), 'w').write(mime)


for i, c in enumerate(['red', 'orange', 'yellow', 'green', 'cyan', 'blue', 'purple', 'pink']):
    seed('mxc://messenger.internal/st%d' % i, ff('st%d.webp' % i, '-f', 'lavfi', '-i', 'color=c=%s:s=256x256' % c, '-vf', 'drawbox=x=64:y=64:w=128:h=128:color=white@0.8:t=fill', '-frames:v', '1'), 'image/webp')
    seed('mxc://messenger.internal/gt%d' % i, ff('gt%d.jpg' % i, '-f', 'lavfi', '-i', 'testsrc=s=320x%d' % (180 + 20 * i), '-frames:v', '1'), 'image/jpeg')
# Telegram's GIFs are H.264 MP4; the stage's is VP9 WebM so headless Chromium (no H.264) can draw it in screenshots.
GIF_PATH = ff('g.webm', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:d=2:r=15', '-c:v', 'libvpx-vp9', '-b:v', '300k', '-an')
seed('mxc://messenger.internal/gfull', GIF_PATH, 'video/webm')

STICKERS = [{'id': str(1000 + i), 'kind': 'sticker', 'emoji': e, 'pack': 'Cats', 'mime': 'image/webp', 'w': 512, 'h': 512,
             'thumb': 'mxc://messenger.internal/st%d' % i, 'thumb_mime': 'image/webp'} for i, e in enumerate('😀😺🙀😻😼😽🐱😸')]
GIFS = [{'id': str(-2000 - i), 'kind': 'gif', 'mime': 'video/webm', 'w': 320, 'h': 180 + 20 * i, 'duration': 2000,
         'thumb': 'mxc://messenger.internal/gt%d' % i, 'thumb_mime': 'image/jpeg'} for i in range(8)]


def provision(path, method='GET', body=None, query=None, timeout=65):
    if os.environ.get('NO_TELEGRAM'):
        fail('upstream_rejected', 'Upstream rejected the request (M_FORBIDDEN)', 502)
    if path == '/wizard/stickers':
        return {'recent': STICKERS[:3], 'favorites': STICKERS[3:5], 'packs': [{'short_name': 'Cats', 'title': 'Cats', 'count': 8}]}
    if path == '/wizard/stickers/Cats':
        return {'short_name': 'Cats', 'title': 'Cats', 'stickers': STICKERS}
    if path == '/wizard/gifs':
        return {'items': GIFS, 'next_offset': ''}
    if path.startswith('/wizard/prepare/sticker/'):
        doc = path.rsplit('/', 1)[1]
        i = next(n for n, s in enumerate(STICKERS) if s['id'] == doc)
        return {'url': 'mxc://messenger.internal/st%d' % i, 'emoji': STICKERS[i]['emoji'],
                'info': {'mimetype': 'image/webp', 'w': 256, 'h': 256, 'size': 9000,
                         'fi.mau.bridged_sticker': {'network': 'telegram', 'id': doc, 'emoji': STICKERS[i]['emoji'], 'pack_url': 'https://t.me/addstickers/Cats'}}}
    if path.startswith('/wizard/prepare/gif/'):
        return {'url': 'mxc://messenger.internal/gfull', 'info': {'mimetype': 'video/webm', 'w': 320, 'h': 180, 'size': 40000, 'duration': 2000, 'fi.mau.gif': True}}
    raise AssertionError('unexpected provision ' + path)


# Slack's room says what it takes (bridgev2 com.beeper.room_features): pictures and GIFs, no stickers.
FEATURES = {'!sam': [{'type': 'com.beeper.room_features', 'state_key': '', 'content': {'file': {
    'm.image': {'mime_types': {'image/jpeg': 2, 'image/png': 2, 'image/webp': 2, 'image/gif': 2}},
    'fi.mau.gif': {'mime_types': {'video/mp4': 2, 'video/webm': 2}}, 'm.video': {'mime_types': {'video/mp4': 2, 'video/webm': 2}}}}}]}
SENDS = os.path.join(OUT, 'sends.jsonl'); open(SENDS, 'w').close()
_sent = itertools.count(1)


def mx(path, method='GET', body=None, timeout=15):
    if method == 'GET' and path.endswith('/state'):
        return FEATURES.get(urllib.parse.unquote(path.split('/')[2]), [])
    with open(SENDS, 'a') as f:
        f.write(json.dumps({'path': urllib.parse.unquote(path), 'method': method, 'body': body}) + '\n')
    return {'event_id': '$sent%d' % next(_sent)}


# ---------- the Wizard-to-Wizard chat (stand-in wnd) ----------
TYPES = {'ogg': 'audio/ogg', 'mp4': 'video/mp4', 'webm': 'video/webm', 'png': 'image/png', 'jpg': 'image/jpeg', 'webp': 'image/webp', 'gif': 'image/gif'}
INCOMING_GIF = open(GIF_PATH, 'rb').read()
INCOMING_STICKER = open(os.path.join(media_dir, 'st5.webp'), 'rb').read()
BLOBS = {hashlib.sha256(b).hexdigest(): b for b in (INCOMING_GIF, INCOMING_STICKER)}


def imeta(digest, mime, name):
    return ['imeta', 'url https://blossom.example/' + 'd' * 64, 'm ' + mime, 'filename ' + name, 'plaintext_sha256 ' + digest, 'v encrypted-media-v2']


ROWS = [{'message_id': '01' * 32, 'author': ANA, 'direction': 'received', 'text': 'Send me a GIF!', 'created_at': NOW - 300, 'tags': []},
        {'message_id': '02' * 32, 'author': ANA, 'direction': 'received', 'text': '', 'created_at': NOW - 290,
         'tags': [imeta(hashlib.sha256(INCOMING_GIF).hexdigest(), 'video/webm', 'gif.webm')]},
        {'message_id': '03' * 32, 'author': ANA, 'direction': 'received', 'text': '', 'created_at': NOW - 280,
         'tags': [imeta(hashlib.sha256(INCOMING_STICKER).hexdigest(), 'image/webp', 'sticker.webp')]}]
SENT = []


class Engine(fx.FakeEngine):
    def __init__(self): super().__init__(); self.ready = True
    def dms(self): return {'dms': [{'group_id': GROUP, 'name': '', 'members': [{'member_id': ANA, 'npub': '', 'display_name': 'Ana Wizard'}, {'member_id': fx.KEY}]}]}
    def invites(self): return {'invites': []}
    def messages(self, group, limit=100, **k):
        if group != GROUP:
            return {'messages': []}
        return {'messages': [{'message_id': r['message_id'], 'group_id': group, 'author': r['author'], 'author_name': '', 'direction': r['direction'],
                              'text': r['text'], 'created_at': r['created_at'], 'attachments': timeline_attachments({'media': {'imeta': r['tags']}})} for r in ROWS]}
    def send(self, group, payload):
        mid = hashlib.sha256(payload['request_id'].encode()).hexdigest()
        ROWS.append({'message_id': mid, 'author': fx.KEY, 'direction': 'sent', 'text': payload['text'], 'created_at': time.time(), 'tags': []})
        return {'group_id': group, 'message_ids': [mid], 'published': 1}
    def send_media(self, group, payload):
        mid = hashlib.sha256(payload['request_id'].encode()).hexdigest()
        atts, tags = [], []
        for p in payload['paths']:
            data = open(p, 'rb').read(); digest = hashlib.sha256(data).hexdigest(); name = os.path.basename(p)
            mime = TYPES.get(name.rsplit('.', 1)[-1], 'application/octet-stream')
            BLOBS[digest] = data; atts.append({'sha256': digest, 'mime': mime, 'filename': name}); tags.append(imeta(digest, mime, name))
            SENT.append({'name': name, 'mime': mime, 'size': len(data)})
        with open(os.path.join(OUT, 'sent.json'), 'w') as f: f.write(json.dumps(SENT))
        ROWS.append({'message_id': mid, 'author': fx.KEY, 'direction': 'sent', 'text': payload.get('text') or '', 'created_at': time.time(), 'tags': tags})
        return {'group_id': group, 'message_ids': [mid], 'published': 1, 'attachments': atts}
    def media_download(self, group, digest, output):
        with open(output, 'wb') as f: f.write(BLOBS[digest])
        return {'size': len(BLOBS[digest])}


engine = Engine(); engine.data = tmp
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18855
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
inbox.mx = mx
inbox.matrix_token = lambda: 'staged'
inbox.provision = provision
server.drafts = Drafts(tmp)

people = {'!zoe': ('telegram', 'Zoe', '@telegram_9:messenger.internal'), '!bram': ('whatsapp', 'Bram', '@whatsapp_316123:messenger.internal'),
          '!sid': ('signal', 'Sid', '@signal_77:messenger.internal'), '!sam': ('slack', 'Sam', '@slack_u1:messenger.internal')}
t = [int(NOW * 1000) - 3600000]
ids = {}
for room, (network, name, mxid) in people.items():
    meta = {'network': network, 'kind': 'person', 'label': name, 'names': {mxid: name}}
    with inbox.store.db() as db:
        db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', (room, json.dumps(meta)))
    inbox.rooms[room] = meta
    ident = inbox.store.identity(network, room, name)
    t[0] += 60000
    inbox.ingest(ident, meta, {'event_id': '$' + room[1:], 'type': 'm.room.message', 'sender': mxid, 'origin_server_ts': t[0],
                               'content': {'msgtype': 'm.text', 'body': 'hi from ' + network}})
    ids[name.lower()] = ident['person_id']
inbox.marmot()  # the real Wizard-to-Wizard mirror
ids['ana'] = inbox.store.identity('messenger', GROUP, 'Ana Wizard')['person_id']
token, session = server.auth.create()
state = {'port': port, 'origin': origin, 'cookie': token, 'csrf': session['csrf'], 'data': tmp, 'sends': SENDS,
         'sent': os.path.join(OUT, 'sent.json'), **ids}
with open(os.path.join(OUT, 'state.json'), 'w') as f: f.write(json.dumps(state))
print('ready', flush=True)
server.serve_forever()
