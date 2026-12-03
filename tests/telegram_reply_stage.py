"""Usage: AGENT_STAGE_DIR=<dir> python tests/telegram_reply_stage.py <port>, then node tests/telegram_reply_browser.cjs.
Disposable staging for issue 603 (tapping Reply on a Telegram message restarted the phone app): real ViewServer + real
UnifiedInbox store, one Telegram chat fed through the real ingest path with every message kind the Telegram bridge
(mautrix-telegram, bridgev2) emits: text, formatted text, an emote, a notice, a photo, a three-photo album
(fi.mau.telegram.grouped_id), a static, an animated (webm) and a video sticker (m.sticker), a GIF, a video, a voice
message, an audio file, a document, a location, a contact, a poll, a dice, a forwarded message, a message that is
itself a reply, an edited message, a deleted message, an unknown msgtype and an unknown event; plus a long history.
Media bytes are generated with ffmpeg and seeded into the media cache: no homeserver, no bridge, no real account.
Sends are answered by a stub homeserver. Writes <dir>/state.json."""
import hashlib, itertools, json, os, subprocess, sys, tempfile, threading, time
from unittest.mock import Mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR') or tempfile.mkdtemp(prefix='telegram-reply-stage-'); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
from web import ViewServer
from unified import UnifiedInbox
from drafts import Drafts

LONG = int(os.environ.get('TELEGRAM_STAGE_LONG', '400'))


class Engine(fx.FakeEngine):
    def __init__(self): super().__init__(); self.ready = True
    def dms(self): return {'dms': []}
    def invites(self): return {'invites': []}
    def messages(self, *a, **k): return {'messages': []}


tmp = tempfile.mkdtemp(dir=OUT)
engine = Engine(); engine.data = tmp
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18603
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
_sent = itertools.count(1)
sent, sent_lock = [], threading.Lock()
def mx(*a, **k):  # every homeserver call, kept in <dir>/sent.json (written whole, so a reader never sees half of it)
    with sent_lock:
        sent.append([str(x) for x in a[:2]] + [json.dumps(a[2]) if len(a) > 2 and isinstance(a[2], dict) else ''])
        part = os.path.join(OUT, 'sent.json.part')
        open(part, 'w').write(json.dumps(sent)); os.replace(part, os.path.join(OUT, 'sent.json'))
        return {'event_id': '$sent%d' % next(_sent)}
inbox.mx = Mock(side_effect=mx)
inbox.matrix_token = lambda: 'staged'
server.drafts = Drafts(tmp)

# ---- synthetic media, seeded into the cache the media endpoint reads ----
media_dir = os.path.join(tmp, 'gen'); os.makedirs(media_dir)
def ff(name, *args):
    path = os.path.join(media_dir, name)
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', *args, path], check=True)
    return path
files = {
    'photo': ff('photo.jpg', '-f', 'lavfi', '-i', 'smptebars=s=1280x960', '-frames:v', '1'),
    'photo_thumb': ff('photo_thumb.jpg', '-f', 'lavfi', '-i', 'smptebars=s=320x240', '-frames:v', '1'),
    'sticker': ff('sticker.webp', '-f', 'lavfi', '-i', 'testsrc=s=512x512', '-frames:v', '1'),
    'anim': ff('sticker.webm', '-f', 'lavfi', '-i', 'testsrc=s=512x512:d=2:r=30', '-c:v', 'libvpx-vp9', '-pix_fmt', 'yuva420p', '-an'),
    'gif': ff('gif.mp4', '-f', 'lavfi', '-i', 'testsrc2=s=480x270:d=2:r=25', '-c:v', 'libvpx-vp9', '-an', '-f', 'mp4'),
    'video': ff('video.mp4', '-f', 'lavfi', '-i', 'testsrc2=s=640x360:d=3:r=25', '-c:v', 'libvpx-vp9', '-an', '-f', 'mp4'),
    'video_thumb': ff('video_thumb.jpg', '-f', 'lavfi', '-i', 'testsrc2=s=320x180', '-frames:v', '1'),
    'voice': ff('voice.ogg', '-f', 'lavfi', '-i', 'sine=f=440:d=3', '-c:a', 'libopus'),
    'audio': ff('song.mp3', '-f', 'lavfi', '-i', 'sine=f=660:d=3', '-c:a', 'libmp3lame'),
}
pdf = os.path.join(media_dir, 'plan.pdf'); open(pdf, 'wb').write(b'%PDF-1.4\n%staged\n')
cache = os.path.join(tmp, 'unified', 'media-cache'); os.makedirs(cache, exist_ok=True)
def seed(mxc, path, kind='full', mime=None):
    key = hashlib.sha256((mxc + '|' + kind).encode()).hexdigest()
    with open(path, 'rb') as src, open(os.path.join(cache, key), 'wb') as dst:
        dst.write(src.read())
    if mime:
        open(os.path.join(cache, key + '.type'), 'w').write(mime)
