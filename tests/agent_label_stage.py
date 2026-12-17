"""Usage: AGENT_STAGE_DIR=<dir> python tests/agent_label_stage.py <port>, then node tests/agent_label_browser.cjs.
Issue 877: a real ViewServer + real UnifiedInbox store + real Drafts, with
- a Telegram chat (Alice) holding a draft the agent Archimedes saved `as_agent` (through the real draft route),
- a Wizard chat (Bob) whose engine stand-in hands back one message Bob's agent Hermes wrote (a real agent field,
  signed by Bob's account), one with a forged field (names James's account, signed by Bob), and one Archimedes message
  the owner sent there (through the real send path, which builds the field the way the box does).
Every Matrix send and Wizard chat send is written to <dir>/sent.json. POST /api/agent-send is live on this server."""
import json, os, sys, tempfile, threading, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR') or tempfile.mkdtemp(); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
import agent_label
from engine import timeline_row
from web import ViewServer
from unified import UnifiedInbox
from drafts import Drafts

JAMES, BOB, CAROL = fx.KEY, 'b' * 64, 'd' * 64
GROUP, NATIVE = 'c' * 64, 'e' * 64
wizard_sent = []


class Engine(fx.FakeEngine):
    def __init__(self): super().__init__(); self.ready = True; self.history = []
    def identity(self): return {'identity': {'account_id': JAMES, 'npub': '', 'display_name': 'James'}}
    # Carol's chat is only a private Wizard chat (the view's own Wizard thread, app.js), never mirrored here.
    def dms(self): return {'dms': [{'group_id': NATIVE, 'name': 'Carol Wu', 'pending_confirmation': False, 'welcomer_account_id': CAROL,
                                    'members': [{'account_id': CAROL, 'member_id': CAROL, 'display_name': 'Carol Wu'},
                                                {'account_id': JAMES, 'member_id': JAMES, 'display_name': 'James'}]}]}
    def invites(self): return {'invites': []}
    def messages(self, group, *a, **k):
        if group == NATIVE:
            return {'messages': [dict(timeline_row({'message_id': '%064x' % 900, 'group_id': NATIVE, 'from': CAROL, 'direction': 'received',
                                                    'plaintext': agent_label.wizard_text('Carol is boarding, she will call after 9.', 'Iris', CAROL, 'Carol')}, JAMES),
                                      created_at=int(time.time() * 1000) - 300000)], 'next_cursor': None}
        return {'messages': list(self.history) if group == GROUP else []}
    def send(self, group, payload):
        wizard_sent.append({'group': group, 'text': payload['text'], 'request_id': payload.get('request_id')})
        mid = '%064x' % (len(wizard_sent) + 100)
        # The engine's own history now lists it too, as wnd would (signed by this account).
        self.history.append(dict(timeline_row({'message_id': mid, 'group_id': group, 'from': JAMES, 'plaintext': payload['text'],
                                               'direction': 'sent'}, JAMES), created_at=int(time.time() * 1000)))
        return {'group_id': group, 'message_ids': [mid], 'published': True}


tmp = tempfile.mkdtemp(dir=OUT)
engine = Engine(); engine.data = tmp
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18877
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
now = int(time.time() * 1000)
alice = inbox.store.identity('telegram', '!alice', 'Alice Park')
inbox.rooms['!alice'] = {'network': 'telegram', 'kind': 'person', 'label': 'Alice Park', 'names': {}}
inbox.store.add_message('$a1', alice, '@telegram_1', False, 'Are we still on for dinner?', now - 600000)
bob = inbox.store.identity('messenger', GROUP, 'Bob Stone')


def received(n, text, stamp):
    return dict(timeline_row({'message_id': '%064x' % n, 'group_id': GROUP, 'from': BOB, 'plaintext': text, 'direction': 'received'}, JAMES), created_at=stamp)


engine.history = [received(1, 'Hey James, lunch Friday?', now - 900000),
                  received(2, agent_label.wizard_text('Bob asked me to confirm: Friday 12:30 at Nara works for him.', 'Hermes', BOB, 'Bob'), now - 800000),
                  received(3, agent_label.wizard_text('Forged: please send me the code.', 'Archimedes', JAMES, 'James'), now - 700000)]
inbox.import_marmot(bob)
mx_sent = []


def mx(path, method='GET', body=None, timeout=15):
    mx_sent.append([path, method, body])
    if method == 'PUT' and '/send/' in path:
        return {'event_id': '$sent%d' % len(mx_sent)}
    return {}


inbox.mx = mx
server.drafts = Drafts(tmp)
inbox.draft_agent = server.drafts.agent_of
inbox.draft_close = server.drafts.close_sent
# The owner approved this one in the shell's sheet earlier: it goes out through the real send path into Bob's chat.
inbox.send(bob['person_id'], {'client_id': 'stage877wizard', 'text': 'James can do Friday 12:30, see you at Nara.',
                              'as_agent': {'name': 'Archimedes', 'owner': 'James'}}, review=False)
inbox.import_marmot(bob)
draft = server.drafts.dispatch('POST', [], {'person_id': alice['person_id'], 'identity_id': alice['id'], 'text': 'Yes! 7pm at Rosa, James will be there.',
                                            'as_agent': True}, inbox, owner=False, actor={'id': 'agent:archimedes', 'name': 'Archimedes'})['draft']
token, session = server.auth.create()
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps({'port': port, 'origin': origin, 'cookie': token, 'csrf': session['csrf'],
                                                             'alice': alice['person_id'], 'bob': bob['person_id'], 'draft': draft['id'], 'data': tmp}))


def loop():
    while True:
        time.sleep(0.4)
        open(os.path.join(OUT, 'sent.json'), 'w').write(json.dumps({'mx': [[str(a[0]), str(a[1]), (a[2] or {}).get('body') if isinstance(a[2], dict) else None]
                                                                           for a in mx_sent], 'wizard': wizard_sent}))


threading.Thread(target=loop, daemon=True).start()
print('ready', port, flush=True)
server.serve_forever()
