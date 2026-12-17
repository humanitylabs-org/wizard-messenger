"""Usage: PROFILE_STAGE_DIR=<dir> [PROFILE_SWITCH=1] python tests/private_profiles_stage.py <port>, then
node tests/private_profiles_browser.cjs. Issue 885: a real ViewServer + real UnifiedInbox over the REAL MarmotEngine
with only the wnd daemon replaced by a stand-in. One Wizard chat with Bob Stone.
- PROFILE_SWITCH unset (switch off, today): Bob's name comes from his public profile; nothing else changes.
- PROFILE_SWITCH=1 (switch on, both sides): Bob has no public profile; his name arrives inside the chat as a profile
  message (never shown as a bubble), the owner's own name goes into the chat (sync_private_profiles), and the chat
  shows one line: "Names and pictures now stay inside this chat".
Every daemon Send is written to <dir>/sent.json."""
import json, os, sys, tempfile, threading, time
from unittest.mock import patch
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('PROFILE_STAGE_DIR') or tempfile.mkdtemp(); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
import chat_profile
from engine import MarmotEngine
from web import ViewServer
from unified import UnifiedInbox

ME = fx.KEY
BOB = 'b' * 64
CHAT = 'c' * 64
ON = os.environ.get('PROFILE_SWITCH') == '1'
now = int(time.time())
sent = []


def mid(n):
    return '%064x' % n


timeline = [
    {'message_id': mid(1), 'from': BOB, 'direction': 'received', 'plaintext': 'Are we still on for Friday?', 'timeline_at': now - 600},
    {'message_id': mid(2), 'from': ME, 'direction': 'sent', 'plaintext': 'Yes, 7pm at the usual place', 'timeline_at': now - 300},
]
if ON:
    timeline.insert(0, {'message_id': mid(9), 'from': BOB, 'direction': 'received', 'plaintext': chat_profile.message_text('Bob Stone'), 'timeline_at': now - 900})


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
            return {'accounts': [{'account_id': ME, 'npub': fx.addresses.npub_encode(ME), 'profile': {} if ON else {'display_name': 'James'}}]}
        if name == 'Users':
            return {'profile': {} if ON else {'display_name': 'Bob Stone'}}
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
if ON:
    json.dump({'switches': {chat_profile.SWITCH: True}}, open(tmp + '/data/switches.json', 'w'))
    json.dump({'own': 'James'}, open(tmp + '/data/chat-profiles.json', 'w'))
engine = Wnd(tmp)
engine.sync_private_profiles()  # the guard's tick: switch on, the owner's name goes into the chat
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18885
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
inbox.marmot()  # the box's mirror: the Wizard chat as an inbox thread (it reads the in-chat name)
inbox.marmot()  # its next pass (every 30 s on a box) titles the chat with that name
token, session = server.auth.create()
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps({'port': port, 'origin': origin, 'cookie': token, 'csrf': session['csrf'], 'data': tmp, 'on': ON}))


def loop():
    while True:
        time.sleep(0.4)
        open(os.path.join(OUT, 'sent.json'), 'w').write(json.dumps({'sent': sent}))


threading.Thread(target=loop, daemon=True).start()
print('ready', port, flush=True)
server.serve_forever()