H = 'mxc://messenger.internal/'
for name, path, mime, thumb in [('photo', files['photo'], 'image/jpeg', files['photo_thumb']),
                                ('sticker', files['sticker'], 'image/webp', files['sticker']),
                                ('anim', files['anim'], 'video/webm', None), ('gif', files['gif'], 'video/mp4', None),
                                ('video', files['video'], 'video/mp4', None), ('vthumb', files['video_thumb'], 'image/jpeg', files['video_thumb']),
                                ('voice', files['voice'], 'audio/ogg', None), ('audio', files['audio'], 'audio/mpeg', None),
                                ('pdf', pdf, 'application/pdf', None)]:
    seed(H + name, path, mime=mime)
    if thumb:
        seed(H + name, thumb, 'thumb', 'image/jpeg' if thumb.endswith('.jpg') else 'image/webp')
for i in range(3):
    seed(H + 'album%d' % i, files['photo'], mime='image/jpeg'); seed(H + 'album%d' % i, files['photo_thumb'], 'thumb', 'image/jpeg')

# ---- chats ----
ANNA, OWNER = '@telegram_1001:messenger.internal', '@owner:messenger.internal'
anna = inbox.store.identity('telegram', '!anna', 'Anna')
group = inbox.store.identity('telegram', '!club', 'Book club', 'group')
metas = {
    '!anna': {'network': 'telegram', 'kind': 'person', 'label': 'Anna', 'names': {ANNA: 'Anna'}},
    '!club': {'network': 'telegram', 'kind': 'group', 'label': 'Book club', 'names': {ANNA: 'Anna', OWNER: 'James'}},
}
with inbox.store.db() as db:
    for room, meta in metas.items():
        db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', (room, json.dumps(meta)))
inbox.rooms.update(metas)
now = int(time.time() * 1000)
t = [now - 2 * 86400000]
def ev(eid, content, sender=ANNA, etype='m.room.message', step=60000):
    t[0] += step
    return {'event_id': eid, 'type': etype, 'sender': sender, 'origin_server_ts': t[0], 'content': content}
def put(identity, room, *events):
    for e in events:
        inbox.ingest(identity, metas[room], e)

