"""Issue 884: GET/POST /api/view/relays, the box side of Settings › Wizard chats › Relays.
Owner browser sessions only; every answer carries a live reachable/unreachable per relay."""
from unittest.mock import patch
import relays
from test_box_key import BoxKeyHTTP, TAILNET, TOKEN

EU, SECOND = relays.DEFAULT_RELAYS


class RelaysView(BoxKeyHTTP):
    def setUp(self):
        super().setUp()
        self.changes = []
        data = self.data
        self.engine.relay_settings = lambda: {'relays': relays.load(data), 'max': relays.MAX_RELAYS, 'customized': relays.customized(data)}
        def change(action, url=None):
            self.changes.append((action, url)); relays.change(data, action, url); return self.engine.relay_settings()
        self.engine.change_relays = change
        probe = patch.object(relays, 'probe_all', side_effect=lambda rs: [{'url': r, 'reachable': r != 'wss://down.example'} for r in rs])
        probe.start(); self.addCleanup(probe.stop)

    def owner(self):
        cookie = self.first_setup()
        s, d, _ = self.request('GET', '/api/view/session', cookie=cookie, headers=TAILNET)
        self.assertEqual(s, 200, d)
        return cookie, d['result']['csrf_token']

    def test_owner_lists_and_changes_the_relays(self):
        cookie, csrf = self.owner()
        s, d, _ = self.request('GET', '/api/view/relays', cookie=cookie)
        self.assertEqual(s, 200, d)
        self.assertEqual(d['result']['relays'], [EU, SECOND])
        self.assertEqual([r['reachable'] for r in d['result']['status']], [True, True])
        s, d, _ = self.request('POST', '/api/view/relays', {'action': 'add', 'url': 'wss://down.example'}, cookie=cookie, csrf=csrf)
        self.assertEqual(s, 200, d)
        self.assertEqual(d['result']['status'][-1], {'url': 'wss://down.example', 'reachable': False})
        self.assertEqual(self.changes, [('add', 'wss://down.example')])

    def test_a_change_needs_the_owner_session_and_csrf(self):
        cookie, _ = self.owner()
        s, d, _ = self.request('POST', '/api/view/relays', {'action': 'reset'}, cookie=cookie)
        self.assertNotEqual(s, 200, d)
        s, d, _ = self.request('GET', '/api/view/relays', headers={'Authorization': 'Bearer ' + TOKEN})
        self.assertEqual(s, 403, d)  # a bearer (agent or machine key) never reaches the relays
        self.assertEqual(self.changes, [])


if __name__ == '__main__':
    import unittest
    unittest.main()
