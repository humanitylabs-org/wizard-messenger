"""Issue 251: Catch me up (and the other Tinfoil fallbacks) use the connected Wizard Tinfoil app. Translation runs on
the box itself since issue 209.

Before the fix, the translation worker only knew an install-form TINFOIL_API_KEY, so a box whose Tinfoil app was
connected still answered "Tinfoil not configured". These tests run the real worker function (no key) and a fake
Tinfoil app gateway that checks the bearer the way wizard-tinfoil does.
"""
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

import tinfoil_link
from unified import UnifiedInbox

TOKEN = 'messenger-box-token-' + 'x' * 40


class FakeTinfoil:
    """The wizard-tinfoil box gateway: /v1/models and /v1/chat/completions behind a per-app bearer."""

    def __init__(self):
        self.tokens = {TOKEN}
        self.models = ['gemma4-31b', 'glm-5-3']
        self.calls = []
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def reply(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def authed(self):
                auth = self.headers.get('Authorization', '')
                if not any(auth == 'Bearer ' + t for t in fake.tokens) or self.headers.get('Origin'):
                    self.reply(401, {'error': 'Local gateway credential required.'})
                    return False
                return True

            def do_GET(self):
                if self.path == '/v1/models' and self.authed():
                    self.reply(200, {'object': 'list', 'data': [{'id': m} for m in fake.models]})

            def do_POST(self):
                if self.path != '/v1/chat/completions' or not self.authed():
                    return
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                fake.calls.append(body)
                if body.get('model') not in fake.models:
                    return self.reply(400, {'error': 'Choose a connected Tinfoil model and supply messages.'})
                self.reply(200, {'choices': [{'message': {'content': 'Hello (via Tinfoil app)'}}]})

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.url = 'http://127.0.0.1:%d' % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class TinfoilAppLinkTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = FakeTinfoil()
        self.addCleanup(self.app.close)
        engine = Mock()
        engine.status.return_value = {'state': 'locked'}
        self.inbox = UnifiedInbox(self.tmp.name, engine)
        self.inbox.tinfoil = tinfoil_link.TinfoilLink(self.inbox.root, app=self.app.url)
        (self.inbox.root / 'secrets.json').write_text(json.dumps({'translation_token': 'test'}))
        a = self.inbox.store.identity('line', '!a', 'Somchai')
        self.person = a['person_id']
        self.inbox.store.add_message('$th', a, 'somchai', False, 'สวัสดีครับ', 11)
        # wizard-os issue 1623: the link is the only route; the translation worker is never asked for a completion.
        patcher = patch('unified.http', side_effect=AssertionError('no worker call'))
        self.http = patcher.start()
        self.addCleanup(patcher.stop)

    def link(self, models=('gemma4-31b', 'nope')):
        return self.inbox.dispatch('POST', '/api/unified/tinfoil', {'token': TOKEN, 'models': list(models), 'recommended': ['glm-5-3']})

    def test_catch_me_up_completion_falls_back_to_the_tinfoil_app(self):
        with self.assertRaises(ValueError):
            self.inbox.catchup_complete('glm-5-3', 'sys', 'user')
        self.link(models=())  # no list from the page: every model the token can list
        self.assertEqual(self.inbox.catchup_complete('glm-5-3', 'sys', 'user'), 'Hello (via Tinfoil app)')
        self.assertEqual(self.app.calls[-1]['model'], 'glm-5-3')

    def test_removed_on_the_tinfoil_page_drops_the_link_and_says_so(self):
        self.link()
        self.app.tokens.clear()
        with self.assertRaises(ValueError):
            self.inbox.catchup_complete('glm-5-3', 'sys', 'user')
        self.assertEqual(self.inbox.dispatch('GET', '/api/unified/tinfoil', {}), {'linked': False, 'removed': True})
        self.assertNotIn(TOKEN, (self.inbox.root / tinfoil_link.LINK_FILE).read_text())

    def test_unlinked_catch_me_up_raises_not_linked_without_a_call(self):
        # Issue 863: no link is its own error (the sheet offers Connect), never "the model did not answer".
        import catchup
        with self.assertRaises(catchup.NotLinked):
            self.inbox.catchup_complete('glm-5-3', 'sys', 'user')
        self.assertEqual(self.app.calls, [])
        self.link()
        self.app.tokens.clear()  # Remove on the Tinfoil page mid-use
        with self.assertRaises(catchup.NotLinked):
            self.inbox.catchup_complete('glm-5-3', 'sys', 'user')

    def test_a_model_tinfoil_renamed_with_a_date_still_resolves(self):
        # Issue 863: Tinfoil offers deepseek-v4-1-flash-1214 now; the saved choice deepseek-v4-1-flash must run on it.
        self.app.models = ['kimi-k3-1-pro', 'glm-5-3', 'deepseek-v4-1-flash-1001', 'deepseek-v4-1-flash-1214']
        self.link(models=())
        self.inbox.catchup_complete('deepseek-v4-1-flash', 'sys', 'user')
        self.assertEqual(self.app.calls[-1]['model'], 'deepseek-v4-1-flash-1214')
        self.assertEqual(tinfoil_link.pick(['glm-5-3', 'deepseek-v4-1-flash-x'], 'deepseek-v4-1-flash'), 'glm-5-3')  # only a dated name matches
        self.assertEqual(tinfoil_link.pick(['glm-5-3', 'deepseek-v4-1-flash'], 'deepseek-v4-1-flash'), 'deepseek-v4-1-flash')

    def test_a_token_tinfoil_does_not_accept_is_never_kept(self):
        with self.assertRaises(Exception):
            self.inbox.dispatch('POST', '/api/unified/tinfoil', {'token': 'w' * 40})
        with self.assertRaises(Exception):
            self.inbox.dispatch('POST', '/api/unified/tinfoil', {'token': 'short'})
        self.assertFalse((self.inbox.root / tinfoil_link.LINK_FILE).exists())


if __name__ == '__main__':
    unittest.main()
