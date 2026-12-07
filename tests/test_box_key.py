"""Issue 667: a Wizard without the platform owner proof never asks the owner for a passphrase. The box keeps
Messenger's random vault key (trusted_owner.BoxKey) and opens the vault from it after a restart. The owner is whoever
comes in through Wizard's front door (front_door.py): the tailnet (Serve's identity header on the host side) or the
Wizard window on the box (the Agent Service's local app route on the gateway network)."""
import http.client
import json
import os
from pathlib import Path
import stat
import tempfile
import threading
import unittest
from unittest.mock import patch
from engine import EngineError
from web import ViewServer

TOKEN = 'a' * 48
ORIGIN = 'https://wizard.example.com'
KEY = 'k' * 43
TAILNET = {'Tailscale-User-Login': 'owner@example.com'}   # what Tailscale Serve adds for the owner's phone
AGENT_SERVICE = 'wizard-agent-service_wizardapps-wizard-agent-service-1.wizard-gw-messenger'


class VaultEngine:
    """A vault that is locked after every restart and opens only with the key it was created with."""
    relays = []
    def __init__(self, data): self.data = Path(data); self.open = False; self.unlocks = 0
    # The vault's key lives for the test process (outlives a server restart), never on disk.
    VAULTS = {}
    def _vault(self): return self.VAULTS.get(str(self.data))
    def status(self):
        if self._vault() is None: return {'state': 'setup_required', 'account_configured': False}
        return {'state': 'ready' if self.open else 'locked', 'account_configured': True}
    def setup_with_proof(self, body):
        if body['action'] == 'create' and self._vault() is None:
            self.VAULTS[str(self.data)] = body['vault_password']; self.open = True
            return self.status(), True
        return self.setup(body), False
    def setup(self, body):
        if body['action'] == 'lock': self.open = False
        elif body['action'] == 'unlock' and self._vault() and body.get('vault_password') == self._vault():
            self.open = True; self.unlocks += 1
        else: raise EngineError('vault_unlock_failed', 'Invalid passphrase', 401)
        return self.status()
    def identity(self): return {'identity': None}
    def contacts(self): return {'contacts': []}
    def lock(self): pass


