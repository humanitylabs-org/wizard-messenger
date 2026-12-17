"""Usage: AGENT_STAGE_DIR=<dir> [AGENT_STAGE=silent|none|cloud] python tests/agent_read_stage.py <port>, then
node tests/agent_read_browser.cjs. Issue 895: a real ViewServer + real UnifiedInbox over the REAL MarmotEngine with only
the wnd daemon replaced by a stand-in. One Wizard chat with Bob Stone.
- silent: Bob's Wizard sends no declaration (an older Messenger): only this box's own side shows.
- none:   Bob's Wizard says no agent reads the chat.
- cloud:  Bob's Wizard said no agent, then a cloud agent (ChatGPT) for one hour: a line in the thread; and this box
  has its own agent at Read-only on Claude (the gateway declared it), so "Your agent: Cloud agent · Claude".
Every daemon Send is written to <dir>/sent.json; the guard's tick sends this box's own declaration."""
import json, os, sys, tempfile, threading, time
from unittest.mock import patch
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR') or tempfile.mkdtemp(); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
import agent_disclosure as ad
from engine import MarmotEngine
from web import ViewServer
from unified import UnifiedInbox

ME = fx.KEY
BOB = 'b' * 64
CHAT = 'c' * 64
MODE = os.environ.get('AGENT_STAGE', 'cloud')
now = int(time.time())
sent = []


def mid(n):
    return '%064x' % n


timeline = [
    {'message_id': mid(1), 'from': BOB, 'direction': 'received', 'plaintext': 'Are we still on for Friday?', 'timeline_at': now - 600},
    {'message_id': mid(2), 'from': ME, 'direction': 'sent', 'plaintext': 'Yes, 7pm at the usual place', 'timeline_at': now - 300},
]
if MODE in ('none', 'cloud'):
    timeline.insert(0, {'message_id': mid(9), 'from': BOB, 'direction': 'received', 'plaintext': ad.message_text(ad.state()), 'timeline_at': now - 900})
if MODE == 'cloud':
    timeline.append({'message_id': mid(10), 'from': BOB, 'direction': 'received', 'plaintext': ad.message_text(ad.state('cloud', 'openai', now + 3600)), 'timeline_at': now - 60})


class Wnd(MarmotEngine):
    """The real engine; only the daemon (`_execute`) is a stand-in, answering like wnd."""

    def __init__(self, data):
        with patch.dict(os.environ, {'XDG_RUNTIME_DIR': data + '/runtime', 'MESSENGER_WND_GUARD': '0'}):
            super().__init__(data + '/data', ['wss://relay.invalid'])

    def status(self):
        return {'state': 'ready', 'account_configured': True}

    def contacts(self):
        return {'contacts': []}

    def _execute(self, command, **kwargs):
        name = next(iter(command)) if isinstance(command, dict) else command
        if name == 'Whoami':
            return {'accounts': [{'account_id': ME, 'npub': fx.addresses.npub_encode(ME), 'profile': {'display_name': 'James'}}]}
        if name == 'Users':
            return {'profile': {'display_name': 'Bob Stone'}}
        if name == 'Profile':
            return {}
        if name == 'Messages':
            sub = command['Messages']['command']
            if 'Send' in sub:
                text = sub['Send']['args'][0]
                sent.append(text)
                timeline.append({'message_id': mid(100 + len(sent)), 'from': ME, 'direction': 'sent', 'plaintext': text, 'timeline_at': int(time.time())})
                return {'message_ids': [mid(100 + len(sent))], 'published': True}
            return {'account_id': ME, 'messages': [dict(m, group_id=CHAT, kind=9) for m in timeline]}
        sub = command['Groups']['command']
        op = sub if isinstance(sub, str) else next(iter(sub))
        if op == 'List':
            return {'groups': [{'group_id': CHAT, 'name': 'Direct message'}]}
        if op == 'Invites':
            return {'invites': []}
        if op == 'Members':
            return {'members': [{'account_id': ME, 'member_id': ME, 'npub': fx.addresses.npub_encode(ME)},
                                {'account_id': BOB, 'member_id': BOB, 'npub': fx.addresses.npub_encode(BOB)}]}
        raise AssertionError('unexpected daemon call %r' % (command,))


tmp = tempfile.mkdtemp(dir=OUT)
os.makedirs(tmp + '/data', exist_ok=True)
engine = Wnd(tmp)
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18895
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
if MODE == 'cloud':
    server.wizard_agents.caller('hermes', 'Your Wizard agent', 'anthropic')  # the gateway's call declares its provider
    server.wizard_agents.set_level('hermes', 'read_only')
engine.sync_agent_disclosure()  # the guard's tick: this box's own declaration goes into the chat
inbox.marmot()  # the box's mirror: the Wizard chat as an inbox thread (it reads the in-chat name)
inbox.marmot()  # its next pass (every 30 s on a box) titles the chat with that name
token, session = server.auth.create()
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps({'port': port, 'origin': origin, 'cookie': token, 'csrf': session['csrf'], 'data': tmp, 'mode': MODE}))


def loop():
    while True:
        time.sleep(0.4)
        open(os.path.join(OUT, 'sent.json'), 'w').write(json.dumps({'sent': sent}))


threading.Thread(target=loop, daemon=True).start()
print('ready', port, flush=True)
server.serve_forever()