IMG = {'mimetype': 'image/jpeg', 'size': 120000, 'w': 1280, 'h': 960, 'thumbnail_url': H + 'photo', 'thumbnail_info': {'mimetype': 'image/jpeg', 'w': 320, 'h': 240}}
TELEGRAM_KINDS = [  # (event id, content, sender, event type): what mautrix-telegram sends, one of each
    ('$text', {'msgtype': 'm.text', 'body': 'Are we still on for Saturday?'}, ANNA, 'm.room.message'),
    ('$html', {'msgtype': 'm.text', 'body': 'bold and a link https://example.org', 'format': 'org.matrix.custom.html',
               'formatted_body': '<b>bold</b> and a <a href="https://example.org">link</a> <code>x</code><blockquote>quoted</blockquote><del>gone</del> <span data-mx-spoiler>secret</span>'}, ANNA, 'm.room.message'),
    ('$emote', {'msgtype': 'm.emote', 'body': 'waves'}, ANNA, 'm.room.message'),
    ('$notice', {'msgtype': 'm.notice', 'body': 'Anna pinned a message'}, ANNA, 'm.room.message'),
    ('$photo', {'msgtype': 'm.image', 'body': 'photo.jpg', 'url': H + 'photo', 'info': IMG}, ANNA, 'm.room.message'),
    ('$caption', {'msgtype': 'm.image', 'body': 'look at this', 'filename': 'photo.jpg', 'url': H + 'photo', 'info': IMG}, ANNA, 'm.room.message'),
    ('$sticker', {'body': '😀', 'url': H + 'sticker', 'info': {'mimetype': 'image/webp', 'w': 256, 'h': 256, 'size': 20000, 'fi.mau.telegram.sticker': {'alt': '😀'}}}, ANNA, 'm.sticker'),
    ('$anim', {'body': '🎉', 'url': H + 'anim', 'info': {'mimetype': 'video/webm', 'w': 256, 'h': 256, 'size': 90000, 'fi.mau.telegram.animated_sticker': True, 'fi.mau.loop': True, 'fi.mau.autoplay': True, 'fi.mau.no_audio': True}}, ANNA, 'm.sticker'),
    ('$gif', {'msgtype': 'm.video', 'body': 'animation.mp4', 'url': H + 'gif', 'info': {'mimetype': 'video/mp4', 'w': 480, 'h': 270, 'duration': 2000, 'size': 50000, 'fi.mau.gif': True, 'fi.mau.loop': True, 'fi.mau.autoplay': True, 'fi.mau.no_audio': True}}, ANNA, 'm.room.message'),
    ('$video', {'msgtype': 'm.video', 'body': 'video.mp4', 'url': H + 'video', 'info': {'mimetype': 'video/mp4', 'w': 640, 'h': 360, 'duration': 3000, 'size': 200000, 'thumbnail_url': H + 'vthumb', 'thumbnail_info': {'mimetype': 'image/jpeg', 'w': 320, 'h': 180}}}, ANNA, 'm.room.message'),
    ('$voice', {'msgtype': 'm.audio', 'body': 'voice.ogg', 'url': H + 'voice', 'info': {'mimetype': 'audio/ogg', 'duration': 3000, 'size': 9000},
                'org.matrix.msc1767.audio': {'duration': 3000, 'waveform': [0, 200, 400, 800, 1000, 600, 300]}, 'org.matrix.msc3245.voice': {}}, ANNA, 'm.room.message'),
    ('$audio', {'msgtype': 'm.audio', 'body': 'song.mp3', 'url': H + 'audio', 'info': {'mimetype': 'audio/mpeg', 'duration': 3000, 'size': 30000}}, ANNA, 'm.room.message'),
    ('$file', {'msgtype': 'm.file', 'body': 'plan.pdf', 'filename': 'plan.pdf', 'url': H + 'pdf', 'info': {'mimetype': 'application/pdf', 'size': 18}}, ANNA, 'm.room.message'),
    ('$location', {'msgtype': 'm.location', 'body': 'Location: geo:52.37,4.89', 'geo_uri': 'geo:52.370216,4.895168'}, ANNA, 'm.room.message'),
    ('$contact', {'msgtype': 'm.text', 'body': 'Shared contact info for Ken: +31 6 12345678'}, ANNA, 'm.room.message'),
    ('$poll', {'msgtype': 'm.text', 'body': 'Poll: Which day?\n1. Saturday\n2. Sunday', 'format': 'org.matrix.custom.html', 'formatted_body': '<b>Poll</b>: Which day?<ol><li>Saturday</li><li>Sunday</li></ol>'}, ANNA, 'm.room.message'),
    ('$dice', {'msgtype': 'm.text', 'body': '🎲 Dice: 4'}, ANNA, 'm.room.message'),
    ('$forward', {'msgtype': 'm.text', 'body': 'Forwarded from Ken: meet at 10', 'format': 'org.matrix.custom.html',
                  'formatted_body': '<blockquote>Forwarded from <b>Ken</b>:<br>meet at 10</blockquote>'}, ANNA, 'm.room.message'),
    ('$own', {'msgtype': 'm.text', 'body': 'Yes, 10:00 at the station'}, OWNER, 'm.room.message'),
    ('$reply', {'msgtype': 'm.text', 'body': '> <%s> Yes, 10:00 at the station\n\nGreat, see you' % OWNER,
                'm.relates_to': {'m.in_reply_to': {'event_id': '$own'}}}, ANNA, 'm.room.message'),
    ('$reply-photo', {'msgtype': 'm.text', 'body': 'nice photo', 'm.relates_to': {'m.in_reply_to': {'event_id': '$photo'}}}, ANNA, 'm.room.message'),
    ('$reply-missing', {'msgtype': 'm.text', 'body': 'about that old thing', 'm.relates_to': {'m.in_reply_to': {'event_id': '$not-here'}}}, ANNA, 'm.room.message'),
    ('$edited', {'msgtype': 'm.text', 'body': 'typo here'}, ANNA, 'm.room.message'),
    ('$edit', {'msgtype': 'm.text', 'body': '* fixed here', 'm.new_content': {'msgtype': 'm.text', 'body': 'fixed here'},
               'm.relates_to': {'rel_type': 'm.replace', 'event_id': '$edited'}}, ANNA, 'm.room.message'),
    ('$gone', {'msgtype': 'm.text', 'body': 'soon deleted'}, ANNA, 'm.room.message'),
    ('$unknown', {'msgtype': 'fi.mau.telegram.unknown', 'body': 'something new'}, ANNA, 'm.room.message'),
    ('$nobody', {'msgtype': 'm.text'}, ANNA, 'm.room.message'),
    ('$react', {'m.relates_to': {'rel_type': 'm.annotation', 'event_id': '$photo', 'key': '👍'}}, ANNA, 'm.reaction'),
    ('$poll-start', {'body': 'poll'}, ANNA, 'org.matrix.msc3381.poll.start'),
]
for eid, content, sender, etype in TELEGRAM_KINDS:
    put(anna, '!anna', ev(eid, content, sender, etype))
