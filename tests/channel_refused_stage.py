"""Usage: CHANNEL_STAGE_DIR=<dir> python tests/channel_refused_stage.py <port>, then node tests/channel_refused_browser.cjs.
Issue 757: a Telegram channel where the owner may not post (Synapse answers 403 M_FORBIDDEN) next to a group where he
may. Real ViewServer + real UnifiedInbox store; only the private homeserver's HTTP is faked (unified.http), so the
box's own error handling runs. Prints 'ready'; state.json has the port, owner cookie and person ids. Oscar's drafts are made here (as that agent)."""
import json, os, sys, tempfile, threading, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('CHANNEL_STAGE_DIR') or tempfile.mkdtemp(prefix='channel757-'); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
import unified
from web import ViewServer
from unified import UnifiedInbox
from drafts import Drafts
from engine import EngineError

OWNER = '@owner:messenger.internal'
LEVELS = {  # what the bridge wrote: the channel ghost may post, the owner (no entry) may not
    '!chan': {'events_default': 42, 'users_default': 0, 'users': {'@telegram_channel-5774307353:messenger.internal': 75}},
    '!group': {'events_default': 0, 'users_default': 0, 'users': {OWNER: 95}},
    # A room whose cached levels let the owner post, but the homeserver refuses anyway (levels changed meanwhile).
    '!stale': {'events_default': 0, 'users_default': 0, 'users': {}},
    '!stale2': {'events_default': 0, 'users_default': 0, 'users': {}},
    '!free': {'events_default': 0, 'users_default': 0, 'users': {}},
}
NAMES = {'!chan': 'Wingman Connect', '!group': 'Beta testers', '!stale': 'Old Portal', '!stale2': 'Second Portal', '!free': 'Family'}
REFUSED = ('!chan', '!stale', '!stale2')
sent = []


def state(room):
    bridge = {'type': 'm.bridge', 'state_key': 'x', 'sender': '@telegrambot:messenger.internal', 'content': {'protocol': {'id': 'telegram'}, 'channel': {'id': room, 'displayname': NAMES[room]},
              'com.beeper.room_type.v2': 'group'}}
    return [bridge, {'type': 'm.room.power_levels', 'state_key': '', 'content': LEVELS[room]},
            {'type': 'm.room.name', 'state_key': '', 'content': {'name': NAMES[room]}},
            {'type': 'm.room.member', 'state_key': OWNER, 'content': {'membership': 'join'}}]


def fake_http(base, path, method='GET', body=None, token='', timeout=15):
    room = next((r for r in LEVELS if '/rooms/' + r.replace('!', '%21') in path or '/rooms/' + r in path), None)
    if method == 'PUT' and '/send/' in path:
        sent.append({'room': room, 'path': path, 'body': body})
        if room in REFUSED:  # Synapse: the owner's power is below events_default
            raise EngineError('upstream_rejected', 'Upstream rejected the request (M_FORBIDDEN)', 502)
        return {'event_id': '$sent%d' % len(sent)}
    if room and path.endswith('/state'):
        return state(room)
    if room and '/state/m.room.power_levels' in path:
        return LEVELS[room]
    return {}


unified.http = fake_http
tmp = tempfile.mkdtemp(dir=OUT)
engine = fx.FakeEngine(); engine.data = tmp; engine.ready = True
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18757
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
inbox.owner = OWNER
inbox.matrix_token = lambda: 'staged'
inbox.provision = lambda path, method='GET', body=None, query=None, timeout=65: (sent.append({'room': 'bridge', 'path': path, 'body': {'body': method}}), {})[1]
now = int(time.time() * 1000)
people = {}
for room, name in NAMES.items():
    ident = inbox.store.identity('telegram', room, name, 'group')
    inbox.room_meta(room, {'state': {'events': state(room)}})
    inbox.store.add_message('$' + room[1:] + '1', ident, '@telegram_1:messenger.internal', False, 'Hello from ' + name, now - 600000)
    people[room[1:]] = ident
server.drafts = Drafts(tmp)
oscar = {'id': 'agent:oscar', 'name': 'Oscar'}
for room, texts in (('chan', ['Join us Thursday at 7pm']), ('stale', ['Old news is good news']),
                    ('stale2', ['First stacked draft', 'Second stacked draft']), ('group', ['Group draft one', 'Group draft two'])):
    for words in texts:
        server.drafts.dispatch('POST', [], {'person_id': people[room]['person_id'], 'identity_id': people[room]['id'], 'text': words},
                               inbox, owner=False, actor=oscar)
token, _ = server.auth.create()
info = {'port': port, 'origin': origin, 'cookie': token, 'data': tmp, **{k: v['person_id'] for k, v in people.items()}}
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps(info))
threading.Thread(target=lambda: [time.sleep(0.5) or open(os.path.join(OUT, 'sent.json'), 'w').write(json.dumps(sent)) for _ in iter(int, 1)], daemon=True).start()
print('ready', OUT, flush=True)
server.serve_forever()
