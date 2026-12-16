"""Usage: AGENT_STAGE_DIR=<dir> python tests/reply_network_stage.py <port>, then node tests/reply_network_browser.cjs.
Issue 845: merged chats reply on the most secure network both sides use (Wizard, Signal, WhatsApp, Telegram, the rest).
Real ViewServer + real UnifiedInbox store and send path; Matrix (mx) is mocked and every send is appended to
<dir>/sends.jsonl. People, each merged across networks, the newest message always on the LEAST secure one and over
3 days old (quiet, issue 858):
  Mia   Wizard + Telegram + WhatsApp (Telegram newest)            -> Wizard
  Tom   Telegram + WhatsApp (Telegram newest)                     -> WhatsApp
  Sam   Signal + WhatsApp (WhatsApp newest)                       -> Signal
  Olga  Wizard (quiet 100 days) + Telegram + WhatsApp             -> WhatsApp
  Ned   Signal (login signed out) + Telegram + WhatsApp           -> WhatsApp
  Pia   Telegram + Instagram (Instagram newest)                   -> Telegram
  Una   Telegram only                                             -> Telegram (unmerged: unchanged)
Issue 858, live conversations (tests/reply_live_browser.cjs):
  Lia   Wizard 5d + Telegram 6d + WhatsApp 10 min                 -> WhatsApp
  Max   Wizard 5d + Telegram 6d + WhatsApp 4d                     -> Wizard (quiet)
  Sid   Signal 5d + WhatsApp 1 h                                  -> WhatsApp; pick Signal -> Signal; new WhatsApp -> WhatsApp
  Nia   Telegram 5d + Signal 6d + WhatsApp 1 h (signed out)       -> Signal
  Pam   Wizard 5d + Telegram 4d, saved pick Telegram              -> Telegram
Lines written to <dir>/arrive.jsonl ({"network", "room", "name"}) come in as new messages now.
Writes <dir>/state.json."""
import itertools, json, os, sys, tempfile, threading, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR') or tempfile.mkdtemp(prefix='reply-network-'); os.makedirs(OUT, exist_ok=True)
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
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18845
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
SENDS = os.path.join(OUT, 'sends.jsonl'); open(SENDS, 'w').close()
_sent = itertools.count(1)
def mx(path, method='GET', body=None, timeout=15):
    if method == 'GET':
        return {}
    with open(SENDS, 'a') as f:
        f.write(json.dumps({'path': path, 'method': method, 'body': body}) + '\n')
    return {'event_id': '$sent%d' % next(_sent)}
inbox.mx = mx
inbox.matrix_token = lambda: 'staged'
inbox.room_can_post = lambda room: True
server.drafts = Drafts(tmp)

NOW = int(time.time() * 1000)
DAY = 86400000
store = inbox.store
_ev = itertools.count(1)
metas = {}


def chat(network, room, name, ago, receiver=None):
    """One chat with one incoming message `ago` ms ago."""
    if network == 'messenger':
        ident = store.identity('messenger', room, name)
        store.add_message('messenger:m%d' % next(_ev), ident, 'a' * 64, False, 'hi from %s on Wizard' % name, NOW - ago)
        return ident
    ident = store.identity(network, room, name)
    sender = '@%s_%s:messenger.internal' % (network, room.strip('!'))
    meta = {'network': network, 'kind': 'person', 'label': name, 'names': {sender: name}}
    if receiver:
        meta.update(receiver=receiver, portal='portal-' + room.strip('!'))
    metas[room] = meta
    with store.db() as db:
        db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', (room, json.dumps(meta)))
    inbox.rooms[room] = meta
    inbox.ingest(ident, meta, {'event_id': '$e%d' % next(_ev), 'type': 'm.room.message', 'sender': sender, 'origin_server_ts': NOW - ago,
                               'content': {'msgtype': 'm.text', 'body': 'hi from %s on %s' % (name, network)}})
    return ident


def merged(*idents):
    person = idents[0]['person_id']
    for ident in idents[1:]:
        store.attach_identity(ident['id'], person)
    return person


