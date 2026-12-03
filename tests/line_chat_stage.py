"""Usage: AGENT_STAGE_DIR=<dir> python tests/line_chat_stage.py <port>, then node tests/line_chat_browser.cjs.
Disposable staging for issue 598 (opening a LINE chat crashed the phone app): real ViewServer + real UnifiedInbox store,
LINE chats fed through the real ingest path with every message kind the LINE bridge (beeper/line pkg/connector/handlers)
emits: text, inline-emoji text (formatted <img> sticons), static and animated (APNG) stickers sent as m.image with no
size, photos with no size (one an album of three), a video with no thumbnail, a voice message (audio.m4a), a file, a
shared-contact .vcf, a location, notices (flex, call, post, contact, location unavailable, decrypt failure), LINE
picture reactions, a reply and one unknown event; plus a long LINE group history. Media bytes are generated with
ffmpeg and pre-seeded into the media cache: no homeserver, no bridge, no real account. Writes <dir>/state.json."""
import hashlib, itertools, json, os, subprocess, sys, tempfile, time
from unittest.mock import Mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR') or tempfile.mkdtemp(prefix='line-chat-stage-'); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
from web import ViewServer
from unified import UnifiedInbox
from drafts import Drafts

LONG = int(os.environ.get('LINE_STAGE_LONG', '1500'))


class Engine(fx.FakeEngine):
    def __init__(self): super().__init__(); self.ready = True
    def dms(self): return {'dms': []}
    def invites(self): return {'invites': []}
    def messages(self, *a, **k): return {'messages': []}


tmp = tempfile.mkdtemp(dir=OUT)
engine = Engine(); engine.data = tmp
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18598
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
_sent = itertools.count(1)
inbox.mx = Mock(side_effect=lambda *a, **k: {'event_id': '$sent%d' % next(_sent)})
inbox.matrix_token = lambda: 'staged'
server.drafts = Drafts(tmp)

# ---- synthetic media, seeded into the cache the media endpoint reads ----
media_dir = os.path.join(tmp, 'gen'); os.makedirs(media_dir)
def ff(name, *args):
    path = os.path.join(media_dir, name)
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', *args, path], check=True)
    return path
