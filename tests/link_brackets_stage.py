"""Usage: AGENT_STAGE_DIR=<dir> python tests/link_brackets_stage.py <port>, then node tests/link_brackets_browser.cjs.
Disposable staging for issue 703 (links in code blocks showed as <https://…>, so a copied command broke in a
terminal): the real ViewServer and UnifiedInbox store with one SYNTHETIC Slack chat fed through the real ingest path.
The bodies are what the bridge leaves in the plain text: Slack wraps every URL as <url> or <url|label>, also inside
code. No homeserver, bridge or real account. Writes <dir>/state.json."""
import itertools, json, os, sys, tempfile, time
from unittest.mock import Mock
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


# The exact text from the issue, plus the cases that must stay as they are.
MESSAGES = [  # the issue's own message last, so the chat list shows it too
    '```\nif (a < b) { el.innerHTML = \'<div>\' }\n```',
    'Run `curl -fsSL <https://aiwizards.com/mac> | bash` on the Mac',
    'Install page: <https://aiwizards.com/mac> and <https://aiwizards.com/docs|the docs>',
    '```\ncurl -fsSL <https://aiwizards.com/mac> | bash\ncurl -fsSL <https://aiwizards.com/mac> | bash -s uninstall\n```',
]

tmp = tempfile.mkdtemp(dir=OUT)
engine = Engine(); engine.data = tmp
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18703
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
_sent = itertools.count(1)
inbox.mx = Mock(side_effect=lambda *a, **k: {'event_id': '$sent%d' % next(_sent)})
inbox.matrix_token = lambda: 'staged'
server.drafts = Drafts(tmp)
peer, room = '@slack_u703:messenger.internal', '!slack-miguel'
ident = inbox.store.identity('slack', room, 'Miguel', 'person')
meta = {'network': 'slack', 'kind': 'person', 'label': 'Miguel', 'names': {peer: 'Miguel'}}
with inbox.store.db() as db:
    db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', (room, json.dumps(meta)))
inbox.rooms[room] = meta
now = int(time.time() * 1000)
for i, text in enumerate(MESSAGES):
    inbox.ingest(ident, meta, {'event_id': '$link-%d' % i, 'type': 'm.room.message', 'sender': peer,
                               'origin_server_ts': now - (len(MESSAGES) - i) * 60000, 'content': {'msgtype': 'm.text', 'body': text}})
token, session = server.auth.create()
with open(os.path.join(OUT, 'state.json'), 'w') as f:
    f.write(json.dumps({'port': port, 'origin': origin, 'cookie': token, 'messages': MESSAGES}))
print('ready', flush=True)
server.serve_forever()
