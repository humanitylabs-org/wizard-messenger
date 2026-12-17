"""Usage: EDIT_STAGE_DIR=<dir> python tests/wizard_edit_stage.py <port>, then node tests/wizard_edit_browser.cjs.
Issue 879: a real ViewServer + real UnifiedInbox store, with
- a Wizard chat (Bob) whose engine stand-in keeps a materialized timeline the way wnd does: my own text messages
  ("Lunch at noon?", "Wrong chat, sorry", "See you there"), a photo of mine, and one of Bob's. Edit and Delete for
  everyone change that timeline the way the engine would (edit -> new text + edited, delete -> tombstone);
- a Telegram chat (Alice) with one message of mine, whose Matrix calls are recorded.
Every engine edit/delete and Matrix call is written to <dir>/sent.json.
POST <origin>/stage/peer-edit {"n": <msg n>, "text": ...} and /stage/peer-delete {"n": ...} make Bob edit/delete his
own message (what the mirror then shows)."""
import json, os, sys, tempfile, threading, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('EDIT_STAGE_DIR') or tempfile.mkdtemp(); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
from engine import timeline_row
from web import ViewServer
from unified import UnifiedInbox

JAMES, BOB = fx.KEY, 'b' * 64
GROUP = 'c' * 64
actions = []
now = int(time.time() * 1000)


def mid(n):
    return '%064x' % n


# The engine's raw timeline (what Timeline.List would materialize), oldest first.
raw = [
    {'message_id': mid(1), 'group_id': GROUP, 'from': BOB, 'direction': 'received', 'plaintext': 'Are we on for Friday?', 'at': now - 900000},
    {'message_id': mid(2), 'group_id': GROUP, 'from': JAMES, 'direction': 'sent', 'plaintext': 'Lunch at noon?', 'at': now - 800000},
    {'message_id': mid(3), 'group_id': GROUP, 'from': JAMES, 'direction': 'sent', 'plaintext': 'Wrong chat, sorry', 'at': now - 700000},
    {'message_id': mid(4), 'group_id': GROUP, 'from': JAMES, 'direction': 'sent', 'plaintext': '', 'at': now - 650000,
     'attachments': [{'mime': 'image/png', 'filename': 'beach.png', 'sha256': 'a' * 64, 'size': 68}]},
    {'message_id': mid(5), 'group_id': GROUP, 'from': BOB, 'direction': 'received', 'plaintext': 'Typo here', 'at': now - 600000},
    {'message_id': mid(6), 'group_id': GROUP, 'from': JAMES, 'direction': 'sent', 'plaintext': 'See you there', 'at': now - 500000},
]


class Engine(fx.FakeEngine):
    def __init__(self): super().__init__(); self.ready = True
    def identity(self): return {'identity': {'account_id': JAMES, 'npub': '', 'display_name': 'James'}}
    def dms(self): return {'dms': [{'group_id': GROUP, 'name': 'Bob Stone', 'pending_confirmation': False, 'welcomer_account_id': BOB,
                                    'members': [{'account_id': BOB, 'member_id': BOB, 'display_name': 'Bob Stone'},
                                                {'account_id': JAMES, 'member_id': JAMES, 'display_name': 'James'}]}]}
    def invites(self): return {'invites': []}

    def messages(self, group, *a, **k):
        if group != GROUP:
            return {'messages': []}
        rows = []
        for m in raw:
            row = timeline_row(m, JAMES)
            if m.get('attachments') and not m.get('deleted'):
                row['attachments'] = m['attachments']
            rows.append(dict(row, created_at=m['at']))
        return {'messages': rows}

    def _find(self, group, payload, who):
        m = next((m for m in raw if m['message_id'] == payload.get('message_id') and group == GROUP), None)
        if not m or m['from'] != who:
            raise fx.EngineError('not_found', 'No such message of yours', 404)
        return m

    def edit(self, group, payload):
        m = self._find(group, payload, JAMES)
        m['plaintext'], m['edit'] = payload['text'], {'at': int(time.time())}
        actions.append({'op': 'edit', 'group': group, 'message_id': payload['message_id'], 'text': payload['text']})
        return {'group_id': group, 'message_id': payload['message_id'], 'message_ids': ['f' * 64], 'published': True}

    def delete(self, group, payload):
        m = self._find(group, payload, JAMES)
        m['deleted'] = True
        actions.append({'op': 'delete', 'group': group, 'message_id': payload['message_id']})
        return {'group_id': group, 'message_id': payload['message_id'], 'message_ids': ['f' * 64], 'published': True}


tmp = tempfile.mkdtemp(dir=OUT)
engine = Engine(); engine.data = tmp
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18879
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
alice = inbox.store.identity('telegram', '!alice', 'Alice Park')
inbox.rooms['!alice'] = {'network': 'telegram', 'kind': 'person', 'label': 'Alice Park', 'names': {}}
inbox.store.add_message('$a1', alice, '@telegram_1', False, 'Dinner at 7?', now - 600000)
inbox.store.add_message('$a2', alice, '@me:box', True, 'Sure, see you at Rosa', now - 500000)
bob = inbox.store.identity('messenger', GROUP, 'Bob Stone')
inbox.import_marmot(bob)
mx_sent = []


def mx(path, method='GET', body=None, timeout=15):
    mx_sent.append([path, method, body])
    if method == 'PUT' and '/send/' in path:
        return {'event_id': '$sent%d' % len(mx_sent)}
    return {}


inbox.mx = mx
inbox.room = lambda address: 'rooms/' + address
token, session = server.auth.create()
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps({'port': port, 'origin': origin, 'cookie': token, 'csrf': session['csrf'],
                                                             'alice': alice['person_id'], 'bob': bob['person_id'], 'data': tmp}))


def loop():
    while True:
        time.sleep(0.4)
        # Bob's side: requests dropped into <dir>/peer/*.json edit or delete his own messages (the mirror then reads it).
        peer = os.path.join(OUT, 'peer')
        for name in sorted(os.listdir(peer)) if os.path.isdir(peer) else []:
            job = json.load(open(os.path.join(peer, name))); os.remove(os.path.join(peer, name))
            m = raw[job['n'] - 1]
            if job.get('text') is not None:
                m['plaintext'], m['edit'] = job['text'], {'at': int(time.time())}
            else:
                m['deleted'] = True
            inbox.marmot()
        open(os.path.join(OUT, 'sent.json'), 'w').write(json.dumps({'mx': [[str(a[0]), str(a[1]), a[2] if isinstance(a[2], dict) else None]
                                                                           for a in mx_sent], 'wizard': actions}))


threading.Thread(target=loop, daemon=True).start()
print('ready', port, flush=True)
server.serve_forever()
