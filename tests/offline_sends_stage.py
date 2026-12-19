"""Usage: AGENT_STAGE_DIR=<dir> OFFLINE_SENDS=on|off python tests/offline_sends_stage.py <port>, then
node tests/offline_sends_browser.cjs. Issue 913: disposable staging for sends written with no connection: real
ViewServer + real UnifiedInbox store and send path (send receipts included), one Telegram chat and one WhatsApp chat.
Matrix (mx) and the homeserver's media upload are mocked; every Matrix send is appended to <dir>/sends.jsonl so the
test can count each transaction. OFFLINE_SENDS=on turns the offline-sends switch on in the box's switch file.
No homeserver, no provider, no real account. Writes <dir>/state.json."""
import itertools, json, os, sys, tempfile, time, urllib.parse
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ['AGENT_STAGE_DIR']; os.makedirs(OUT, exist_ok=True)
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
if os.environ.get('OFFLINE_SENDS') == 'on':
    with open(os.path.join(tmp, 'switches.json'), 'w') as f:
        json.dump({'switches': {'offline-sends': True}}, f)
engine = Engine(); engine.data = tmp
port = int(sys.argv[1]) if len(sys.argv) > 1 else 19913
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
SENDS = os.path.join(OUT, 'sends.jsonl'); open(SENDS, 'w').close()
_sent = itertools.count(1)
_txns = {}


def mx(path, method='GET', body=None, timeout=15):
    if method == 'GET' and path.endswith('/state'):
        return []
    if method == 'PUT' and '/send/' in path:
        # Like Synapse: a transaction id already seen answers with its first event, never a second message.
        if path in _txns:
            return {'event_id': _txns[path]}
        _txns[path] = '$sent%d' % next(_sent)
        with open(SENDS, 'a') as f:
            f.write(json.dumps({'path': path, 'body': body, 'room': urllib.parse.unquote(path.split('/')[2])}) + '\n')
        return {'event_id': _txns[path]}
    return {}


inbox.mx = mx
inbox.matrix_token = lambda: 'staged'
inbox.matrix_upload = lambda data, filename, mime: {'content_uri': 'mxc://messenger.internal/up%d' % next(_sent)}
server.drafts = Drafts(tmp)

ZOE, BRAM = '@telegram_9:messenger.internal', '@whatsapp_316123:messenger.internal'
zoe = inbox.store.identity('telegram', '!zoe', 'Zoe')
bram = inbox.store.identity('whatsapp', '!bram', 'Bram')
metas = {'!zoe': {'network': 'telegram', 'kind': 'person', 'label': 'Zoe', 'names': {ZOE: 'Zoe'}},
         '!bram': {'network': 'whatsapp', 'kind': 'person', 'label': 'Bram', 'names': {BRAM: 'Bram (WA)'}}}
with inbox.store.db() as db:
    for room, meta in metas.items():
        db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', (room, json.dumps(meta)))
inbox.rooms.update(metas)
t = [int(time.time() * 1000) - 3600000]


def ev(eid, body, sender):
    t[0] += 60000
    return {'event_id': eid, 'type': 'm.room.message', 'sender': sender, 'origin_server_ts': t[0], 'content': {'msgtype': 'm.text', 'body': body}}


inbox.ingest(bram, metas['!bram'], ev('$b1', 'see you at the venue', BRAM))
inbox.ingest(zoe, metas['!zoe'], ev('$z1', 'are you there yet?', ZOE))
token, session = server.auth.create()
state = {'port': port, 'origin': origin, 'cookie': token, 'zoe': zoe['person_id'], 'bram': bram['person_id'], 'data': tmp, 'sends': SENDS,
         'switch': os.environ.get('OFFLINE_SENDS') == 'on'}
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps(state))
print('ready', flush=True)
server.serve_forever()
