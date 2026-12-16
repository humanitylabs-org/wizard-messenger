"""Usage: AGENT_STAGE_DIR=<dir> python tests/wizard_reactions_stage.py <port>
Issue 846 staging: the real ViewServer and UnifiedInbox with one SYNTHETIC Wizard-to-Wizard chat ('Ana Wizard')
mirrored through the real Marmot mirror (UnifiedInbox.marmot). The stand-in engine keeps reactions the way the
real one lists them (engine.timeline_row: key, count, mine, reactors by public key) and its react() acts like the
real engine: React adds one more, Unreact takes back all of mine. Ana has already put ❤️ on her first line. No relay or real account.
Writes <dir>/state.json; <dir>/engine-calls.json lists every engine react call.
"""
import json, os, sys, tempfile, time
from unittest.mock import Mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR') or sys.exit('AGENT_STAGE_DIR required'); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
from web import ViewServer
from unified import UnifiedInbox
from drafts import Drafts

NOW = time.time()
ANA, GROUP = 'a1' * 32, 'aa' * 32
LINES = [('01' * 32, 'Hi from my Wizard'), ('02' * 32, 'React to this one')]


class Engine(fx.FakeEngine):
    def __init__(self):
        super().__init__(); self.ready = True; self.by = {LINES[0][0]: {'❤️': [ANA]}}; self.calls = []
    def dms(self): return {'dms': [{'group_id': GROUP, 'name': '', 'members': [{'member_id': ANA, 'display_name': 'Ana Wizard'}, {'member_id': fx.KEY}]}]}
    def invites(self): return {'invites': []}
    def messages(self, group, limit=100, **k):
        rows = []
        for i, (mid, text) in enumerate(LINES):
            by = self.by.get(mid, {})
            reactions = [{'key': e, 'count': len(v), 'mine': fx.KEY in v,
                          'reactors': [{'id': p, 'name': p, 'mine': p == fx.KEY, 'avatar': None} for p in v]} for e, v in by.items() if v]
            rows.append({'message_id': mid, 'group_id': group, 'author': ANA, 'author_name': '', 'direction': 'received', 'text': text,
                         'created_at': NOW - 120 + i * 10, 'reactions': reactions, 'attachments': []})
        return {'messages': rows if group == GROUP else []}
    def react(self, group, payload):
        self.calls.append(payload)
        with open(os.path.join(OUT, 'engine-calls.json'), 'w') as f: f.write(json.dumps(self.calls))
        by = self.by.setdefault(payload['message_id'], {})
        if payload.get('remove'):  # as the real engine: Unreact takes back all of mine, React adds one more
            for v in by.values():
                while fx.KEY in v: v.remove(fx.KEY)
        elif fx.KEY not in by.setdefault(payload['emoji'], []):
            by[payload['emoji']].append(fx.KEY)
        return {'group_id': group, 'message_id': payload['message_id'], 'message_ids': [], 'published': True}


tmp = tempfile.mkdtemp(dir=OUT)
engine = Engine(); engine.data = tmp
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18846
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
inbox.mx = Mock(side_effect=AssertionError('a Wizard chat never calls Matrix'))
inbox.matrix_token = lambda: 'staged'
server.drafts = Drafts(tmp)
inbox.marmot()  # the real Wizard-to-Wizard mirror
ana = inbox.store.identity('messenger', GROUP, 'Ana Wizard')
token, session = server.auth.create()
with open(os.path.join(OUT, 'state.json'), 'w') as f:
    f.write(json.dumps({'port': port, 'origin': origin, 'cookie': token, 'data': tmp, 'ana': ana['person_id']}))
print('ready', flush=True)
server.serve_forever()