OLD = 4 * DAY  # issue 858: the 845 people are quiet (newest message over 3 days old), so the most secure network wins
people = {
    'mia': merged(chat('messenger', 'mia-group', 'Mia', OLD + 2 * DAY), chat('telegram', '!mia-tg', 'Mia', OLD + 60000), chat('whatsapp', '!mia-wa', 'Mia', OLD + DAY)),
    'tom': merged(chat('telegram', '!tom-tg', 'Tom', OLD + 60000), chat('whatsapp', '!tom-wa', 'Tom', OLD + DAY)),
    'sam': merged(chat('signal', '!sam-sg', 'Sam', OLD + DAY), chat('whatsapp', '!sam-wa', 'Sam', OLD + 60000)),
    'olga': merged(chat('messenger', 'olga-group', 'Olga', 100 * DAY), chat('telegram', '!olga-tg', 'Olga', OLD + 60000), chat('whatsapp', '!olga-wa', 'Olga', OLD + DAY)),
    'ned': merged(chat('signal', '!ned-sg', 'Ned', OLD + 60000, receiver='login-old'), chat('telegram', '!ned-tg', 'Ned', OLD + DAY), chat('whatsapp', '!ned-wa', 'Ned', OLD + 2 * DAY)),
    'pia': merged(chat('telegram', '!pia-tg', 'Pia', OLD + DAY), chat('instagram', '!pia-ig', 'Pia', OLD + 60000)),
    'una': merged(chat('telegram', '!una-tg', 'Una', 60000)),
    # Issue 858: live conversations (newest message under 3 days) reply where you last talked.
    'lia': merged(chat('messenger', 'lia-group', 'Lia', 5 * DAY), chat('telegram', '!lia-tg', 'Lia', 6 * DAY), chat('whatsapp', '!lia-wa', 'Lia', 600000)),
    'max': merged(chat('messenger', 'max-group', 'Max', 5 * DAY), chat('telegram', '!max-tg', 'Max', 6 * DAY), chat('whatsapp', '!max-wa', 'Max', 4 * DAY)),
    'sid': merged(chat('signal', '!sid-sg', 'Sid', 5 * DAY), chat('whatsapp', '!sid-wa', 'Sid', 3600000)),
    'nia': merged(chat('telegram', '!nia-tg', 'Nia', 5 * DAY), chat('signal', '!nia-sg', 'Nia', 6 * DAY), chat('whatsapp', '!nia-wa', 'Nia', 3600000, receiver='login-gone')),
    'pam': merged(chat('messenger', 'pam-group', 'Pam', 5 * DAY), chat('telegram', '!pam-tg', 'Pam', 4 * DAY)),
}
pam = store.person(people['pam'])
store.update(people['pam'], {'preferred_identity': next(i['id'] for i in pam['identities'] if i['network'] == 'telegram')})


def arrivals():
    """Issue 858: write {"network": ..., "room": ..., "name": ...} lines to <dir>/arrive.jsonl to have a message come in now."""
    path, seen = os.path.join(OUT, 'arrive.jsonl'), 0
    open(path, 'w').close()
    while True:
        lines = open(path).read().splitlines()
        for line in lines[seen:]:
            a = json.loads(line)
            meta = metas[a['room']]
            sender = next(iter(meta['names']))
            inbox.ingest(store.identity(a['network'], a['room'], a['name']), meta,
                         {'event_id': '$live%d' % next(_ev), 'type': 'm.room.message', 'sender': sender, 'origin_server_ts': int(time.time() * 1000),
                          'content': {'msgtype': 'm.text', 'body': 'new from %s on %s' % (a['name'], a['network'])}})
        seen = len(lines)
        time.sleep(0.3)


threading.Thread(target=arrivals, daemon=True).start()
store.put('signed_out_logins', json.dumps({'signal': ['login-old'], 'whatsapp': ['login-gone']}))
token, session = server.auth.create()
state = {'port': port, 'origin': origin, 'cookie': token, 'people': people, 'data': tmp, 'sends': SENDS}
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps(state))
print('ready', flush=True)
server.serve_forever()
