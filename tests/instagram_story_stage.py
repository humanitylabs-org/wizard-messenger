"""Usage: AGENT_STAGE_DIR=<dir> [BEFORE=1] python tests/instagram_story_stage.py <port>, then node tests/instagram_story_browser.cjs.
Disposable staging for issue 731 (shared or replied-to Instagram stories showed a still photo, never the video): real
ViewServer + real UnifiedInbox store, an Instagram chat fed through the real ingest path with the events mautrix-meta
v0.2611.0 sends for stories (pkg/msgconv/igconv/xma.go wrapXMA -> fetchXMAStory -> wrapXMAItem): the reuploaded story
media with `filename` set (EnsureHasHTML) and the XMA caption as `body`, the preview image as the video's thumbnail.
BEFORE=1 sends what v0.2610.0 sent when Instagram's GET feed/reels_media answered 500: the still preview as m.image.
Media bytes are generated with ffmpeg and pre-seeded into the media cache. Writes <dir>/state.json."""
import hashlib, itertools, json, os, subprocess, sys, tempfile, time
from unittest.mock import Mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR') or tempfile.mkdtemp(prefix='ig-story-stage-'); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
from web import ViewServer
from unified import UnifiedInbox
from drafts import Drafts

BEFORE = os.environ.get('BEFORE') == '1'


class Engine(fx.FakeEngine):
    def __init__(self): super().__init__(); self.ready = True
    def dms(self): return {'dms': []}
    def invites(self): return {'invites': []}
    def messages(self, *a, **k): return {'messages': []}


tmp = tempfile.mkdtemp(dir=OUT)
engine = Engine(); engine.data = tmp
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18731
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
_sent = itertools.count(1)
inbox.mx = Mock(side_effect=lambda *a, **k: {'event_id': '$sent%d' % next(_sent)})
inbox.matrix_token = lambda: 'staged'
server.drafts = Drafts(tmp)

media_dir = os.path.join(tmp, 'gen'); os.makedirs(media_dir)
def ff(name, *args):
    path = os.path.join(media_dir, name)
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', *args, path], check=True)
    return path
files = {
    'video': ff('story.mp4', '-f', 'lavfi', '-i', 'testsrc2=s=360x640:d=4:r=25', '-pix_fmt', 'yuv420p', '-c:v', 'libsvtav1', '-preset', '12', '-an'),  # AV1: Playwright's Chromium has no H.264
    'preview': ff('preview.jpg', '-f', 'lavfi', '-i', 'smptebars=s=640x1136', '-frames:v', '1'),
    'photo': ff('photo.jpg', '-f', 'lavfi', '-i', 'color=c=teal:s=720x1280', '-frames:v', '1'),
}
cache = os.path.join(tmp, 'unified', 'media-cache'); os.makedirs(cache, exist_ok=True)
def seed(mxc, path, kind='full', mime=None):
    key = hashlib.sha256((mxc + '|' + kind).encode()).hexdigest()
    with open(path, 'rb') as src, open(os.path.join(cache, key), 'wb') as dst:
        dst.write(src.read())
    if mime:
        open(os.path.join(cache, key + '.type'), 'w').write(mime)
H = 'mxc://messenger.internal/'
for name in ('share', 'reply'):
    seed(H + name + '-video', files['video'], mime='video/mp4'); seed(H + name + '-video', files['preview'], 'thumb', 'image/jpeg')
    seed(H + name + '-still', files['preview'], mime='image/jpeg'); seed(H + name + '-still', files['preview'], 'thumb', 'image/jpeg')
seed(H + 'photo', files['photo'], mime='image/jpeg'); seed(H + 'photo', files['photo'], 'thumb', 'image/jpeg')

KAY, OWNER = '@instagram_1789:messenger.internal', '@owner:messenger.internal'
kay = inbox.store.identity('instagram', '!kay', 'Kay')
meta = {'network': 'instagram', 'kind': 'person', 'label': 'Kay', 'names': {KAY: 'Kay'}}
with inbox.store.db() as db:
    db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', ('!kay', json.dumps(meta)))
inbox.rooms['!kay'] = meta
STORY = 'https://www.instagram.com/stories/kay/3771234567890123456'
SHARE = '[%s](%s?utm_source=ig_story_item_share)' % (STORY, STORY)
REPLY = "> Replied to @owner's story\n\n[%s](%s)" % (STORY, STORY)
def html(body):
    return {'format': 'org.matrix.custom.html', 'formatted_body': body}
def story(name, caption, formatted):
    if BEFORE:  # v0.2610.0 after the reels_media 500: the XMA preview image only
        return {'msgtype': 'm.image', 'body': caption, 'filename': 'image.jpg', 'url': H + name + '-still', **html(formatted),
                'info': {'mimetype': 'image/jpeg', 'w': 640, 'h': 1136, 'size': 60000}}
    return {'msgtype': 'm.video', 'body': caption, 'filename': 'AQOx_%s_story.mp4' % name, 'url': H + name + '-video', **html(formatted),
            'external_url': STORY, 'info': {'mimetype': 'video/mp4', 'w': 360, 'h': 640, 'size': 300000, 'duration': 4000,
                                           'thumbnail_url': H + name + '-video', 'thumbnail_info': {'mimetype': 'image/jpeg', 'w': 640, 'h': 1136}}}
now = int(time.time() * 1000)
t = [now - 3600000]
def ev(eid, content, sender):
    t[0] += 60000
    return {'event_id': eid, 'type': 'm.room.message', 'sender': sender, 'origin_server_ts': t[0], 'content': content}
EVENTS = [
    ('$hi', {'msgtype': 'm.text', 'body': 'look at this'}, OWNER),
    ('$share', story('share', SHARE, '<p><a href="%s?utm_source=ig_story_item_share">%s</a></p>' % (STORY, STORY)), OWNER),
    ('$photo', {'msgtype': 'm.image', 'body': SHARE, 'filename': 'AQOx_photo_story.jpg', 'url': H + 'photo', **html('<p><a href="%s">%s</a></p>' % (STORY, STORY)),
                'info': {'mimetype': 'image/jpeg', 'w': 720, 'h': 1280, 'size': 80000, 'thumbnail_url': H + 'photo'}}, KAY),
    ('$reply', story('reply', REPLY, "<blockquote>Replied to @owner's story</blockquote><p><a href=\"%s\">%s</a></p>" % (STORY, STORY)), KAY),
    ('$share2', story('share', SHARE, '<p><a href="%s">%s</a></p>' % (STORY, STORY)), OWNER),
]
for eid, content, sender in EVENTS:
    inbox.ingest(kay, meta, ev(eid, content, sender))
token, session = server.auth.create()
state = {'port': port, 'origin': origin, 'cookie': token, 'kay': kay['person_id'], 'before': BEFORE, 'data': tmp}
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps(state))
print('ready', flush=True)
server.serve_forever()
