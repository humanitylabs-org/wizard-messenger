"""Usage: AGENT_STAGE_DIR=<dir> python tests/line_signin_stage.py <port>, then node tests/line_signin_browser.cjs.
Disposable staging for issue 637 (LINE's E2EE keys go out of date: "[Unable to decrypt LINE message.]" and no prompt).

Real ViewServer + real ConnectorInbox on a data folder made by the real unified_setup + connector_setup (LINE
enabled). The LINE bridge is a loopback stand-in for beeper/line's provisioning API: /whoami answers with the state
beeper/line 6ea0619 sends while ForceFullE2EELogin is set (BAD_CREDENTIALS, line-e2ee-key-missing, RELOGIN, Beeper's
words), and an email sign-in reaches the PIN step. A LINE group "Trip group" holds older messages; touching
<dir>/locked makes three of beeper/line's "[Unable to decrypt LINE message.]" notices arrive live, touching
<dir>/connected makes the bridge say CONNECTED. A stand-in Notifications app records every `notify` call in
<dir>/notifications.json, and the background loop (account_alerts.watch) runs every 2 s (60 s on a box).
Writes <dir>/state.json.
"""
import json, os, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR') or tempfile.mkdtemp(prefix='line-signin-stage-'); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
NOTES = os.path.join(OUT, 'notifications.json')


class Notifications(BaseHTTPRequestHandler):
    """The Notifications app's MCP `notify` tool as Messenger calls it: records the arguments, answers a result."""
    def log_message(self, *a): pass
    def do_POST(self):
        call = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
        notes = json.loads(open(NOTES).read()) if os.path.exists(NOTES) else []
        notes.append(dict(call.get('params', {}).get('arguments') or {}, at=int(time.time())))
        open(NOTES, 'w').write(json.dumps(notes, indent=1))
        body = json.dumps({'jsonrpc': '2.0', 'id': call.get('id'), 'result': {'content': [{'type': 'text', 'text': 'ok'}]}}).encode()
        self.send_response(200); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)


notifications = ThreadingHTTPServer(('127.0.0.1', 0), Notifications)
threading.Thread(target=notifications.serve_forever, daemon=True).start()
os.environ['MESSENGER_NOTIFICATIONS_URL'] = 'http://127.0.0.1:%d/mcp' % notifications.server_port
import test_web as fx
from web import ViewServer
from connector_web import ConnectorViewHandler
from connector_inbox import ConnectorInbox
from unified_setup import setup
from connector_setup import setup_connectors
import account_alerts
import phone_notify

data = Path(tempfile.mkdtemp(dir=OUT))
with patch.dict(os.environ, {'TELEGRAM_API_ID': '', 'TELEGRAM_API_HASH': ''}):
    setup(data)
setup_connectors(data, {'line'})

BRIDGE = {'state': 'outdated', 'calls': []}
# What beeper/line 6ea0619 sends at every start while the login's ForceFullE2EELogin is set (sendMissingE2EEKeyState).
OUTDATED = {'state_event': 'BAD_CREDENTIALS', 'error': 'line-e2ee-key-missing', 'user_action': 'RELOGIN',
            'message': 'LINE encryption keys are unavailable. Reconnect LINE in Beeper to restore message decryption.'}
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
        n = int(self.headers.get('Content-Length') or 0)
        body = json.loads(self.rfile.read(n) or b'{}')
        p = self.path.split('?')[0]
        BRIDGE['calls'].append('POST ' + p + ' ' + ','.join(sorted(body)))
        if p == '/_matrix/provision/v3/login/start/dev.highest.matrix.line.email_login':
            return self.reply({'login_id': 'L1', 'type': 'user_input', 'step_id': 'dev.highest.matrix.line.enter_creds',
                               'instructions': 'Enter your LINE email and password',
                               'user_input': {'fields': [{'type': 'email', 'id': 'email', 'name': 'Email'},
                                                         {'type': 'password', 'id': 'password', 'name': 'Password'}]}})
        if p.startswith('/_matrix/provision/v3/login/step/L1/dev.highest.matrix.line.enter_creds'):
            return self.reply({'login_id': 'L1', 'type': 'display_and_wait', 'step_id': 'dev.highest.matrix.line.enter_pin',
                               'instructions': 'Please open the LINE app on your mobile device and enter this PIN code: **482913**\n\nAfter entering the code, click Continue below.',
                               'display_and_wait': {'type': 'nothing'}})
        if p.startswith('/_matrix/provision/v3/login/step/L1/dev.highest.matrix.line.enter_pin'):
            time.sleep(25)
            return self.reply({'errcode': 'M_UNKNOWN', 'error': 'PIN not entered'}, 400)
        self.reply({'errcode': 'M_NOT_FOUND'}, 404)


