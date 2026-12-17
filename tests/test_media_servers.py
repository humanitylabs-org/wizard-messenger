"""Issue 886: Wizard-chat media goes to the AI Wizards media server (or the owner's own Blossom server).

Covers the server list (default, env, owner's choice), the BIP-340 signature of the Blossom auth events, the
server Test against a local fake Blossom server, the engine (uploads name the server, new chats name it, an
expired blob says so) and the owner-only view route."""
import base64
import hashlib
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import media_servers
from engine import EXPIRED_MEDIA, EngineError, MarmotEngine
from test_box_key import BoxKeyHTTP, TAILNET, TOKEN

GROUP = 'ab' * 16


class FakeBlossom(BaseHTTPRequestHandler):
    """BUD-01 GET/HEAD by hash, BUD-02 PUT /upload (auth event checked for kind, verb and hash) and DELETE."""
    blobs, refuse = {}, None

    def log_message(self, *a): pass

    def _auth(self, verb, digest):
        event = json.loads(base64.b64decode(self.headers.get('Authorization', '')[6:]))
        tags = {t[0]: t[1] for t in event['tags']}
        return event['kind'] == 24242 and tags.get('t') == verb and tags.get('x') == digest and len(event['sig']) == 128

    def do_HEAD(self):
        self.send_response(200 if self.path[1:] in self.blobs else 404); self.end_headers()

    def do_GET(self):
        blob = self.blobs.get(self.path[1:])
        self.send_response(200 if blob is not None else 404); self.end_headers()
        if blob is not None: self.wfile.write(blob)

    def do_PUT(self):
        body = self.rfile.read(int(self.headers['Content-Length']))
        digest = hashlib.sha256(body).hexdigest()
        if self.refuse:
            self.send_response(415); self.end_headers(); self.wfile.write(json.dumps({'error': self.refuse}).encode()); return
        if not self._auth('upload', digest) or self.headers.get('X-SHA-256') != digest:
            self.send_response(401); self.end_headers(); return
        self.blobs[digest] = body
        self.send_response(201); self.end_headers(); self.wfile.write(json.dumps({'sha256': digest}).encode())

    def do_DELETE(self):
        digest = self.path[1:]
        ok = self._auth('delete', digest) and self.blobs.pop(digest, None) is not None
        self.send_response(200 if ok else 404); self.end_headers()


class Signing(unittest.TestCase):
    def test_bip340_vector_0(self):
        key = bytes.fromhex('00' * 31 + '03')
        self.assertEqual(media_servers.public_key(key).hex().upper(), 'F9308A019258C31049344F85F89D5229B531C845836F99B08601F113BCE036F9')
        self.assertEqual(media_servers.sign(key, bytes(32), aux=bytes(32)).hex().upper(),
                         'E907831F80848D1069A5371B402410364BDF1C5F8307B0084C55F1CE2DCA821525F66A4A85EA8B71E482A74F382D2CE5EBEEE8FDB2172F477DF4900D310536C0')


class ServerList(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        env = patch.dict('os.environ', {'MESSENGER_MEDIA_SERVERS': ''}); env.start(); self.addCleanup(env.stop)

    def test_default_is_ai_wizards_never_the_public_defaults(self):
        self.assertEqual(media_servers.load(self.tmp.name), ['https://blossom.aiwizards.com'])
        self.assertFalse(media_servers.customized(self.tmp.name))

    def test_env_overrides_and_owner_choice_wins_until_reset(self):
        with patch.dict('os.environ', {'MESSENGER_MEDIA_SERVERS': 'media.test.example/, https://b.example'}):
            self.assertEqual(media_servers.defaults(), ['https://media.test.example', 'https://b.example'])
        media_servers.save(self.tmp.name, 'HTTPS://Mine.Example/')
        self.assertEqual(media_servers.load(self.tmp.name), ['https://mine.example'])
        self.assertEqual(oct((Path(self.tmp.name) / media_servers.FILE).stat().st_mode & 0o777), '0o600')
        self.assertEqual(media_servers.reset(self.tmp.name), ['https://blossom.aiwizards.com'])

    def test_only_https(self):
        for bad in ['http://x.example', 'ftp://x', 'https://u:p@x.example', 'https://x.example/?a=1', '']:
            with self.assertRaises(media_servers.MediaServerError): media_servers.normalize(bad)


class ServerCheck(unittest.TestCase):
    def setUp(self):
        FakeBlossom.blobs, FakeBlossom.refuse = {}, None
        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), FakeBlossom)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close); self.addCleanup(self.httpd.shutdown)
        self.url = 'http://127.0.0.1:%d' % self.httpd.server_address[1]
        env = patch.dict('os.environ', {'WN_ALLOW_LOOPBACK_RELAYS': '1'}); env.start(); self.addCleanup(env.stop)

    def test_a_blossom_server_passes_and_the_test_blob_is_deleted(self):
        self.assertEqual(media_servers.check(self.url), {'server': self.url, 'ok': True, 'error': ''})
        self.assertEqual(FakeBlossom.blobs, {})

    def test_a_server_that_refuses_encrypted_blobs_fails_with_its_reason(self):
        FakeBlossom.refuse = 'media type not allowed'
        out = media_servers.check(self.url)
        self.assertFalse(out['ok']); self.assertEqual(out['error'], 'Upload refused (415: media type not allowed)')

    def test_private_addresses_are_never_checked_on_a_box(self):
        with patch.dict('os.environ', {'WN_ALLOW_LOOPBACK_RELAYS': ''}):
            self.assertEqual(media_servers.check('https://127.0.0.1:1')['error'], 'Server not found')