class BoxKeyHTTP(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.data = Path(self.temp.name)
        self.env = patch.dict(os.environ, {'MESSENGER_COOKIE_SECURE': '0'}); self.env.start()
        for name in ('MESSENGER_PROVISION_OWNER_ENROLLMENT', 'MESSENGER_TRUST_WIZARD_OWNER', 'WIZARD_OWNER_PROOF_KEY_FILE', 'WIZARD_OWNER_WRAP_KEY_FILE'):
            os.environ.pop(name, None)
        self.server = None; self.start()

    def start(self):
        if self.server: self.stop()
        self.engine = VaultEngine(self.data)
        self.server = ViewServer(('127.0.0.1', 0), self.engine, TOKEN, [ORIGIN])
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True); self.thread.start()

    def stop(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()

    def tearDown(self):
        self.stop(); self.env.stop(); self.temp.cleanup()

    def request(self, method, path, body=None, cookie=None, csrf=None, headers=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        h = {'Connection': 'close', 'Origin': ORIGIN, **(headers or {})}
        h = {k: v for k, v in h.items() if v is not None}  # None: send no such header (a plain curl/wget)
        if cookie: h['Cookie'] = cookie
        if csrf: h['X-Messenger-CSRF'] = csrf
        if body is not None: h['Content-Type'] = 'application/json'; body = json.dumps(body)
        conn.request(method, path, body, headers=h); response = conn.getresponse()
        raw = response.read(); status = response.status; set_cookie = response.getheader('Set-Cookie'); conn.close()
        data = json.loads(raw) if raw else {}
        if set_cookie: cookie = set_cookie.split(';', 1)[0]
        return status, data, cookie

    def first_setup(self):
        """What the view does on a fresh Wizard: keyless create with a random key, then unlock asking to remember."""
        s, d, _ = self.request('GET', '/api/view/trusted-owner', headers=TAILNET)
        self.assertEqual((s, d['result']), (200, {'enabled': True, 'remembered': True, 'box': True}))
        s, d, cookie = self.request('GET', '/api/view/session', headers=TAILNET)
        self.assertEqual(s, 200, d); csrf = d['result']['csrf_token']
        s, d, _ = self.request('POST', '/api/setup', {'action': 'create', 'vault_password': KEY}, cookie, csrf, headers=TAILNET)
        self.assertEqual(s, 200, d)
        s, d, cookie = self.request('POST', '/api/view/unlock', {'vault_password': KEY, 'remember_wizard': True}, cookie, headers=TAILNET)
        self.assertEqual(s, 200, d)
        return cookie

    def test_fresh_wizard_keeps_the_key_and_opens_after_restart_with_no_passphrase(self):
        cookie = self.first_setup()
        kept = self.data / 'box-unlock.json'
        self.assertTrue(kept.exists())
        self.assertEqual(stat.S_IMODE(kept.stat().st_mode), 0o600)
        self.start()  # restart: vault locked, same data
        self.assertEqual(self.engine.status()['state'], 'locked')
        s, d, _ = self.request('GET', '/api/view/session', cookie=cookie)
        self.assertEqual(s, 200, d)
        self.assertEqual(self.engine.status()['state'], 'ready')
        s, d, _ = self.request('GET', '/api/status', cookie=cookie)
        self.assertEqual((s, d['result']['state']), (200, 'ready'))
        # Another restart: the same browser opens again, its session renewed, still no passphrase.
        self.start()
        s, d, _ = self.request('GET', '/api/view/session', cookie=cookie)
        self.assertEqual(s, 200, d)
        s, d, _ = self.request('GET', '/api/identity', cookie=cookie)
        self.assertEqual(s, 200, d)
        s, d, _ = self.request('GET', '/api/view/trusted-owner')
        self.assertEqual(d['result']['box'], True)   # kept key: the view never shows a passphrase box

    def test_a_caller_without_the_owners_session_never_gets_in(self):
        """The tester's second fail: one plain GET with no cookie (another app's container, a bridge, a local
        process) got a full owner session from the kept key. Without Wizard's front door it is refused and the vault
        stays shut: a plain call to the port carries no tailnet identity, and two identities are never trusted."""
        self.first_setup(); self.start()
        for headers in ({'Origin': None}, {}, {'Origin': None, 'Sec-Fetch-Site': 'same-origin'}, {'Tailscale-User-Login': ' '}):
            s, d, cookie = self.request('GET', '/api/view/session', headers=headers)
            self.assertEqual((s, d['error']['code']), (401, 'device_not_signed_in'))
            self.assertIsNone(cookie)
            s, d, cookie = self.request('GET', '/api/view/boot', headers=headers)
            self.assertNotIn('csrf_token', json.dumps(d)); self.assertIsNone(cookie)
            s, d, _ = self.request('GET', '/api/identity', headers=headers)
            self.assertEqual(s, 401, d)
        self.assertEqual(self.engine.status()['state'], 'locked')
        self.assertEqual(self.engine.unlocks, 0)

    def test_two_tailnet_identities_are_never_trusted(self):
        self.first_setup(); self.start()
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        conn.putrequest('GET', '/api/view/session'); conn.putheader('Origin', ORIGIN)
        conn.putheader('Tailscale-User-Login', 'owner@example.com'); conn.putheader('Tailscale-User-Login', 'x@example.com')
        conn.endheaders(); response = conn.getresponse(); response.read(); conn.close()
        self.assertEqual(response.status, 401); self.assertIsNone(response.getheader('Set-Cookie'))

    def test_every_tailnet_device_opens_with_no_passphrase_also_after_a_restart(self):
        """Miguel's acceptance: the paired phone (a second device, no Messenger cookie) opens Messenger with no
        passphrase, also after a restart. Tailscale Serve is what vouches for it."""
        self.first_setup(); self.start()
        for _ in range(2):
            s, d, phone = self.request('GET', '/api/view/session', headers=TAILNET)
            self.assertEqual(s, 200, d); self.assertTrue(d['result']['authenticated']); self.assertTrue(phone)
            self.assertEqual(self.engine.status()['state'], 'ready')
            s, d, _ = self.request('GET', '/api/identity', cookie=phone)
            self.assertEqual(s, 200, d)
            self.start()

    def test_the_wizard_window_on_the_box_opens_with_no_passphrase(self):
        """The Mac window (and the shell over ssh) reaches Messenger through the Agent Service's local app route on
        the gateway network: Docker names that caller, and only the Agent Service counts."""
        self.first_setup(); self.start()
        with patch('front_door.host_side', return_value=False), patch('front_door.reverse_name', return_value=AGENT_SERVICE):
            s, d, window = self.request('GET', '/api/view/session')
        self.assertEqual(s, 200, d); self.assertTrue(window)
        self.assertEqual(self.engine.status()['state'], 'ready')

    def test_other_callers_inside_the_box_are_refused(self):
        """Other apps (link networks), Messenger's own bridges and sign-in browser, the agent engine on the gateway
        network, and a container that named itself like the Agent Service but sits on a link network."""
        self.first_setup(); self.start()
        for name in ('hermes-agent_wizardapps-hermes-agent-engine-1.wizard-gw-messenger',
                     'hermes-agent_wizardapps-hermes-agent-1.wizard-gw-messenger',
                     'contacts_wizardapps-contacts-1.wizard-link-contacts--messenger',
                     'wizard-agent-service_x-wizard-agent-service-1.wizard-link-evil--messenger',
                     'messenger_wizardapps-mautrix-whatsapp-1.matrix-lane', 'messenger_wizardapps-signin-browser-1', ''):
            with patch('front_door.host_side', return_value=False), patch('front_door.reverse_name', return_value=name):
                for headers in ({}, TAILNET):
                    s, d, cookie = self.request('GET', '/api/view/session', headers=headers)
                    self.assertEqual((s, d['error']['code']), (401, 'device_not_signed_in'), name)
                    self.assertIsNone(cookie)
        self.assertEqual(self.engine.status()['state'], 'locked')

    def test_a_fresh_install_keeps_no_key_for_a_caller_outside_the_front_door(self):
        """Only the box's own side may hand the box a new Messenger's key; a container on Messenger's networks (another
        app, a bridge) sees the old passphrase setup (never an address made with a key nobody holds)."""
        with patch('front_door.host_side', return_value=False), \
                patch('front_door.reverse_name', return_value='contacts_wizardapps-contacts-1.wizard-link-contacts--messenger'):
            s, d, _ = self.request('GET', '/api/view/trusted-owner')
            self.assertEqual(s, 403)
            s, d, cookie = self.request('GET', '/api/view/session'); csrf = d['result']['csrf_token']
            self.request('POST', '/api/setup', {'action': 'create', 'vault_password': KEY}, cookie, csrf)
            s, d, _ = self.request('POST', '/api/view/unlock', {'vault_password': KEY, 'remember_wizard': True}, cookie)
        self.assertEqual((s, d['error']['code']), (403, 'owner_only'))
        self.assertFalse((self.data / 'box-unlock.json').exists())

    def test_the_mac_window_before_its_tailscale_sign_in_sets_up_with_no_passphrase(self):
        """A new Mac installs Messenger at first launch, before any Tailscale sign-in. Its window then reaches the
        app's loopback port with no identity header (try-wizard wizard-local-routes app_location). The first open
        makes the address with a box-kept key, and that window keeps opening after restarts with its own session.
        A cookieless plain call to the port is still refused afterwards, while a tailnet device gets in."""
        s, d, _ = self.request('GET', '/api/view/trusted-owner')
        self.assertEqual((s, d['result']), (200, {'enabled': True, 'remembered': True, 'box': True}))
        s, d, cookie = self.request('GET', '/api/view/session'); csrf = d['result']['csrf_token']
        s, d, _ = self.request('POST', '/api/setup', {'action': 'create', 'vault_password': KEY}, cookie, csrf)
        self.assertEqual(s, 200, d)
        s, d, window = self.request('POST', '/api/view/unlock', {'vault_password': KEY, 'remember_wizard': True}, cookie)
        self.assertEqual(s, 200, d)
        self.assertTrue((self.data / 'box-unlock.json').exists())
        for _ in range(2):
            self.start()
            s, d, _ = self.request('GET', '/api/view/session', cookie=window)
            self.assertEqual(s, 200, d)
            s, d, _ = self.request('GET', '/api/identity', cookie=window)
            self.assertEqual(s, 200, d)
        self.start()
        s, d, cookie = self.request('GET', '/api/view/session', headers={'Origin': None})
        self.assertEqual((s, d['error']['code']), (401, 'device_not_signed_in')); self.assertIsNone(cookie)
        s, d, phone = self.request('GET', '/api/view/session', headers=TAILNET)
        self.assertEqual(s, 200, d); self.assertTrue(phone)

    def test_a_setup_only_session_is_never_raised_to_the_owners(self):
        """A setup-only session handed out before the address existed (another tab, another caller) stays setup-only."""
        s, d, early = self.request('GET', '/api/view/session')
        self.assertEqual(s, 200, d)
        self.first_setup(); self.start()
        s, d, cookie = self.request('GET', '/api/view/session', cookie=early)
        self.assertEqual((s, d['error']['code']), (401, 'device_not_signed_in'))
        self.assertEqual(self.engine.status()['state'], 'locked')


    def test_the_box_opens_the_vault_by_itself_after_a_restart(self):
        """Chats keep arriving after a restart before the owner's browser is back: keep_unlocked opens the vault
        from the kept key without making any session."""
        from web import keep_unlocked
        self.first_setup(); self.start()
        sessions = len(self.server.auth.sessions)
        with patch('web.time.sleep', side_effect=StopIteration):
            with self.assertRaises(StopIteration): keep_unlocked(self.server)
        self.assertEqual(self.engine.status()['state'], 'ready')
        self.assertEqual(len(self.server.auth.sessions), sessions)

    def test_an_owners_own_passphrase_is_never_stored_and_still_asked(self):
        s, d, cookie = self.request('GET', '/api/view/session'); csrf = d['result']['csrf_token']
        password = 'my own sixteen chars'
        self.request('POST', '/api/setup', {'action': 'create', 'vault_password': password}, cookie, csrf)
        s, d, cookie = self.request('POST', '/api/view/unlock', {'vault_password': password}, cookie)
        self.assertEqual(s, 200, d)
        self.assertFalse((self.data / 'box-unlock.json').exists())
        # Later asking the box to keep it (full session, not the first setup) is refused.
        s, d, _ = self.request('POST', '/api/view/unlock', {'vault_password': password, 'remember_wizard': True}, cookie)
        self.assertEqual((s, d['error']['code']), (403, 'owner_only'))
        self.assertFalse((self.data / 'box-unlock.json').exists())
        self.start()
        s, d, _ = self.request('GET', '/api/view/trusted-owner')
        self.assertEqual(s, 403)
        s, d, _ = self.request('GET', '/api/view/session')
        self.assertEqual((s, d['error']['code']), (401, 'session_unlock_required'))

    def test_a_bearer_never_gets_a_box_session(self):
        self.first_setup(); self.start()
        s, d, cookie = self.request('GET', '/api/view/session', headers={'Authorization': 'Bearer ' + TOKEN})
        self.assertNotEqual(s, 200)
        self.assertIsNone(cookie)
        self.assertEqual(self.engine.status()['state'], 'locked')

    def test_a_setup_link_box_keeps_its_link_flow(self):
        with patch.dict(os.environ, {'MESSENGER_PROVISION_OWNER_ENROLLMENT': '1'}):
            s, d, _ = self.request('GET', '/api/view/trusted-owner')
            self.assertEqual(s, 403)
            s, d, _ = self.request('GET', '/api/view/session')
            self.assertEqual((s, d['error']['code']), (401, 'setup_link_required'))

    def test_another_site_gets_no_box_session(self):
        self.first_setup(); self.start()
        s, d, cookie = self.request('GET', '/api/view/session', headers={'Origin': 'https://evil.example'})
        self.assertNotEqual(s, 200); self.assertIsNone(cookie)
        self.assertEqual(self.engine.status()['state'], 'locked')


class FrontDoor(unittest.TestCase):
    def test_bridge_gateways_are_the_first_address_of_each_network(self):
        import front_door
        with tempfile.NamedTemporaryFile('w', suffix='route') as f:
            # /proc/net/route of a container on 10.255.1.160/27 (default via .161) and 10.255.2.32/27.
            f.write('Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n'
                    'eth0\t00000000\tA101FF0A\t0003\t0\t0\t0\t00000000\t0\t0\t0\n'
                    'eth0\tA001FF0A\t00000000\t0001\t0\t0\t0\tE0FFFFFF\t0\t0\t0\n'
                    'eth1\t2002FF0A\t00000000\t0001\t0\t0\t0\tE0FFFFFF\t0\t0\t0\n')
            f.flush()
            gw = front_door.bridge_gateways(f.name)
        self.assertEqual(gw, {'10.255.1.161', '10.255.2.33'})
        self.assertTrue(front_door.host_side('10.255.2.33', gw)); self.assertTrue(front_door.host_side('127.0.0.1', gw))
        self.assertFalse(front_door.host_side('10.255.2.34', gw)); self.assertFalse(front_door.host_side('nope', gw))

    def test_only_the_agent_service_on_a_gateway_network_is_the_wizard_window(self):
        import front_door
        self.assertTrue(front_door.AGENT_SERVICE.fullmatch(AGENT_SERVICE))
        for name in ('hermes-agent_wizardapps-hermes-agent-engine-1.wizard-gw-messenger',
                     'wizard-agent-service_x-wizard-agent-service-1.wizard-link-a--messenger',
                     'wizard-agent-service_x-wizard-agent-service-1', 'evil-wizard-agent-service-1.wizard-gw-x.evil'):
            self.assertIsNone(front_door.AGENT_SERVICE.fullmatch(name), name)


if __name__ == '__main__':
    unittest.main()