bridge = ThreadingHTTPServer(('127.0.0.1', 0), Bridge)
threading.Thread(target=bridge.serve_forever, daemon=True).start()
conf_path = data / 'unified' / 'connectors.json'
conf = json.loads(conf_path.read_text()); conf['line']['url'] = 'http://127.0.0.1:%d' % bridge.server_port
conf_path.write_text(json.dumps(conf))

engine = fx.FakeEngine(); engine.ready = True; engine.data = str(data)
engine.dms = lambda: {'dms': []}; engine.invites = lambda: {'invites': []}; engine.messages = lambda *a, **k: {'messages': []}
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18637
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

ROOM, NAME, AIKO = '!trip', 'Trip group', '@line_u1:messenger.internal'
ident = inbox.store.identity('line', ROOM, NAME, 'group')
meta = {'network': 'line', 'kind': 'group', 'label': NAME, 'names': {AIKO: 'Aiko'}, 'v': 99}
with inbox.store.db() as db:
    db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', (ROOM, json.dumps(meta)))
inbox.rooms[ROOM] = meta
t = int(time.time() * 1000) - 2 * 3600 * 1000
for i, body in enumerate(['Are we still on for Saturday?', '[Unable to decrypt LINE message.]', 'ok see you there']):
    inbox.ingest(ident, meta, {'event_id': '$old%d' % i, 'type': 'm.room.message', 'sender': AIKO, 'origin_server_ts': t + i * 60000,
                               'content': {'msgtype': 'm.notice' if body.startswith('[') else 'm.text', 'body': body}})
token, session = server.auth.create()
BASE = 'https://box.example.ts.net/messenger/'
inbox.store.put(phone_notify.KV_BASE, BASE)  # what the view tells the box: its https address
account_alerts.watch(inbox, every=2)  # what ConnectorInbox.start() runs on a box, every minute
state = {'port': port, 'origin': origin, 'base': BASE, 'cookie': token, 'person': ident['person_id'], 'data': str(data), 'notifications': NOTES}
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps(state))


def control():
    """<dir>/locked: three undecryptable LINE messages arrive live. <dir>/connected: the bridge says CONNECTED."""
    n = 0
    while True:
        time.sleep(0.3)
        if os.path.exists(os.path.join(OUT, 'locked')):
            os.remove(os.path.join(OUT, 'locked'))
            for _ in range(3):
                n += 1
                inbox.ingest(ident, meta, {'event_id': '$locked%d' % n, 'type': 'm.room.message', 'sender': AIKO,
                                           'origin_server_ts': int(time.time() * 1000),
                                           'content': {'msgtype': 'm.notice', 'body': '[Unable to decrypt LINE message.]'}}, live=True)
                time.sleep(0.2)
        if os.path.exists(os.path.join(OUT, 'connected')):
            os.remove(os.path.join(OUT, 'connected'))
            BRIDGE['state'] = 'connected'


threading.Thread(target=control, daemon=True).start()
print('ready', flush=True)
server.serve_forever()