class EngineSide(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        env = patch.dict('os.environ', {'MESSENGER_MEDIA_SERVERS': '', 'XDG_RUNTIME_DIR': self.tmp.name + '/run'}); env.start(); self.addCleanup(env.stop)
        self.engine = MarmotEngine(self.tmp.name)
        self.engine._require_ready = lambda: None
        self.calls = []

    def test_a_new_chat_names_the_media_server(self):
        self.engine._groups = lambda c: {'group_id': GROUP}
        self.engine._dm_members = lambda g: []
        self.engine.relay_gap.invite_sent = lambda g: None
        self.engine._execute = lambda command, **kw: self.calls.append(command) or {}
        media_servers.save(self.tmp.name, 'https://mine.example')
        self.engine._invite('b' * 64, 'Direct message')
        self.assertEqual(self.calls, [{'Media': {'command': {'SetEndpoints': {'group': GROUP, 'urls': ['https://mine.example'], 'locator_kind': 'blossom-v1'}}}}])

    def test_a_deleted_blob_says_no_longer_available(self):
        self.engine._dm_members = lambda g: []
        def gone(command, failure=None, **kw):
            failure('command_failed', 'blob store request failed: download returned HTTP 404')
        self.engine._execute = gone
        with self.assertRaises(EngineError) as raised:
            self.engine.media_download(GROUP, 'a' * 64, self.tmp.name + '/out')
        self.assertEqual((raised.exception.code, raised.exception.status, str(raised.exception)), ('media_expired', 410, EXPIRED_MEDIA))

    def test_existing_chats_move_where_this_account_may_change_them(self):
        on_it = '12' * 16  # its record already names the server: counted, no second commit
        self.engine.dms = lambda: {'dms': [{'group_id': GROUP}, {'group_id': 'cd' * 16}, {'group_id': 'ef' * 16, 'pending_confirmation': True}, {'group_id': on_it}]}
        def run(command, **kw):
            if 'Groups' in command:
                return {'groups': [{'group_id': GROUP, 'encrypted_media': {'default_blob_endpoints': [{'base_url': 'https://blossom.divine.video/'}]}},
                                   {'group_id': on_it, 'encrypted_media': {'default_blob_endpoints': [{'base_url': 'https://blossom.aiwizards.com/'}]}}]}
            group = command['Media']['command']['SetEndpoints']['group']
            if group == 'cd' * 16: raise EngineError('marmot_operation_failed', 'not admin', 502)
            self.calls.append(group); return {}
        self.engine._execute = run
        out = self.engine.media_server_for_existing()
        self.assertEqual((out['moved'], out['kept'], self.calls), (2, 1, [GROUP]))

    def test_set_refuses_a_server_that_fails_the_test(self):
        with patch.object(media_servers, 'check', return_value={'ok': False, 'error': 'Upload refused (415)'}):
            with self.assertRaises(EngineError) as raised: self.engine.change_media_server('set', 'https://bad.example')
        self.assertIn('Upload refused (415)', str(raised.exception))
        self.assertFalse(media_servers.customized(self.tmp.name))
        with patch.object(media_servers, 'check', return_value={'ok': True, 'error': ''}):
            self.assertEqual(self.engine.change_media_server('set', 'https://good.example')['server'], 'https://good.example')
        self.assertEqual(self.engine.change_media_server('reset')['server'], 'https://blossom.aiwizards.com')


class View(BoxKeyHTTP):
    def setUp(self):
        super().setUp()
        data, self.asked = self.data, []
        self.engine.media_settings = lambda: {'server': media_servers.load(data)[0], 'customized': media_servers.customized(data)}
        self.engine.change_media_server = lambda a, u=None: self.asked.append((a, u)) or self.engine.media_settings()
        self.engine.media_server_for_existing = lambda: {**self.engine.media_settings(), 'moved': 2, 'kept': 0}

    def owner(self):
        cookie = self.first_setup()
        s, d, _ = self.request('GET', '/api/view/session', cookie=cookie, headers=TAILNET)
        return cookie, d['result']['csrf_token']

    def test_owner_sees_tests_and_changes_the_server(self):
        cookie, csrf = self.owner()
        s, d, _ = self.request('GET', '/api/view/media-server', cookie=cookie)
        self.assertEqual((s, d['result']['server']), (200, 'https://blossom.aiwizards.com'))
        with patch.object(media_servers, 'check', return_value={'server': 'https://x.example', 'ok': True, 'error': ''}):
            s, d, _ = self.request('POST', '/api/view/media-server', {'action': 'test', 'url': 'https://x.example'}, cookie=cookie, csrf=csrf)
        self.assertEqual((s, d['result']['test']['ok']), (200, True))
        s, d, _ = self.request('POST', '/api/view/media-server', {'action': 'set', 'url': 'https://x.example'}, cookie=cookie, csrf=csrf)
        self.assertEqual((s, self.asked), (200, [('set', 'https://x.example')]))
        s, d, _ = self.request('POST', '/api/view/media-server', {'action': 'existing'}, cookie=cookie, csrf=csrf)
        self.assertEqual(d['result']['moved'], 2)

    def test_agents_never_reach_it(self):
        s, d, _ = self.request('GET', '/api/view/media-server', headers={'Authorization': 'Bearer ' + TOKEN})
        self.assertEqual(s, 403, d)


if __name__ == '__main__':
    unittest.main()
