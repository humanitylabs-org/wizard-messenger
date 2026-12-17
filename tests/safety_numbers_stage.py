"""Usage: SAFETY_STAGE_DIR=<dir> python tests/safety_numbers_stage.py <port> <a|b>, then node tests/safety_numbers_browser.cjs.
Issue 887: a real ViewServer + real UnifiedInbox over the REAL MarmotEngine with only the wnd daemon replaced by a
stand-in. Two stages share one key file (<dir>/keys.json: each account's MLS leaf signature key):
- a: this Wizard is Ana (ME), one Wizard chat with Bob Stone;
- b: this Wizard is Bob, the same chat with Ana.
The chat's roster answers each member's current leaf key from keys.json, so the harness can rotate Bob's key.
The mirror runs every second (the box: every 30 s)."""
import json, os, sys, tempfile, threading, time
from unittest.mock import patch
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('SAFETY_STAGE_DIR') or tempfile.mkdtemp(); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
from engine import MarmotEngine
from web import ViewServer
from unified import UnifiedInbox

ANA, BOB = fx.KEY, 'b' * 64
NAMES = {ANA: 'Ana Ruiz', BOB: 'Bob Stone'}
CHAT = 'c' * 64
KEYS = os.path.join(OUT, 'keys.json')
if not os.path.exists(KEYS):
    json.dump({ANA: '1a' * 32, BOB: '2b' * 32}, open(KEYS, 'w'))
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18887
role = sys.argv[2] if len(sys.argv) > 2 else 'a'
ME, PEER = (ANA, BOB) if role == 'a' else (BOB, ANA)
now = int(time.time())
timeline = [{'message_id': '%064x' % 1, 'from': PEER, 'direction': 'received', 'plaintext': 'Hi, is this really you?', 'timeline_at': now - 600},
            {'message_id': '%064x' % 2, 'from': ME, 'direction': 'sent', 'plaintext': 'Yes! Let us compare safety numbers.', 'timeline_at': now - 300}]


class Wnd(MarmotEngine):
    """The real engine; only the daemon (`_execute`) is a stand-in, answering like the patched wnd (issue 887)."""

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
            return {'accounts': [{'account_id': ME, 'npub': fx.addresses.npub_encode(ME), 'profile': {'display_name': NAMES[ME]}}]}
        if name == 'Users':
            key = command['Users']['command']['Show']['pubkey']
            return {'user': {'display_name': NAMES.get(key, '')}}
        if name == 'Messages':
            return {'account_id': ME, 'messages': [dict(m, group_id=CHAT, kind=9) for m in timeline]}
        sub = command['Groups']['command']
        op = sub if isinstance(sub, str) else next(iter(sub))
        if op == 'List':
            return {'groups': [{'group_id': CHAT, 'name': NAMES[PEER]}]}
        if op == 'Invites':
            return {'invites': []}
        if op == 'Members':
            keys = json.load(open(KEYS))
            return {'members': [{'account_id': k, 'member_id': k, 'npub': fx.addresses.npub_encode(k), 'display_name': NAMES[k],
                                 'local': k == ME, **({'signature_key': keys[k]} if keys.get(k) else {})} for k in (ANA, BOB)]}
        raise AssertionError('unexpected daemon call %r' % (command,))


tmp = os.path.join(OUT, role); os.makedirs(tmp + '/data', exist_ok=True)
engine = Wnd(tmp)
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
inbox.marmot()
token, session = server.auth.create()
open(os.path.join(OUT, 'state-%s.json' % role), 'w').write(json.dumps({'port': port, 'origin': origin, 'cookie': token, 'csrf': session['csrf'], 'data': tmp}))


def loop():
    while True:
        time.sleep(1)
        try:
            engine._forget_members()
            inbox.marmot()
        except Exception as e:
            print('mirror', e, flush=True)


threading.Thread(target=loop, daemon=True).start()
print('ready', port, flush=True)
server.serve_forever()
