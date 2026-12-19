"""Usage: AGENT_STAGE_DIR=<dir> python tests/offline_stage.py <port>, then node tests/offline_browser.cjs.
Disposable stage for issue 912 (chats open from this device's copy, new messages downloaded ahead, offline cold open):
the real ViewServer + real UnifiedInbox store with 8 made-up chats (5 messages each) across Telegram, WhatsApp and
Signal. A test adds a new incoming message while the page is open or closed by appending a line {"chat": <n>,
"body": "..."} to <dir>/inject.jsonl; the stage ingests it within half a second. No homeserver, no provider, no real
account, no real messages. Writes <dir>/state.json."""
import json, os, sys, tempfile, threading, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR') or tempfile.mkdtemp(prefix='offline-stage-'); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
from web import ViewServer
from unified import UnifiedInbox


class Engine(fx.FakeEngine):
    def __init__(self): super().__init__(); self.ready = True
    def dms(self): return {'dms': []}
    def invites(self): return {'invites': []}
    def messages(self, *a, **k): return {'messages': []}


tmp = tempfile.mkdtemp(dir=OUT)
engine = Engine(); engine.data = tmp
port = int(sys.argv[1]) if len(sys.argv) > 1 else 19912
CHATS, PER_CHAT = 8, 5
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
inbox.mx = lambda path, method='GET', body=None, timeout=15: {'event_id': '$staged'}
inbox.matrix_token = lambda: 'staged'

NETWORKS = ['telegram', 'whatsapp', 'signal']
WORDS = ['see you at the party', 'did you see the cat video?', 'running ten minutes late', 'ok!', 'thanks, that works',
         'can you send the photos?', 'lunch tomorrow?', 'haha yes', 'call me when you are free', 'good night']
chats, clock = [], [int(time.time() * 1000) - 86400000]
def add(i, body, eid):
    room, meta, ident, who = chats[i]
    clock[0] = max(clock[0] + 6000, int(time.time() * 1000)) if eid.startswith('$new') else clock[0] + 6000
    inbox.ingest(ident, meta, {'event_id': eid, 'type': 'm.room.message', 'sender': who, 'origin_server_ts': clock[0],
                               'content': {'msgtype': 'm.text', 'body': body}})
for i in range(CHATS):
    net, room, name = NETWORKS[i % 3], '!room%d' % i, 'Friend %d' % (i + 1)
    who = '@%s_%d:messenger.internal' % (net, 1000 + i)
    meta = {'network': net, 'kind': 'person', 'label': name, 'names': {who: name}}
    with inbox.store.db() as db:
        db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', (room, json.dumps(meta)))
    inbox.rooms[room] = meta
    chats.append((room, meta, inbox.store.identity(net, room, name), who))
    for n in range(PER_CHAT): add(i, WORDS[(i + n) % len(WORDS)], '$e%d_%d' % (i, n))

INJECT = os.path.join(OUT, 'inject.jsonl'); open(INJECT, 'w').close()
def injector():
    seen = 0
    while True:
        time.sleep(0.3)
        try: lines = open(INJECT).read().splitlines()
        except OSError: continue
        for n, line in enumerate(lines[seen:], seen):
            item = json.loads(line); add(int(item['chat']), item['body'], '$new%d' % n)
        seen = len(lines)
threading.Thread(target=injector, daemon=True).start()

token, session = server.auth.create()
state = {'port': port, 'origin': origin, 'cookie': token, 'chats': CHATS, 'data': tmp, 'inject': INJECT}
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps(state))
print('ready', OUT, flush=True)
server.serve_forever()
