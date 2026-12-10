"""Usage: AGENT_STAGE_DIR=<dir> python tests/peer_read_stage.py <port>
Disposable staging for issue 715 (sent messages never show ✓✓ once read): the real ViewServer and UnifiedInbox store
with a SYNTHETIC WhatsApp chat (and a Telegram one) fed through the real ingest path: lines from the contact and from
the owner. A control port (port+1) replays what the pinned bridges (mautrix bridgev2 `MarkRead` -> /read_markers)
send when the contact reads the owner's message: an m.receipt from the contact's ghost through the real
UnifiedInbox.ephemeral. GET /read?room=!wa-cleo&event=$...  applies it. No homeserver, provider or real account.
Writes <dir>/state.json."""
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
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18991
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
_sent = itertools.count(1)
inbox.mx = Mock(side_effect=lambda *a, **k: {'event_id': '$sent%d' % next(_sent)})
inbox.matrix_token = lambda: 'staged'
server.drafts = Drafts(tmp)
OWNER = inbox.owner
now = int(time.time() * 1000)
# (network, room, label, ghost, lines: (from_owner, text))
CHATS = [
    ('whatsapp', '!wa-cleo', 'Cleo (WhatsApp)', '@whatsapp_lid-81234:messenger.internal',
     [(False, 'Landed safely'), (True, 'Great, see you at seven'), (True, 'I booked the table')]),
    ('telegram', '!tg-dev', 'Dev (Telegram)', '@telegram_42:messenger.internal',
     [(False, 'Build is green'), (True, 'Ship it'), (True, 'Thanks!')]),
]
state, idents, ghosts = {'chats': {}}, {}, {}
for n, (network, room, label, ghost, lines) in enumerate(CHATS):
    ident = inbox.store.identity(network, room, label, 'person')
    meta = {'network': network, 'kind': 'person', 'label': label, 'names': {ghost: label.split(' ')[0]}}
    with inbox.store.db() as db:
        db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', (room, json.dumps(meta)))
    inbox.rooms[room] = meta
    ids = []
    for i, (mine, text) in enumerate(lines):
        event = {'event_id': '$%s-%d' % (room.strip('!'), i), 'type': 'm.room.message', 'origin_server_ts': now - (len(lines) - i + n) * 60000,
                 'sender': OWNER if mine else ghost, 'content': {'msgtype': 'm.text', 'body': text}}
        inbox.ingest(ident, meta, event); ids.append(event['event_id'])
    state['chats'][room] = {'id': ident['person_id'], 'label': label, 'events': ids, 'ghost': ghost}
    idents[room], ghosts[room] = ident, ghost


class Control(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        url = urlsplit(self.path); q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == '/delivered':
            # Issue 721: what mautrix bridgev2 handleRemoteDeliveryReceipt sends when the contact's phone got it (DMs
            # only): the bridge bot's com.beeper.message_send_status, SUCCESS with delivered_to_users, through ingest.
            network = idents[q['room']]['network']
            inbox.ingest(idents[q['room']], inbox.rooms[q['room']], {
                'event_id': '$mss-%d' % next(_sent), 'type': 'com.beeper.message_send_status', 'origin_server_ts': int(time.time() * 1000),
                'sender': '@%sbot:messenger.internal' % network,
                'content': {'network': network, 'status': 'SUCCESS', 'delivered_to_users': [ghosts[q['room']]],
                            'm.relates_to': {'rel_type': 'm.reference', 'event_id': q['event']}}}, live=True)
        elif url.path == '/read':
            # What mautrix bridgev2 relays when the contact reads it: their ghost's m.read on our event.
            inbox.ephemeral(idents[q['room']], [{'type': 'm.receipt', 'content': {q['event']: {'m.read': {ghosts[q['room']]: {'ts': int(time.time() * 1000)}}}}}])
        body = json.dumps({'peer_read_ts': {r['label']: p['peer_read_ts'] for r in state['chats'].values()
                                            for p in inbox.store.people('person') if p['id'] == r['id']}}).encode()
        self.send_response(200); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)


threading.Thread(target=ThreadingHTTPServer(('127.0.0.1', port + 1), Control).serve_forever, daemon=True).start()
token, session = server.auth.create()
state.update({'port': port, 'control': 'http://127.0.0.1:%d' % (port + 1), 'origin': origin, 'cookie': token, 'data': tmp})
with open(os.path.join(OUT, 'state.json'), 'w') as f: f.write(json.dumps(state))
print('ready', flush=True)
server.serve_forever()
