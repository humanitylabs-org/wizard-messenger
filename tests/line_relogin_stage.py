"""Usage: RELOGIN_STAGE_DIR=<dir> python tests/line_relogin_stage.py <port>, then node tests/line_relogin_browser.cjs.
Issue 773: the owner signs in to the SAME LINE account again. Before, the box knew the login as signed out (its
provisioning /whoami said BAD_CREDENTIALS, as beeper/line sends the moment LINE logs the old session out); right
after the new sign-in /whoami says CONNECTED for the same login id (beeper/line reuses the login: its id is the
account's mid). The existing chats (one-on-one "Aiko" and group "Trip group") must be sendable straight away.

Real ViewServer + real ConnectorInbox on a data folder made by the real unified_setup + connector_setup (LINE
enabled). The LINE bridge is a loopback stand-in for beeper/line's provisioning API; only the private homeserver's
HTTP (room state, sends) is faked. The box's sync loop (learn_me, every second here; it throttles itself as on a box)
runs in the background. Touching <dir>/relogin makes the bridge say CONNECTED (the new sign-in). Sends land in
<dir>/sent.json. Writes <dir>/state.json.
"""
import json, os, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('RELOGIN_STAGE_DIR') or tempfile.mkdtemp(prefix='line-relogin-773-'); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
from web import ViewServer
from connector_web import ConnectorViewHandler
from connector_inbox import ConnectorInbox
from unified_setup import setup
from connector_setup import setup_connectors

data = Path(tempfile.mkdtemp(dir=OUT))
with patch.dict(os.environ, {'TELEGRAM_API_ID': '', 'TELEGRAM_API_HASH': ''}):
    setup(data)
setup_connectors(data, {'line'})

LOGIN = 'u0f3a9c1'  # the owner's LINE mid: the login id before and after signing in again
BRIDGE = {'state': 'signed_out'}
# What beeper/line 6ea0619 sends when LINE logs the old session out (invalidateSessionLocked).
SIGNED_OUT = {'state_event': 'BAD_CREDENTIALS', 'error': 'line-logged-out', 'user_action': 'RELOGIN',
              'info': {'line_error_reason': 'V3_TOKEN_CLIENT_LOGGED_OUT'}}


class Bridge(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def reply(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        if self.path.startswith('/_matrix/provision/v3/whoami'):
            st = dict(SIGNED_OUT) if BRIDGE['state'] == 'signed_out' else {'state_event': 'CONNECTED'}
            st['timestamp'] = int(time.time())
            return self.reply({'network': {'displayname': 'LINE'}, 'login_flows': [], 'homeserver': 'messenger.internal',
                               'logins': [{'id': LOGIN, 'name': 'Owner', 'state': st, 'space_room': ''}]})
        self.reply({'errcode': 'M_NOT_FOUND'}, 404)


bridge = ThreadingHTTPServer(('127.0.0.1', 0), Bridge)
threading.Thread(target=bridge.serve_forever, daemon=True).start()
conf_path = data / 'unified' / 'connectors.json'
conf = json.loads(conf_path.read_text()); conf['line']['url'] = 'http://127.0.0.1:%d' % bridge.server_port
conf_path.write_text(json.dumps(conf))

OWNER, BOT = '@owner:messenger.internal', '@linebot:messenger.internal'
ROOMS = {'!aiko': ('Aiko', 'dm', 'u11aa'), '!trip': ('Trip group', 'group', 'c22bb')}
sent = []


def room_state(room):
    name, kind, portal = ROOMS[room]
    peer = '@line_%s:messenger.internal' % (portal if kind == 'dm' else 'u33cc')
    return [{'type': 'm.bridge', 'state_key': 'x', 'sender': BOT,
             'content': {'protocol': {'id': 'line'}, 'com.beeper.room_type': kind if kind == 'dm' else '',
                         'channel': {'id': portal, 'displayname': name, 'fi.mau.receiver': LOGIN}}},
            {'type': 'm.room.name', 'state_key': '', 'content': {'name': name}},
            {'type': 'm.room.member', 'state_key': peer, 'content': {'membership': 'join', 'displayname': 'Aiko' if kind == 'dm' else 'Ken'}},
            {'type': 'm.room.member', 'state_key': '@line_u44dd:messenger.internal', 'content': {'membership': 'join' if kind != 'dm' else 'leave', 'displayname': 'Mei'}},
            {'type': 'm.room.member', 'state_key': OWNER, 'content': {'membership': 'join'}}]


def mx(path, method='GET', body=None, timeout=15):
    from urllib.parse import unquote
    room = unquote(path.split('/')[2]) if path.startswith('/rooms/') else ''
    if method == 'PUT' and '/send/' in path:
        sent.append({'room': room, 'body': body})
        open(os.path.join(OUT, 'sent.json'), 'w').write(json.dumps(sent))
        return {'event_id': '$sent%d' % len(sent)}
    if room in ROOMS and path.endswith('/state'):
        return room_state(room)
    return {}


engine = fx.FakeEngine(); engine.ready = True; engine.data = str(data)
engine.dms = lambda: {'dms': []}; engine.invites = lambda: {'invites': []}; engine.messages = lambda *a, **k: {'messages': []}
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18773
origin = 'http://127.0.0.1:%d' % port
with patch.dict(os.environ, {'UNIFIED_ENABLED': '0'}):
    server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
server.RequestHandlerClass = ConnectorViewHandler
inbox = ConnectorInbox(str(data), engine, sender=lambda **k: {}); server.unified = inbox
inbox.connectors.ensure_owner = lambda: 'staged'
inbox.matrix_token = lambda: 'staged'
inbox.owner = OWNER
inbox.mx = mx
inbox.store.put('matrix_token', 'staged')
open(os.path.join(OUT, 'sent.json'), 'w').write('[]')
t = int(time.time() * 1000) - 3600 * 1000
people = {}
for i, room in enumerate(ROOMS):
    meta = inbox.room_meta(room, {'state': {'events': room_state(room)}})
    ident = inbox.store.identity('line', room, meta['label'], meta['kind'])
    people[room] = ident['person_id']
    sender = '@line_%s:messenger.internal' % (ROOMS[room][2] if meta['kind'] == 'dm' else 'u33cc')
    inbox.ingest(ident, meta, {'event_id': '$old%d' % i, 'type': 'm.room.message', 'sender': sender, 'origin_server_ts': t + i * 60000,
                               'content': {'msgtype': 'm.text', 'body': 'Are we still on for Saturday?' if i else 'Did you get my photos?'}})


def loop():
    """What the box's sync loop does about logins: learn_me() (it asks /whoami at most every 5 minutes)."""
    while True:
        try:
            inbox.learn_me()
        except Exception as error:
            print('learn_me failed: %r' % error, flush=True)
        if os.path.exists(os.path.join(OUT, 'relogin')):
            os.remove(os.path.join(OUT, 'relogin'))
            BRIDGE['state'] = 'connected'  # the owner signed in to the same LINE account again
            if hasattr(inbox.connectors, 'signed_in'):
                inbox.connectors.signed_in('line')  # what the sign-in flow's last step calls (connectors.remember)
        time.sleep(0.5)


inbox.learn_me()  # the box already knew the old session as signed out
threading.Thread(target=loop, daemon=True).start()
token, _ = server.auth.create()
state = {'port': port, 'origin': origin, 'cookie': token, 'aiko': people['!aiko'], 'trip': people['!trip'], 'data': str(data)}
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps(state))
print('ready', OUT, flush=True)
server.serve_forever()