for i in range(3):
    put(anna, '!anna', ev('$album%d' % i, {'msgtype': 'm.image', 'body': 'photo%d.jpg' % i, 'url': H + 'album%d' % i, 'info': IMG,
                                            'fi.mau.telegram.grouped_id': 7001}, step=1000))
put(anna, '!anna', ev('$redact', {'redacts': '$gone'}, ANNA, 'm.room.redaction'))
put(anna, '!anna', ev('$last', {'msgtype': 'm.text', 'body': 'See you there'}, sender=ANNA))

CYCLE = [lambda i: {'msgtype': 'm.text', 'body': 'message %d about the book' % i},
         lambda i: {'msgtype': 'm.image', 'body': 'photo.jpg', 'url': H + 'photo', 'info': IMG},
         lambda i: {'msgtype': 'm.text', 'body': 'reply %d' % i, 'm.relates_to': {'m.in_reply_to': {'event_id': '$c%d' % (i - 1)}}},
         lambda i: {'msgtype': 'm.video', 'body': 'animation.mp4', 'url': H + 'gif', 'info': {'mimetype': 'video/mp4', 'w': 480, 'h': 270, 'fi.mau.gif': True, 'fi.mau.loop': True, 'fi.mau.no_audio': True}}]
t[0] = now - 30 * 86400000
for i in range(LONG):
    put(group, '!club', ev('$c%d' % i, CYCLE[i % len(CYCLE)](i), sender=(ANNA, OWNER)[i % 2], step=1500))
token, session = server.auth.create()
shown = [k[0] for k in TELEGRAM_KINDS if k[3] in ('m.room.message', 'm.sticker') and k[0] not in ('$edit', '$own')]
state = {'port': port, 'origin': origin, 'cookie': token, 'anna': anna['person_id'], 'club': group['person_id'],
         'kinds': shown + ['$album0', '$last'], 'long': LONG, 'data': tmp}
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps(state))
print('ready', flush=True)
server.serve_forever()
