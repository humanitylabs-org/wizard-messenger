"""Issue 884 / 885 canary: runs inside a Messenger container in place of web.py and drives MarmotEngine directly.
POST / {"method": "...", "args": [...]} -> {"ok", "result"|"error"}. Test rigs only (no auth): never on a box."""
import json, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, '/app')
from engine import EngineError, MarmotEngine

class Logged(MarmotEngine):
    def _rpc(self, request, timeout=90):
        out = super()._rpc(request, timeout)
        if isinstance(request, dict) and '"ok":false' in out.replace(' ', ''):
            print('wnd:', json.dumps(request.get('Execute', {}).get('cli', {}).get('command'))[:200], out[:400], file=sys.stderr, flush=True)
        return out


engine = Logged('/data')
ALLOWED = {'setup', 'identity', 'create_dm', 'invites', 'invite_action', 'send', 'messages', 'dms', 'status',
           'relay_settings', 'change_relays', 'daemon_args', 'sync_account_relays', 'sync_private_profiles', 'switch', 'group_roster'}
# Issue 885: flip a Messenger switch as the Tracker's Try it does (switches.json on /data).
engine.switch = lambda switch_id, on: engine.switches.set(switch_id, on)['switches']


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', '0'))))
        try:
            if body['method'] not in ALLOWED: raise EngineError('nope', 'not allowed', 400)
            out = {'ok': True, 'result': getattr(engine, body['method'])(*body.get('args', []))}
        except EngineError as e:
            out = {'ok': False, 'error': {'code': e.code, 'message': e.message}}
        data = json.dumps(out).encode()
        self.send_response(200); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(data))); self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args): pass


ThreadingHTTPServer(('0.0.0.0', 8765), Handler).serve_forever()
