"""Issue 884/885/886 canaries: runs inside a Messenger container in place of web.py and drives MarmotEngine directly.
POST / {"method": "...", "args": [...]} -> {"ok", "result"|"error"}. Test rigs only (no auth): never on a box."""
import json, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, '/app')
from engine import EngineError, MarmotEngine

class Logged(MarmotEngine):
    def _rpc(self, request, timeout=90):
        try:
            out = super()._rpc(request, timeout)
        except EngineError as error:
            if error.code == 'marmot_operation_failed':
                # wnd exited non-zero: ask once more only for read-only commands, to log what it said.
                command = json.dumps(request.get('Execute', {}).get('cli', {}).get('command'))
                if '"Download"' in command or '"List"' in command:
                    import socket
                    with socket.socket(socket.AF_UNIX) as stream:
                        stream.settimeout(timeout); stream.connect(str(self.socket))
                        stream.sendall(json.dumps(request).encode() + b'\n')
                        with stream.makefile('rb') as reader: frame = reader.readline(1 << 20)
                    print('wnd exit:', command[:200], frame[:800].decode('utf-8', 'replace'), file=sys.stderr, flush=True)
            raise
        if isinstance(request, dict) and '"ok":false' in out.replace(' ', ''):
            print('wnd:', json.dumps(request.get('Execute', {}).get('cli', {}).get('command'))[:200], out[:400], file=sys.stderr, flush=True)
        return out

    # Issue 886 media canary: a file to send, and wnd's own view of a chat's media record and locators.
    def put_file(self, name, b64):
        import base64, os
        path = '/tmp/' + os.path.basename(name)
        with open(path, 'wb') as f: f.write(base64.b64decode(b64))
        return path

    def raw_group(self, group):
        return next((g for g in self._groups('List')['groups'] if g['group_id'] == group), None)

    def raw_media(self, group):
        return self._execute({'Media': {'command': {'List': {'group': group}}}})


engine = Logged('/data')
ALLOWED = {'setup', 'identity', 'create_dm', 'invites', 'invite_action', 'send', 'messages', 'dms', 'status',
           'relay_settings', 'change_relays', 'daemon_args', 'sync_account_relays', 'sync_private_profiles', 'switch', 'group_roster',
           'send_media', 'media_download', 'media_settings', 'change_media_server', 'media_server_for_existing',
           'put_file', 'raw_group', 'raw_media'}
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
