"""Usage: AGENT_STAGE_DIR=<dir> python tests/reaction_read_stage.py <port>
Issue 674 staging: the real ViewServer and UnifiedInbox with SYNTHETIC Telegram chats fed through the real ingest path.
"Dev" has an incoming line (read) and then my own message; "Quiet" has the same with nothing new. A control port
(port+1) replays what the bridge sends when someone reacts to my message (GET /react?room=!tg-dev, a live m.reaction)
or @mentions me (GET /mention?room=!tg-dev) and lists the read receipts the box posted to the homeserver
(GET /state). No homeserver, provider or real account. Writes <dir>/state.json."""
import itertools, json, os, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR') or sys.exit('AGENT_STAGE_DIR required'); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
from web import ViewServer
from unified import UnifiedInbox
from drafts import Drafts


class Engine(fx.FakeEngine):
    def __init__(self): super().__init__(); self.ready = True
    def dms(self): return {'dms': []}
    def invites(self): return {'invites': []}
    def messages(self, *a, **k): return {'messages': []}


tmp = tempfile.mkdtemp(dir=OUT)
engine = Engine(); engine.data = tmp
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18674
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
_sent, receipts = itertools.count(1), []


def mx(path, *a, **k):
    if '/receipt/m.read/' in path:
        receipts.append(path.split('/rooms/', 1)[-1])
    return {'event_id': '$sent%d' % next(_sent)}


inbox.mx = Mock(side_effect=mx)
inbox.matrix_token = lambda: 'staged'
server.drafts = Drafts(tmp)
now = int(time.time() * 1000)
OWNER = inbox.owner
state, idents, metas = {'chats': {}}, {}, {}
for n, (room, label, uid) in enumerate([('!tg-dev', 'Dev', '42'), ('!tg-quiet', 'Quiet', '43')]):
    peer = '@telegram_%s:messenger.internal' % uid
    ident = inbox.store.identity('telegram', room, label, 'person')
    meta = {'network': 'telegram', 'kind': 'person', 'label': label, 'names': {peer: label}}
    with inbox.store.db() as db:
        db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', (room, json.dumps(meta)))
    inbox.rooms[room] = meta
    inbox.ingest(ident, meta, {'event_id': '$%s-in' % room[1:], 'type': 'm.room.message', 'origin_server_ts': now - (5 + n) * 60000,
                               'sender': peer, 'content': {'msgtype': 'm.text', 'body': 'Did the build pass?'}})
    inbox.read(ident['person_id'], {'timestamp': now - (5 + n) * 60000})
    inbox.ingest(ident, meta, {'event_id': '$%s-mine' % room[1:], 'type': 'm.room.message', 'origin_server_ts': now - (4 + n) * 60000,
                               'sender': OWNER, 'content': {'msgtype': 'm.text', 'body': 'Yes, all green and shipped'}})
    state['chats'][room] = {'id': ident['person_id'], 'label': label, 'peer': peer}
    idents[room], metas[room] = ident, meta
time.sleep(0.3); receipts.clear()  # the setup reads are not part of the test


class Control(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        url = urlsplit(self.path); q = {k: v[0] for k, v in parse_qs(url.query).items()}
        room = q.get('room', '!tg-dev'); peer = state['chats'][room]['peer']; stamp = int(time.time() * 1000)
        if url.path == '/react':
            inbox.ingest(idents[room], metas[room], {'event_id': '$react-%d' % stamp, 'type': 'm.reaction', 'origin_server_ts': stamp, 'sender': peer,
                         'content': {'m.relates_to': {'rel_type': 'm.annotation', 'event_id': '$%s-mine' % room[1:], 'key': '👍'}}}, live=True)
        elif url.path == '/mention':
            inbox.ingest(idents[room], metas[room], {'event_id': '$mention-%d' % stamp, 'type': 'm.room.message', 'origin_server_ts': stamp, 'sender': peer,
                         'content': {'msgtype': 'm.text', 'body': 'thanks @owner', 'm.mentions': {'user_ids': [OWNER]}}}, live=True)
        body = json.dumps({'receipts': receipts}).encode()
        self.send_response(200); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)


threading.Thread(target=ThreadingHTTPServer(('127.0.0.1', port + 1), Control).serve_forever, daemon=True).start()
token, session = server.auth.create()
state.update({'port': port, 'control': 'http://127.0.0.1:%d' % (port + 1), 'origin': origin, 'cookie': token, 'data': tmp})
with open(os.path.join(OUT, 'state.json'), 'w') as f: f.write(json.dumps(state))
print('ready', flush=True)
server.serve_forever()