files = {
    'photo': ff('photo.jpg', '-f', 'lavfi', '-i', 'smptebars=s=1600x1200', '-frames:v', '1'),
    'photo_thumb': ff('photo_thumb.jpg', '-f', 'lavfi', '-i', 'smptebars=s=400x300', '-frames:v', '1'),
    'sticker': ff('sticker.png', '-f', 'lavfi', '-i', 'testsrc=s=370x320', '-frames:v', '1'),
    'apng': ff('sticker_animation.png', '-f', 'lavfi', '-i', 'testsrc=s=320x270:d=2:r=20', '-plays', '0', '-f', 'apng'),
    'emoji': ff('emoji.png', '-f', 'lavfi', '-i', 'color=c=yellow:s=180x180', '-frames:v', '1'),
    'video': ff('video.mp4', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:d=3:r=25', '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-an'),
    'audio': ff('audio.m4a', '-f', 'lavfi', '-i', 'sine=f=440:d=3', '-c:a', 'aac'),
}
pdf = os.path.join(media_dir, 'menu.pdf'); open(pdf, 'wb').write(b'%PDF-1.4\n%staged\n')
vcf = os.path.join(media_dir, 'Aiko.vcf'); open(vcf, 'w').write('BEGIN:VCARD\nVERSION:3.0\nFN:Aiko\nEND:VCARD\n')
cache = os.path.join(tmp, 'unified', 'media-cache'); os.makedirs(cache, exist_ok=True)
def seed(mxc, path, kind='full', mime=None):
    key = hashlib.sha256((mxc + '|' + kind).encode()).hexdigest()
    with open(path, 'rb') as src, open(os.path.join(cache, key), 'wb') as dst:
        dst.write(src.read())
    if mime:
        open(os.path.join(cache, key + '.type'), 'w').write(mime)
H = 'mxc://messenger.internal/'
for name, path, mime, thumb in [('photo', files['photo'], 'image/jpeg', files['photo_thumb']),
                                ('sticker', files['sticker'], 'image/png', files['sticker']),
                                ('apng', files['apng'], 'image/png', files['apng']),
                                ('emoji', files['emoji'], 'image/png', files['emoji']),
                                ('video', files['video'], 'video/mp4', None), ('audio', files['audio'], 'audio/mp4', None),
                                ('pdf', pdf, 'application/pdf', None), ('vcf', vcf, 'text/vcard', None)]:
    seed(H + name, path, mime=mime)
    if thumb:
        seed(H + name, thumb, 'thumb', 'image/jpeg' if thumb.endswith('.jpg') else 'image/png')
for i in range(3):
    seed(H + 'album%d' % i, files['photo'], mime='image/jpeg'); seed(H + 'album%d' % i, files['photo_thumb'], 'thumb', 'image/jpeg')

# ---- chats ----
AIKO, KEN, OWNER = '@line_u1a2b3c:messenger.internal', '@line_u4d5e6f:messenger.internal', '@owner:messenger.internal'
aiko = inbox.store.identity('line', '!aiko', 'Aiko')
group = inbox.store.identity('line', '!trip', 'Kyoto trip', 'group')
wa = inbox.store.identity('whatsapp', '!bram', 'Bram')
metas = {
    '!aiko': {'network': 'line', 'kind': 'person', 'label': 'Aiko', 'names': {AIKO: 'Aiko'}},
    '!trip': {'network': 'line', 'kind': 'group', 'label': 'Kyoto trip', 'names': {AIKO: 'Aiko', KEN: 'Ken', OWNER: 'James'}},
    '!bram': {'network': 'whatsapp', 'kind': 'person', 'label': 'Bram', 'names': {'@whatsapp_316:messenger.internal': 'Bram'}},
}
with inbox.store.db() as db:
    for room, meta in metas.items():
        db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', (room, json.dumps(meta)))
inbox.rooms.update(metas)
now = int(time.time() * 1000)
t = [now - 2 * 86400000]
def ev(eid, content, sender=AIKO, etype='m.room.message', step=60000):
    t[0] += step
    return {'event_id': eid, 'type': etype, 'sender': sender, 'origin_server_ts': t[0], 'content': content}
def put(identity, room, *events):
    for e in events:
        inbox.ingest(identity, metas[room], e)

LINE_KINDS = [  # (event id, content, sender, event type): what beeper/line's handlers send, one of each
    ('$text', {'msgtype': 'm.text', 'body': 'おはよう! Are we still on for Saturday?'}, AIKO, 'm.room.message'),
    ('$sticon', {'msgtype': 'm.text', 'body': 'see you (emoji) soon', 'format': 'org.matrix.custom.html',
                 'formatted_body': 'see you <img data-mx-emoticon src="%semoji" alt="(emoji)" height="32"> soon' % H}, AIKO, 'm.room.message'),
    ('$sticker', {'msgtype': 'm.image', 'body': 'sticker.png', 'url': H + 'sticker', 'info': {'mimetype': 'image/png', 'size': 20000}}, AIKO, 'm.room.message'),
    ('$apng', {'msgtype': 'm.image', 'body': 'sticker.png', 'url': H + 'apng', 'info': {'mimetype': 'image/png', 'size': 90000}}, AIKO, 'm.room.message'),
    ('$sticker-text', {'msgtype': 'm.text', 'body': '[Sticker]'}, AIKO, 'm.room.message'),
    ('$emoji-image', {'msgtype': 'm.image', 'body': 'emoji.png', 'url': H + 'emoji', 'info': {'mimetype': 'image/png', 'size': 3000}}, AIKO, 'm.room.message'),
    ('$photo', {'msgtype': 'm.image', 'body': 'image.jpg', 'url': H + 'photo'}, AIKO, 'm.room.message'),
    ('$video', {'msgtype': 'm.video', 'body': 'video.mp4', 'url': H + 'video', 'info': {'mimetype': 'video/mp4', 'size': 200000}}, AIKO, 'm.room.message'),
    ('$audio', {'msgtype': 'm.audio', 'body': 'audio.m4a', 'url': H + 'audio', 'info': {'mimetype': 'audio/mp4', 'size': 30000, 'duration': 3000}}, AIKO, 'm.room.message'),
    ('$file', {'msgtype': 'm.file', 'body': 'menu.pdf', 'filename': 'menu.pdf', 'url': H + 'pdf', 'info': {'mimetype': 'application/pdf', 'size': 18}}, AIKO, 'm.room.message'),
    ('$vcard', {'msgtype': 'm.file', 'body': 'Aiko.vcf', 'filename': 'Aiko.vcf', 'url': H + 'vcf', 'info': {'mimetype': 'text/vcard', 'size': 50}}, AIKO, 'm.room.message'),
    ('$contact', {'msgtype': 'm.notice', 'body': 'LINE contact shared: Ken. Open LINE to add them.'}, AIKO, 'm.room.message'),
    ('$location', {'msgtype': 'm.location', 'body': 'Fushimi Inari\n68 Fukakusa\nhttps://maps.google.com/maps?q=34.967140%2C135.772673', 'geo_uri': 'geo:34.967140,135.772673'}, AIKO, 'm.room.message'),
    ('$noloc', {'msgtype': 'm.notice', 'body': '[Location unavailable]'}, AIKO, 'm.room.message'),
    ('$flex', {'msgtype': 'm.notice', 'body': '[Flex message] Your order is ready'}, AIKO, 'm.room.message'),
    ('$call', {'msgtype': 'm.notice', 'body': 'Missed voice call'}, AIKO, 'm.room.message'),
    ('$post', {'msgtype': 'm.notice', 'body': 'Aiko posted a note: Saturday plans\nhttps://line.me/R/home/post'}, AIKO, 'm.room.message'),
    ('$undecrypted', {'msgtype': 'm.notice', 'body': '[Unable to decrypt LINE message.]'}, AIKO, 'm.room.message'),
    ('$reply', {'msgtype': 'm.text', 'body': '> <%s> おはよう! Are we still on for Saturday?\n\nYes, 10:00 at the station' % AIKO,
                'm.relates_to': {'m.in_reply_to': {'event_id': '$text'}}}, OWNER, 'm.room.message'),
    ('$react', {'m.relates_to': {'rel_type': 'm.annotation', 'event_id': '$photo', 'key': H + 'emoji'}}, AIKO, 'm.reaction'),
    ('$unknown', {'msgtype': 'dev.highest.line.unknown', 'body': 'something new'}, AIKO, 'm.room.message'),
    ('$poll', {'body': 'poll'}, AIKO, 'org.matrix.msc3381.poll.start'),
]
for eid, content, sender, etype in LINE_KINDS:
    put(aiko, '!aiko', ev(eid, content, sender, etype))
for i in range(3):
    put(aiko, '!aiko', ev('$album%d' % i, {'msgtype': 'm.image', 'body': 'image.jpg', 'url': H + 'album%d' % i,
                                            'org.wizard.line.album': {'id': '612345', 'index': i, 'count': 3}}, step=1000))
put(aiko, '!aiko', ev('$last', {'msgtype': 'm.text', 'body': 'See you there'}, sender=AIKO))

# A long LINE group history: text, stickers, photos and decrypt failures, as in a chat used every day.
CYCLE = [lambda i: {'msgtype': 'm.text', 'body': 'message %d about the trip' % i},
         lambda i: {'msgtype': 'm.image', 'body': 'sticker.png', 'url': H + ('apng' if i % 2 else 'sticker'), 'info': {'mimetype': 'image/png', 'size': 20000}},
         lambda i: {'msgtype': 'm.image', 'body': 'image.jpg', 'url': H + 'photo'},
         lambda i: {'msgtype': 'm.notice', 'body': '[Unable to decrypt LINE message.]'},
         lambda i: {'msgtype': 'm.text', 'body': 'ok (emoji)', 'format': 'org.matrix.custom.html', 'formatted_body': 'ok <img src="%semoji" alt="(emoji)">' % H}]
t[0] = now - 30 * 86400000
for i in range(LONG):
    put(group, '!trip', ev('$g%d' % i, CYCLE[i % len(CYCLE)](i), sender=(AIKO, KEN, OWNER)[i % 3], step=1500))
put(wa, '!bram', ev('$wa1', {'msgtype': 'm.text', 'body': 'see you at the party'}, sender='@whatsapp_316:messenger.internal'))
token, session = server.auth.create()
state = {'port': port, 'origin': origin, 'cookie': token, 'aiko': aiko['person_id'], 'trip': group['person_id'], 'bram': wa['person_id'],
         'kinds': [k[0] for k in LINE_KINDS if k[3] == 'm.room.message'] + ['$album0', '$last'], 'long': LONG, 'data': tmp}
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps(state))
print('ready', flush=True)
server.serve_forever()
