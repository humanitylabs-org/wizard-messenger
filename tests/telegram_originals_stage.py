"""Usage: AGENT_STAGE_DIR=<dir> python tests/telegram_originals_stage.py <port>, then
node tests/telegram_originals_browser.cjs. Issue 525 (always on).

A real ViewServer + real UnifiedInbox store with one Telegram chat holding three bridge "Too large file" lines, plus a
stand-in for the patched Telegram bridge (plumbing/telegram-bridge/originals.patch) on its own port. It answers
GET /_matrix/provision/v3/wizard/original the way the bridge does: '$big' streams a 180 MB video (paced, like a
download from Telegram), '$gone' is M_NOT_FOUND (Telegram no longer has it). Every bridge call goes to bridge.json.
"""
import hashlib, json, os, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR') or tempfile.mkdtemp(); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
from web import ViewServer
from unified import UnifiedInbox

SIZE = int(os.environ.get('ORIGINAL_BYTES') or 180 * 1000 * 1000)
BLOCK = b'\x00\x00\x00\x20ftypisom\x00\x00\x02\x00isomiso2avc1mp41' + bytes(range(256)) * 255
calls = []


def chunks():
    sent, n = 0, 0
    while sent < SIZE:
        piece = (BLOCK + n.to_bytes(8, 'big'))[:SIZE - sent]
        yield piece
        sent += len(piece); n += 1


digest = hashlib.sha256()
for piece in chunks():
    digest.update(piece)


class Bridge(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        url = urlsplit(self.path)
        q = parse_qs(url.query)
        calls.append({'path': url.path, 'query': q, 'auth': self.headers.get('Authorization')})
        event = (q.get('event_id') or [''])[0]
        if url.path != '/_matrix/provision/v3/wizard/original' or event != '$big':
            body = json.dumps({'errcode': 'M_NOT_FOUND', 'error': 'Telegram no longer has this file'}).encode()
            self.send_response(404); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(body)))
            self.end_headers(); self.wfile.write(body); return
        self.send_response(200)
        self.send_header('Content-Type', 'video/mp4')
        self.send_header('Content-Length', str(SIZE))
        self.end_headers()
        started = time.time()
        try:
            for i, piece in enumerate(chunks()):
                self.wfile.write(piece)
                if i % 64 == 0:
                    time.sleep(max(0, i * len(BLOCK) / 60e6 - (time.time() - started)))  # about 60 MB/s
        except OSError:
            pass


bridge = ThreadingHTTPServer(('127.0.0.1', 0), Bridge)
threading.Thread(target=bridge.serve_forever, daemon=True).start()

tmp = tempfile.mkdtemp(dir=OUT)
engine = fx.FakeEngine(); engine.ready = True; engine.data = tmp
engine.dms = lambda: {'dms': []}
engine.invites = lambda: {'invites': []}
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18525
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
inbox.mx = Mock(return_value={'event_id': '$x'})
inbox.bridge = 'http://127.0.0.1:%d' % bridge.server_port
inbox.telegram_configured = lambda: True
with open(os.path.join(inbox.root, 'secrets.json'), 'w') as f:
    json.dump({'provisioning': 'stage-provisioning-token'}, f)

now = int(time.time() * 1000)
alice = inbox.store.identity('telegram', '!alice:messenger.internal', 'Alice Example')
inbox.store.add_message('$a1', alice, '@telegram_1:messenger.internal', False, 'Here is the long cut', now - 600000)
inbox.store.add_message('$big', alice, '@telegram_1:messenger.internal', False,
                        'Too large file Bitcoin Bold Case — X long cut (noir gold).mp4 (%.2f MiB)' % (SIZE / 1048576), now - 500000)
inbox.store.add_message('$gone', alice, '@telegram_1:messenger.internal', False, 'Too large file old-trip.zip (64.20 MiB)', now - 400000)
inbox.store.add_message('$a4', alice, '@telegram_1:messenger.internal', False, 'Did it come through?', now - 300000)
# A box that had the old switch off keeps that value in switches.json: it must change nothing (switch-default).
with open(os.path.join(tmp, 'switches.json'), 'w') as f:
    json.dump({'switches': {'telegram-originals': False}}, f)
inbox.switches = type(inbox.switches)(Path(tmp) / 'switches.json')
token, session = server.auth.create()
state = {'port': port, 'origin': origin, 'cookie': token, 'alice': alice['person_id'], 'data': tmp,
         'size': SIZE, 'sha256': digest.hexdigest()}
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps(state))


def dump():
    while True:
        time.sleep(0.3)
        open(os.path.join(OUT, 'bridge.json'), 'w').write(json.dumps(calls))


threading.Thread(target=dump, daemon=True).start()
print('ready', port, flush=True)
server.serve_forever()
