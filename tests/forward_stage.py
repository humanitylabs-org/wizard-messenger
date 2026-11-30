"""Usage: AGENT_STAGE_DIR=<dir> python tests/forward_stage.py <port>, then node tests/forward_to_chat_browser.cjs.
Issue 521 (switch forward-to-chat): a real ViewServer + real UnifiedInbox store with synthetic chats (a Telegram 1:1
holding a text, a two-photo album and a voice note; a Telegram group; a WhatsApp 1:1; a Wizard (Marmot) chat) and fake
provider I/O. Every Matrix send is recorded to sent.json. FORWARD_ON=1 turns the switch on at start."""
import json, os, sys, tempfile, threading, time
from unittest.mock import Mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR') or tempfile.mkdtemp(); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
from web import ViewServer
from unified import UnifiedInbox
from drafts import Drafts


class Engine(fx.FakeEngine):
    def __init__(self): super().__init__(); self.ready = True; self.sent = []
    def dms(self): return {'dms': [{'group_id': 'groupbob', 'members': [{'member_id': '22' * 32, 'display_name': 'Bob Wizard'}, {'member_id': fx.KEY}]}]}
    def invites(self): return {'invites': []}
    def messages(self, group=None, *a, **k):
        # The text-only Wizard (Marmot) tab reads these through /api/dms/<group>/messages.
        if group != 'groupbob': return {'messages': []}
        return {'messages': [{'message_id': 'c' * 64, 'group_id': 'groupbob', 'author': '22' * 32, 'direction': 'received',
                              'text': 'Gate B12, boarding at 7', 'created_at': int(time.time()) - 200}]}
    def send(self, group, payload):
        self.sent.append((group, payload)); return {'message_ids': ['%064x' % (len(self.sent) + 0xe00)], 'published': True}
    def send_media(self, group, payload):
        self.sent.append((group, {'paths': payload['paths'], 'sizes': [os.path.getsize(p) for p in payload['paths']], 'text': payload.get('text')}))
        return {'message_ids': ['%064x' % (len(self.sent) + 0xf00)], 'published': True, 'attachments': [{'sha256': '0' * 64} for _ in payload['paths']]}


tmp = tempfile.mkdtemp(dir=OUT)
engine = Engine(); engine.data = tmp
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18521
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
sent = []
inbox.mx = Mock(side_effect=lambda *a, **k: (sent.append(a), {'event_id': '$sent%d' % len(sent)})[1])
inbox.matrix_upload = Mock(return_value={'content_uri': 'mxc://example.test/reuploaded'})
# A tiny real JPEG for every photo the stage serves (thumbs, views, full), so bubbles paint.
JPEG = bytes.fromhex('ffd8ffe000104a46494600010100000100010000ffdb004300080606070605080707070909080a0c140d0c0b0b0c1912130f141d1a1f1e1d1a1c1c20242e2720222c231c1c2837292c30313434341f27393d38323c2e333432ffc0000b080001000101011100ffc4001f0000010501010101010100000000000000000102030405060708090a0bffc400b5100002010303020403050504040000017d01020300041105122131410613516107227114328191a1082342b1c11552d1f02433627282090a161718191a25262728292a3435363738393a434445464748494a535455565758595a636465666768696a737475767778797a838485868788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9faffda0008010100003f00fbd3ffd9')
blob_dir = os.path.join(tmp, 'stage-blobs'); os.makedirs(blob_dir, exist_ok=True)
def fake_blob(mxc, mime, name, **k):
    from unified import Blob
    p = os.path.join(blob_dir, mxc.rsplit('/', 1)[-1])
    if not os.path.exists(p):
        open(p, 'wb').write(JPEG if mime.startswith('image/') else b'OggS' + b'\0' * 200)
    return Blob(p, mime, name, True)
inbox.media_blob = fake_blob
inbox.photo = lambda media, thumb: fake_blob(media['mxc'], 'image/jpeg', 'photo')

now = int(time.time() * 1000)
alice = inbox.store.identity('telegram', '!alice', 'Alice Example')
lunch = inbox.store.identity('telegram', '!lunch', 'Lunch crew', kind='group')
carol = inbox.store.identity('whatsapp', '!carol', 'Carol Lee')
bob = inbox.store.identity('messenger', 'groupbob', 'Bob Wizard')
inbox.store.add_message('$c1', carol, '@carol', False, 'Send me the photos from Saturday?', now - 900000)
inbox.store.add_message('$l1', lunch, '@dan', False, 'Who is in for Friday?', now - 800000)
inbox.store.add_message('messenger:' + 'b1' * 32, bob, 'npubbob', False, 'Ping me when you land', now - 700000)
inbox.store.add_message('$a1', alice, '@alice', False, 'The trail map is in the next photos', now - 600000)
album = {'msgtype': 'm.image', 'body': 'Saturday hike', 'url': 'mxc://example.test/hike1', 'info': {'mimetype': 'image/jpeg', 'size': 2400000, 'w': 4000, 'h': 3000},
         'org.wizard.gallery': [
             {'msgtype': 'm.image', 'body': 'Saturday hike', 'url': 'mxc://example.test/hike1', 'info': {'mimetype': 'image/jpeg', 'size': 2400000, 'w': 4000, 'h': 3000}},
             {'msgtype': 'm.image', 'body': 'hike2.jpg', 'url': 'mxc://example.test/hike2', 'info': {'mimetype': 'image/jpeg', 'size': 2600000, 'w': 3000, 'h': 4000}}]}
inbox.store_gallery('$a2', alice, '@alice', False, album, now - 500000)
inbox.store.add_message('$a3', alice, '@alice', False, '', now - 400000, msgtype='m.audio',
                        media={'mxc': 'mxc://example.test/voice1', 'mime': 'audio/ogg', 'size': 18000, 'duration': 7000, 'voice': True,
                               'filename': 'voice-message.ogg', 'waveform': [10, 40, 80, 100, 60, 30]})
inbox.store.add_message('$a4', alice, '@alice', False, 'See you at the trailhead at 9', now - 300000)
if os.environ.get('FORWARD_ON') == '1':
    inbox.switches.set('forward-to-chat', True)
server.drafts = Drafts(tmp)
token, session = server.auth.create()
state = {'port': port, 'origin': origin, 'cookie': token, 'alice': alice['person_id'], 'lunch': lunch['person_id'], 'carol': carol['person_id'],
         'bob': bob['person_id'], 'data': tmp}
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps(state))
def dump():
    while True:
        time.sleep(0.5)
        open(os.path.join(OUT, 'sent.json'), 'w').write(json.dumps({'mx': [[str(a[0]), str(a[1]), a[2] if len(a) > 2 else None] for a in sent], 'engine': engine.sent}))
threading.Thread(target=dump, daemon=True).start()
print('ready', port, flush=True)
server.serve_forever()
