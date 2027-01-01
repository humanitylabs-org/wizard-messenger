"""Usage: AGENT_STAGE_DIR=<dir> python tests/peer_read_stage.py <port>
Disposable staging for issue 715 (sent messages never show ✓✓ once read): the real ViewServer and UnifiedInbox store
with a SYNTHETIC WhatsApp chat (and a Telegram one) fed through the real ingest path: lines from the contact and from
the owner. A control port (port+1) replays what the pinned bridges (mautrix bridgev2 `MarkRead` -> /read_markers)
send when the contact reads the owner's message: an m.receipt from the contact's ghost through the real
UnifiedInbox.ephemeral. GET /read?room=!wa-cleo&event=$...  applies it. No homeserver, provider or real account.
LIST_CHECKS=1 (issue 978) adds chats for the list's checks: a merged WhatsApp + Signal one, one still being sent, one not
delivered, a group, an unread incoming one and a long name; GET /typing?room=... types there.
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
KIND = lambda room: 'group' if room.endswith('-group') else 'person'
# (network, room, label, ghost, lines: (from_owner, text))
CHATS = [
    ('whatsapp', '!wa-cleo', 'Cleo (WhatsApp)', '@whatsapp_lid-81234:messenger.internal',
     [(False, 'Landed safely'), (True, 'Great, see you at seven'), (True, 'I booked the table')]),
    ('telegram', '!tg-dev', 'Dev (Telegram)', '@telegram_42:messenger.internal',
     [(False, 'Build is green'), (True, 'Ship it'), (True, 'Thanks!')]),
]
if os.environ.get('LIST_CHECKS'):
    CHATS += [
        ('signal', '!sg-mia', 'Mia', '@signal_5:messenger.internal', [(False, 'Hi'), (True, 'Newest line on Signal')]),
        ('whatsapp', '!wa-mia', 'Mia', '@whatsapp_lid-5:messenger.internal', [(True, 'Older line on WhatsApp')]),
        ('whatsapp', '!wa-sending', 'Sena Sending', '@whatsapp_lid-6:messenger.internal', [(True, 'Still on its way')]),
        ('whatsapp', '!wa-failed', 'Hana Failed', '@whatsapp_lid-7:messenger.internal', [(True, 'Can we move the reservation?')]),
        ('signal', '!sg-in', 'Leo Incoming', '@signal_8:messenger.internal', [(True, 'Is it open?'), (False, 'The coffee shop is open till five.')]),
        ('telegram', '!tg-long', 'Alexandria Konstantinopolous from the climbing club', '@telegram_9:messenger.internal', [(True, 'I can bring the extra chairs, and the big table too if we need it')]),
        ('whatsapp', '!wa-group', 'Climbing group', '@whatsapp_lid-10:messenger.internal', [(False, 'Who is in?'), (True, 'Me')]),
    ]
state, idents, ghosts = {'chats': {}}, {}, {}
for n, (network, room, label, ghost, lines) in enumerate(CHATS):
    ident = inbox.store.identity(network, room, label, KIND(room))
    meta = {'network': network, 'kind': KIND(room), 'label': label, 'names': {ghost: label.split(' ')[0]}}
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
if os.environ.get('LIST_CHECKS'):
    inbox.store.merge(idents['!sg-mia']['person_id'], idents['!wa-mia']['person_id'])
    with inbox.store.db() as db:
        db.execute('UPDATE message SET confirm_by=? WHERE id=?', (now + 3600000, '$wa-sending-0'))
        db.execute('UPDATE message SET failed=? WHERE id=?', ('WhatsApp did not accept it', '$wa-failed-0'))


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
        elif url.path == '/typing':
            inbox.ephemeral(idents[q['room']], [{'type': 'm.typing', 'content': {'user_ids': [ghosts[q['room']]] if q.get('on') != '0' else []}}])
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
