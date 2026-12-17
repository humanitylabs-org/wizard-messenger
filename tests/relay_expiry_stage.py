"""Usage: RELAY_STAGE_DIR=<dir> python tests/relay_expiry_stage.py <port>, then node tests/relay_expiry_browser.cjs.
Issue 883: a real ViewServer + real UnifiedInbox store over the REAL MarmotEngine (dms, invites, messages, Ask /
Invite again, relay_gap) with only the wnd daemon replaced by a stand-in. This Wizard last ran 40 days ago:
- Bob Stone: a Wizard chat with messages from before and after the absence (the gap line shows between them);
- Carol Diaz: a chat this Wizard can no longer read (wnd says unrecoverable): listed, "You were away too long", Ask;
- Dan Moss: my invitation from 31 days ago that was never answered: "Invitation may have expired", Invite again;
- Eve Hart: her invitation to me, first listed here 31 days ago: shown as expired, no Accept.
Every daemon Create (a fresh invitation) is written to <dir>/sent.json."""
import json, os, sys, tempfile, threading, time
from unittest.mock import patch
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('RELAY_STAGE_DIR') or tempfile.mkdtemp(); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
from engine import MarmotEngine
from web import ViewServer
from unified import UnifiedInbox

ME = fx.KEY
DAY = 86400
now = int(time.time())
PEOPLE = {'c' * 64: ('b' * 64, 'Bob Stone'), 'd' * 64: ('4' * 64, 'Carol Diaz'), 'e' * 64: ('2' * 64, 'Dan Moss')}
INVITE = 'f' * 64
EVE = '3' * 64
BOB_CHAT, CAROL_CHAT, DAN_CHAT = 'c' * 64, 'd' * 64, 'e' * 64
created = []


def mid(n):
    return '%064x' % n


timeline = {BOB_CHAT: [
    {'message_id': mid(1), 'from': 'b' * 64, 'direction': 'received', 'plaintext': 'Back from the trip?', 'timeline_at': now - 41 * DAY},
    {'message_id': mid(2), 'from': ME, 'direction': 'sent', 'plaintext': 'Not yet, offline for a while', 'timeline_at': now - 41 * DAY + 300},
    {'message_id': mid(3), 'from': ME, 'direction': 'sent', 'plaintext': 'I am back. Did I miss anything?', 'timeline_at': now - 60},
], DAN_CHAT: []}


class Wnd(MarmotEngine):
    """The real engine; only the daemon (`_execute`) is a stand-in, answering like wnd."""

    def __init__(self, data):
        with patch.dict(os.environ, {'XDG_RUNTIME_DIR': data + '/runtime', 'MESSENGER_WND_GUARD': '0'}):
            super().__init__(data + '/data', ['wss://relay.invalid'])
        self.groups = {BOB_CHAT: {}, CAROL_CHAT: {'unrecoverable': True}, DAN_CHAT: {}}
        self.invited = {INVITE}

    def status(self):
        return {'state': 'ready', 'account_configured': True}

    def contacts(self):
        return {'contacts': []}

    def _execute(self, command, **kwargs):
        name = next(iter(command)) if isinstance(command, dict) else command
        if name == 'Whoami':
            return {'accounts': [{'account_id': ME, 'npub': fx.addresses.npub_encode(ME)}]}
        if name == 'Messages':
            g = command['Messages']['command']['Timeline']['command']['List']['group_id']
            return {'account_id': ME, 'messages': [dict(m, group_id=g, kind=9) for m in timeline.get(g, [])]}
        if name == 'Media':  # issue 886: a new chat names the media server (SetEndpoints)
            return {}
        sub = command['Groups']['command']
        op = sub if isinstance(sub, str) else next(iter(sub))
        if op == 'List':
            return {'groups': [{'group_id': g, 'name': PEOPLE[g][1], **flags} for g, flags in self.groups.items()]}
        if op == 'Invites':
            return {'invites': [{'group_id': g, 'name': 'Eve Hart', 'pending_confirmation': True} for g in self.invited]}
        if op == 'Members':
            g = sub['Members']['group_id']
            peer, label = PEOPLE.get(g, (EVE, 'Eve Hart'))
            return {'members': [{'account_id': ME, 'member_id': ME, 'display_name': 'James'},
                                {'account_id': peer, 'member_id': peer, 'display_name': label}]}
        if op == 'Create':
            key = sub['Create']['members'][0]
            g = '%064x' % (0xa0 + len(created))
            PEOPLE[g] = (key, next(label for k, label in PEOPLE.values() if k == key))
            self.groups[g] = {}
            timeline[g] = []
            created.append({'group': g, 'members': sub['Create']['members'], 'retention': sub['Create']['retention']})
            return {'group_id': g, 'name': sub['Create']['name']}
        if op in ('Accept', 'Decline'):
            self.invited.discard(sub[op]['group_id'])
            return {}
        raise AssertionError('unexpected daemon call %r' % (command,))


tmp = tempfile.mkdtemp(dir=OUT)
# This Wizard last ran 40 days ago; Dan's invitation went out 31 days ago, Eve's was first listed 31 days ago.
os.makedirs(tmp + '/data', exist_ok=True)
json.dump({'last_alive': now - 40 * DAY, 'gaps': [], 'invites_sent': {DAN_CHAT: {'at': now - 31 * DAY}},
           'invites_seen': {INVITE: now - 31 * DAY}, 'replaced': {}}, open(tmp + '/data/relay-expiry.json', 'w'))
engine = Wnd(tmp)
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18883
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
inbox.marmot()  # the box's mirror: Bob's and Dan's chats as inbox threads (Carol's has nothing left to read)
token, session = server.auth.create()
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps({'port': port, 'origin': origin, 'cookie': token, 'csrf': session['csrf'], 'data': tmp}))


def loop():
    while True:
        time.sleep(0.4)
        open(os.path.join(OUT, 'sent.json'), 'w').write(json.dumps({'created': created}))


threading.Thread(target=loop, daemon=True).start()
print('ready', port, flush=True)
server.serve_forever()
