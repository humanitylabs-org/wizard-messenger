"""Usage: AGENT_STAGE_DIR=<dir> python tests/bridge_refused_stage.py <port>, then node tests/bridge_refused_browser.cjs.
Disposable staging for issue 540 (Instagram shows as connected while Instagram refuses every request).

Real ViewServer + real ConnectorInbox on a data folder made by the real unified_setup + connector_setup (Instagram
enabled), so the bridge config is the one a box writes. The Instagram bridge itself is faked by a loopback HTTP server
that answers the provisioning /whoami exactly like a logged-in mautrix-meta: one login, state_event CONNECTED.
The bridge's own error log lands where the real bridge writes it (<data>/instagram/<BRIDGE_ERROR_LOG>); the browser
test appends mautrix-meta's real "Failed to handle frame ... 1357031" lines there to make Instagram refuse the account.
One Instagram chat and one Telegram chat with an older incoming message each. Matrix is never contacted.
Issue 544: a stand-in Notifications app records every `notify` call Messenger makes in <dir>/notifications.json, and
the account-alerts loop runs every 2 s (60 s on a box), always on (no switch).
Writes <dir>/state.json.
"""
import json, os, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR') or tempfile.mkdtemp(prefix='bridge-refused-stage-'); os.makedirs(OUT, exist_ok=True)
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
import bridge_health
import account_alerts

data = Path(tempfile.mkdtemp(dir=OUT))
with patch.dict(os.environ, {'TELEGRAM_API_ID': '', 'TELEGRAM_API_HASH': ''}):
    setup(data)
setup_connectors(data, {'instagram'})


class Bridge(BaseHTTPRequestHandler):
    """mautrix-meta's provisioning API as far as Messenger reads it: logged in and CONNECTED."""
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path.split('?')[0] != '/_matrix/provision/v3/whoami':
            self.send_response(404); self.end_headers(); return
        body = json.dumps({'logins': [{'id': '17841400000000001', 'name': 'miguel.example', 'state': {'state_event': 'CONNECTED', 'timestamp': int(time.time())}}],
                           'login_flows': [{'id': 'instagram', 'name': 'Instagram'}, {'id': 'android', 'name': 'Android'}]}).encode()
        self.send_response(200); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)


bridge = ThreadingHTTPServer(('127.0.0.1', 0), Bridge)
threading.Thread(target=bridge.serve_forever, daemon=True).start()
conf_path = data / 'unified' / 'connectors.json'
conf = json.loads(conf_path.read_text()); conf['instagram']['url'] = 'http://127.0.0.1:%d' % bridge.server_port
conf_path.write_text(json.dumps(conf))

engine = fx.FakeEngine(); engine.ready = True; engine.data = str(data)
engine.dms = lambda: {'dms': []}; engine.invites = lambda: {'invites': []}; engine.messages = lambda *a, **k: {'messages': []}
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18540
origin = 'http://127.0.0.1:%d' % port
with patch.dict(os.environ, {'UNIFIED_ENABLED': '0'}):
    server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
server.RequestHandlerClass = ConnectorViewHandler
inbox = ConnectorInbox(str(data), engine); server.unified = inbox
inbox.matrix_token = lambda: 'staged'
inbox.mx = lambda *a, **k: {'event_id': '$staged'}

CHATS = {'instagram': ('!ig', 'Ana (Instagram)'), 'telegram': ('!tg', 'Zoe (Telegram)')}
people, t = {}, int(time.time() * 1000) - 2 * 3600 * 1000  # the last messages came in two hours ago
for network, (room, name) in CHATS.items():
    ident = inbox.store.identity(network, room, name)
    meta = {'network': network, 'kind': 'person', 'label': name, 'names': {'@%s_1:messenger.internal' % network: name}, 'v': 99}
    with inbox.store.db() as db:
        db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', (room, json.dumps(meta)))
    inbox.rooms[room] = meta
    t += 60000
    inbox.ingest(ident, meta, {'event_id': '$hi-' + network, 'type': 'm.room.message', 'sender': '@%s_1:messenger.internal' % network,
                               'origin_server_ts': t, 'content': {'msgtype': 'm.text', 'body': 'see you at 3?'}})
    people[network] = ident['person_id']
# Issue 945: Rob is one person on Telegram and Instagram (a merged chat); his newest message came on Telegram.
rob = {}
for network, room in (('instagram', '!rob-ig'), ('telegram', '!rob-tg')):
    ident = inbox.store.identity(network, room, 'Rob')
    meta = {'network': network, 'kind': 'person', 'label': 'Rob', 'names': {'@%s_rob:messenger.internal' % network: 'Rob'}, 'v': 99}
    with inbox.store.db() as db:
        db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', (room, json.dumps(meta)))
    inbox.rooms[room] = meta
    t += 60000
    inbox.ingest(ident, meta, {'event_id': '$rob-' + network, 'type': 'm.room.message', 'sender': '@%s_rob:messenger.internal' % network,
                               'origin_server_ts': t, 'content': {'msgtype': 'm.text', 'body': 'hi from Rob on ' + network}})
    rob[network] = ident
inbox.store.attach_identity(rob['telegram']['id'], rob['instagram']['person_id'])
people['rob'] = rob['instagram']['person_id']
token, session = server.auth.create()
log = data / 'instagram' / bridge_health.BRIDGE_ERROR_LOG
account_alerts.watch(inbox, every=2)  # what ConnectorInbox.start() runs on a box, every minute
state = {'port': port, 'origin': origin, 'cookie': token, 'people': people, 'data': str(data), 'instagram_log': str(log),
         'instagram_room': CHATS['instagram'][0], 'notifications': NOTES}
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps(state))


def incoming_later():
    """Touch <dir>/incoming to have a new Instagram message come through (the account works again)."""
    flag, n = os.path.join(OUT, 'incoming'), 0
    while True:
        time.sleep(0.5)
        if os.path.exists(flag):
            os.remove(flag); n += 1
            room, name = CHATS['instagram']
            inbox.ingest(inbox.store.identity('instagram', room, name), inbox.rooms[room],
                         {'event_id': '$back%d' % n, 'type': 'm.room.message', 'sender': '@instagram_1:messenger.internal',
                          'origin_server_ts': int(time.time() * 1000), 'content': {'msgtype': 'm.text', 'body': 'got it!'}})


threading.Thread(target=incoming_later, daemon=True).start()
print('ready', flush=True)
server.serve_forever()
