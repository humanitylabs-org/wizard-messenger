"""Usage: SIGNIN_LINK_STAGE_DIR=<dir> python tests/signin_link_stage.py <port>, then node tests/signin_link_browser.cjs.
Issue 774 (switch signin-link): a LINE chat whose login is signed out says so in place of the message box (issue 762);
with the switch on, "Sign in to LINE again" in that line opens LINE's sign-in card.

Real ViewServer + real ConnectorInbox on a data folder made by the real unified_setup + connector_setup (LINE
enabled), as tests/line_signin_stage.py (issue 637). The LINE bridge is a loopback stand-in for beeper/line's
provisioning API: /whoami says the only login is signed out (BAD_CREDENTIALS, RELOGIN). Aiko's one-on-one chat is a
room of that login (m.bridge receiver), with no room on a live login, so the chat cannot be sent into.
Writes <dir>/state.json (port, origin, owner cookie, Aiko's person id) and prints 'ready'.
"""
import json, os, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('SIGNIN_LINK_STAGE_DIR') or tempfile.mkdtemp(prefix='signin-link-774-'); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
from web import ViewServer
from connector_web import ConnectorViewHandler
from connector_inbox import ConnectorInbox
from unified_setup import setup
from connector_setup import setup_connectors
import signed_out_login

data = Path(tempfile.mkdtemp(dir=OUT))
with patch.dict(os.environ, {'TELEGRAM_API_ID': '', 'TELEGRAM_API_HASH': ''}):
    setup(data)
setup_connectors(data, {'line'})

BRIDGE = {'state': 'outdated', 'calls': []}  # what the stand-in LINE bridge answers
# The login is signed out (bridgev2 /whoami state of a dead session).
OUTDATED = {'state_event': 'BAD_CREDENTIALS', 'error': 'line-logged-out', 'user_action': 'RELOGIN',
            'message': 'You were logged out of LINE.'}
FLOWS = [{'id': 'dev.highest.matrix.line.qr_login', 'name': 'QR code', 'description': 'Scan a QR code'},
         {'id': 'dev.highest.matrix.line.email_login', 'name': 'Email', 'description': 'Email and password'}]


class Bridge(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def reply(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        BRIDGE['calls'].append('GET ' + self.path.split('?')[0])
        if self.path.startswith('/_matrix/provision/v3/whoami'):
            st = dict(OUTDATED, timestamp=int(time.time())) if BRIDGE['state'] == 'outdated' else {'state_event': 'CONNECTED', 'timestamp': int(time.time())}
            return self.reply({'network': {'displayname': 'LINE'}, 'login_flows': FLOWS, 'homeserver': 'messenger.internal',
                               'logins': [{'id': 'u0f3', 'name': 'Owner', 'state': st, 'space_room': ''}]})
        self.reply({'errcode': 'M_NOT_FOUND'}, 404)

    def do_POST(self):
        BRIDGE['calls'].append('POST ' + self.path.split('?')[0])
        self.reply({'errcode': 'M_NOT_FOUND'}, 404)


bridge = ThreadingHTTPServer(('127.0.0.1', 0), Bridge)
threading.Thread(target=bridge.serve_forever, daemon=True).start()
conf_path = data / 'unified' / 'connectors.json'
conf = json.loads(conf_path.read_text()); conf['line']['url'] = 'http://127.0.0.1:%d' % bridge.server_port
conf_path.write_text(json.dumps(conf))

engine = fx.FakeEngine(); engine.ready = True; engine.data = str(data)
engine.dms = lambda: {'dms': []}; engine.invites = lambda: {'invites': []}; engine.messages = lambda *a, **k: {'messages': []}
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18774
origin = 'http://127.0.0.1:%d' % port
with patch.dict(os.environ, {'UNIFIED_ENABLED': '0'}):
    server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
server.RequestHandlerClass = ConnectorViewHandler
def sender(network, base, path, method, body, token, timeout):  # stand-in for the isolated owner sender
    from unified import http
    return http(base, path, method, body, token, timeout)


inbox = ConnectorInbox(str(data), engine, sender=sender); server.unified = inbox
inbox.connectors.ensure_owner = lambda: 'staged'
inbox.matrix_token = lambda: 'staged'
inbox.mx = lambda *a, **k: {'event_id': '$staged'}

ROOM, NAME, AIKO = '!aiko', 'Aiko', '@line_u1:messenger.internal'
ident = inbox.store.identity('line', ROOM, NAME)
# A room of the signed-out login u0f3 (split portals: portal = the contact, receiver = the login), no live twin.
meta = {'network': 'line', 'kind': 'person', 'label': NAME, 'names': {AIKO: NAME}, 'portal': 'u1', 'receiver': 'u0f3', 'v': 99}
with inbox.store.db() as db:
    db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', (ROOM, json.dumps(meta)))
inbox.rooms[ROOM] = meta
t = int(time.time() * 1000) - 2 * 3600 * 1000
for i, body in enumerate(['Are we still on for Saturday?', 'Let me know!']):
    inbox.ingest(ident, meta, {'event_id': '$old%d' % i, 'type': 'm.room.message', 'sender': AIKO, 'origin_server_ts': t + i * 60000,
                               'content': {'msgtype': 'm.text', 'body': body}})
signed_out_login.remember(inbox.store, {'line': ['u0f3']})  # what the box keeps from the bridge's /whoami
token, session = server.auth.create()
state = {'port': port, 'origin': origin, 'cookie': token, 'person': ident['person_id'], 'data': str(data)}
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps(state))
print('ready', flush=True)
server.serve_forever()
