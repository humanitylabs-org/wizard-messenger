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
    def __init__(self, data): self.data = Path(data); self.open = False; self.unlocks = 0; self.creates = 0; self.asides = 0
    # The vault's key lives for the test process (outlives a server restart), never on disk.
    VAULTS = {}
    def _vault(self): return self.VAULTS.get(str(self.data))
    def status(self):
        if self._vault() is None: return {'state': 'setup_required', 'account_configured': False}
        return {'state': 'ready' if self.open else 'locked', 'account_configured': True}
    def setup_with_proof(self, body):
        if body['action'] == 'create' and self._vault() is None:
            self.VAULTS[str(self.data)] = body['vault_password']; self.open = True; self.creates += 1
            return self.status(), True
        if body['action'] == 'create' and not self.open and body.get('vault_password') == self._vault():
            self.open = True; return self.status(), True
        return self.setup(body), False
    def setup(self, body):
        if body['action'] == 'lock': self.open = False
        elif body['action'] == 'unlock' and self._vault() and body.get('vault_password') == self._vault():
            self.open = True; self.unlocks += 1
        else: raise EngineError('vault_unlock_failed', 'Invalid passphrase', 401)
        return self.status()
    def set_aside(self):
        self.VAULTS.pop(str(self.data), None); self.open = False; self.asides += 1
    def stranded_vault(self): return False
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

    def first_setup(self, headers=TAILNET):
        """What the view does on a fresh Wizard now: it asks, and the box has made (or makes) the address itself."""
        s, d, _ = self.request('GET', '/api/view/trusted-owner', headers=headers)
        self.assertEqual((s, d['result']), (200, {'enabled': True, 'remembered': True, 'box': True}))
        s, d, cookie = self.request('GET', '/api/view/session', headers=headers)
        self.assertEqual(s, 200, d); self.assertTrue(cookie)
        return cookie

    def strand(self, lost='the key only a closed view knew'):
        """The fresh-Mac failure as it was left on disk by 0.2.0-unified.16.210/16.211: the view got its setup-only
        session and created the address with its random key, then was cancelled (window hidden, reopened, reloaded)
        before its unlock asked the box to keep that key. Nobody holds the key now."""
        token, _ = self.server.auth.create(owner_setup=True)
        self.engine.VAULTS[str(self.data)] = lost
        self.server.auth.remember_password(lost)
        self.assertFalse((self.data / 'box-unlock.json').exists())
        return 'wizard_messenger_session=' + token

    def assertOwnerHome(self, cookie):
        s, d, _ = self.request('GET', '/api/status', cookie=cookie)
        self.assertEqual((s, d['result']['state']), (200, 'ready'), d)
        s, d, _ = self.request('GET', '/api/contacts', cookie=cookie)   # what a setup-only session never reads
        self.assertEqual(s, 200, d)

    def test_a_box_opened_before_this_release_stays_closed_to_a_plain_call(self):
        """16.210/16.211 boxes have a kept key and owner sessions but no box-claimed marker: still claimed."""
        self.first_setup(); self.server.box_key.forget_claim(); self.start()
        s, d, cookie = self.request('GET', '/api/view/session', headers={'Origin': None})
        self.assertEqual((s, d['error']['code']), (401, 'device_not_signed_in')); self.assertIsNone(cookie)

    def test_a_fresh_box_makes_its_own_address_with_no_browser(self):
        """First launch with nobody at the screen: the box makes the key, keeps it (0600) and makes the address."""
        from web import keep_unlocked
        with patch('web.time.sleep', side_effect=StopIteration):
            with self.assertRaises(StopIteration): keep_unlocked(self.server)
        kept = self.data / 'box-unlock.json'
        self.assertTrue(kept.exists()); self.assertEqual(stat.S_IMODE(kept.stat().st_mode), 0o600)
        self.assertEqual(self.engine.status()['state'], 'ready'); self.assertEqual(self.engine.creates, 1)
        self.assertTrue(self.server.auth.credential); self.assertEqual(self.server.auth.sessions, {})
        self.start()
        with patch('web.time.sleep', side_effect=StopIteration):
            with self.assertRaises(StopIteration): keep_unlocked(self.server)
        self.assertEqual((self.engine.status()['state'], self.engine.creates), ('ready', 0))   # reopened, not remade

    def test_the_fresh_mac_stranded_by_a_cancelled_first_setup_opens_with_no_passphrase(self):
        """Miguel's new Mac (7 Dec, 16.21x): Inbox skeletons and "Finish setup or unlock with your passphrase first".
        After the update and a restart the same window (its setup-only cookie, no tailnet identity yet) opens home."""
        window = self.strand(); self.start()
        s, d, _ = self.request('GET', '/api/view/trusted-owner')
        self.assertEqual((s, d.get('result')), (200, {'enabled': True, 'remembered': True, 'box': True}), d)
        s, d, cookie = self.request('GET', '/api/view/session', cookie=window)
        self.assertEqual(s, 200, d); self.assertTrue(cookie)
        self.assertOwnerHome(cookie)
        self.assertEqual(self.engine.asides, 1)
        self.assertTrue((self.data / 'box-unlock.json').exists())
        for _ in range(2):   # and after every restart, with no passphrase
            self.start()
            s, d, _ = self.request('GET', '/api/view/session', cookie=cookie)
            self.assertEqual(s, 200, d); self.assertOwnerHome(cookie)
        self.assertEqual(self.engine.asides, 0)

    def test_the_fresh_mac_opens_in_any_request_order(self):
        """The boot answer, the session first, or two windows at once: one address, every window home."""
        s, d, cookie = self.request('GET', '/api/view/boot')
        self.assertEqual(s, 200, d)
        answers = d['result']['answers']
        self.assertEqual(answers['api/view/trusted-owner']['status'], 200, answers)
        self.assertEqual(answers['api/view/session']['status'], 200, answers)
        self.assertEqual(answers['api/status']['body']['result']['state'], 'ready')
        self.assertOwnerHome(cookie)
        self.start()
        results = []
        def open_one(): results.append(self.request('GET', '/api/view/session', headers=TAILNET))
        threads = [threading.Thread(target=open_one) for _ in range(4)]
        for t in threads: t.start()
        for t in threads: t.join()
        self.assertEqual([r[0] for r in results], [200] * 4)
        for r in results: self.assertOwnerHome(r[2])

    def test_a_view_can_no_longer_make_the_address_with_its_own_key(self):
        """A setup-only cookie from before the update (or any view) cannot create with a key the box doesn't keep."""
        old = 'wizard_messenger_session=' + self.server.auth.create(owner_setup=True)[0]
        s, d, _ = self.request('POST', '/api/setup', {'action': 'create', 'vault_password': KEY}, old,
                               self.server.auth.lookup(old.split('=', 1)[1])['csrf'])
        self.assertNotEqual(s, 200)
        self.assertTrue((self.data / 'box-unlock.json').exists())
        self.assertNotEqual(self.engine._vault(), KEY)

    def test_fresh_wizard_opens_after_restart_with_no_passphrase(self):
        cookie = self.first_setup()
        self.start()  # restart: vault locked, same data
        self.assertEqual(self.engine.status()['state'], 'locked')
        s, d, _ = self.request('GET', '/api/view/session', cookie=cookie)
        self.assertEqual(s, 200, d)
        self.assertOwnerHome(cookie)
        self.start()
        s, d, _ = self.request('GET', '/api/view/session', cookie=cookie)
        self.assertEqual(s, 200, d)
        s, d, _ = self.request('GET', '/api/view/trusted-owner')
        self.assertEqual(d['result']['box'], True)   # kept key: the view never shows a passphrase box

    def test_a_caller_without_the_owners_session_never_gets_in(self):
        """Once the owner opened it, one plain GET with no cookie (another app, a bridge, a local process) gets no
        session: a plain call to the port carries no tailnet identity, and two identities are never trusted."""
        self.first_setup(); self.start()
        for headers in ({'Origin': None}, {}, {'Origin': None, 'Sec-Fetch-Site': 'same-origin'}, {'Tailscale-User-Login': ' '}):
            s, d, cookie = self.request('GET', '/api/view/session', headers=headers)
            self.assertEqual((s, d['error']['code']), (401, 'device_not_signed_in'))
            self.assertIsNone(cookie)
            s, d, cookie = self.request('GET', '/api/view/boot', headers=headers)
            self.assertNotIn('csrf_token', json.dumps(d)); self.assertIsNone(cookie)
            s, d, _ = self.request('GET', '/api/identity', headers=headers)
            self.assertEqual(s, 401, d)
        self.assertEqual(self.engine.unlocks, 0)

    def test_two_tailnet_identities_are_never_trusted(self):
        self.first_setup(); self.start()
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        conn.putrequest('GET', '/api/view/session'); conn.putheader('Origin', ORIGIN)
        conn.putheader('Tailscale-User-Login', 'owner@example.com'); conn.putheader('Tailscale-User-Login', 'x@example.com')
        conn.endheaders(); response = conn.getresponse(); response.read(); conn.close()
        self.assertEqual(response.status, 401); self.assertIsNone(response.getheader('Set-Cookie'))

    def test_every_tailnet_device_opens_with_no_passphrase_also_after_a_restart(self):
        self.first_setup(); self.start()
        for _ in range(2):
            s, d, phone = self.request('GET', '/api/view/session', headers=TAILNET)
            self.assertEqual(s, 200, d); self.assertTrue(d['result']['authenticated']); self.assertTrue(phone)
            self.assertOwnerHome(phone)
            self.start()

    def test_the_wizard_window_on_the_box_opens_with_no_passphrase(self):
        self.first_setup(); self.start()
        with patch('front_door.host_side', return_value=False), patch('front_door.reverse_name', return_value=AGENT_SERVICE):
            s, d, window = self.request('GET', '/api/view/session')
        self.assertEqual(s, 200, d); self.assertTrue(window)
        self.assertEqual(self.engine.status()['state'], 'ready')

    def test_other_callers_inside_the_box_are_refused(self):
        """Other apps (link networks), Messenger's own bridges and sign-in browser, the agent engine on the gateway
        network, and a container that named itself like the Agent Service but sits on a link network: also on a
        fresh box, where the box has made the address but nobody opened it yet."""
        for opened in (False, True):
            if opened: self.first_setup(); self.start()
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
            self.assertFalse(self.server.box_key.claimed()) if not opened else None

    def test_the_mac_window_before_its_tailscale_sign_in_opens_with_no_passphrase(self):
        """A new Mac installs Messenger at first launch, before any Tailscale sign-in. Its window then reaches the
        app's loopback port with no identity header (try-wizard wizard-local-routes app_location). The first open
        gets the owner's session; that window keeps opening after restarts with its own session. A cookieless plain
        call to the port is refused afterwards, while a tailnet device gets in."""
        window = self.first_setup(headers={})
        self.assertTrue(self.server.box_key.claimed())
        for _ in range(2):
            self.start()
            s, d, _ = self.request('GET', '/api/view/session', cookie=window)
            self.assertEqual(s, 200, d)
            self.assertOwnerHome(window)
        self.start()
        s, d, cookie = self.request('GET', '/api/view/session', headers={'Origin': None})
        self.assertEqual((s, d['error']['code']), (401, 'device_not_signed_in')); self.assertIsNone(cookie)
        s, d, phone = self.request('GET', '/api/view/session', headers=TAILNET)
        self.assertEqual(s, 200, d); self.assertTrue(phone)

    def test_the_mac_window_door_opens_every_time_before_the_tailscale_sign_in(self):
        """Issue 793: after the first open claimed the key, the Mac window kept no session cookie and got \"Open
        Messages from your Wizard\" on every later open. Its door (try-wizard wizard-local-routes, Messenger's route)
        now names the owner like a Serve row: owner@wizard.local before the sign-in. With that name the window opens
        on every load, also after a restart and with no cookie at all; without it the port stays closed."""
        window_door = {'Tailscale-User-Login': 'owner@wizard.local', 'Origin': None}
        self.first_setup(headers={})
        self.assertTrue(self.server.box_key.claimed()); self.assertTrue(self.server.auth.opened())
        for _ in range(2):
            self.start()
            for _ in range(2):
                s, d, window = self.request('GET', '/api/view/session', headers=window_door)
                self.assertEqual(s, 200, d); self.assertTrue(d['result']['authenticated']); self.assertTrue(window)
                self.assertOwnerHome(window)
        s, d, cookie = self.request('GET', '/api/view/session', headers={'Origin': None})
        self.assertEqual((s, d['error']['code']), (401, 'device_not_signed_in')); self.assertIsNone(cookie)

    def test_a_setup_only_session_is_never_raised_without_the_front_door(self):
        """After the owner opened it, a leftover setup-only cookie on a plain call stays outside."""
        early = 'wizard_messenger_session=' + self.server.auth.create(owner_setup=True)[0]
        self.first_setup(); self.start()
        s, d, cookie = self.request('GET', '/api/view/session', cookie=early)
        self.assertEqual((s, d['error']['code']), (401, 'device_not_signed_in'))
        self.assertEqual(self.engine.status()['state'], 'locked')

    def test_the_box_opens_the_vault_by_itself_after_a_restart(self):
        from web import keep_unlocked
        self.first_setup(); self.start()
        sessions = len(self.server.auth.sessions)
        with patch('web.time.sleep', side_effect=StopIteration):
            with self.assertRaises(StopIteration): keep_unlocked(self.server)
        self.assertEqual(self.engine.status()['state'], 'ready')
        self.assertEqual(len(self.server.auth.sessions), sessions)

    def test_an_owners_own_passphrase_is_never_touched(self):
        """An owner who chose a passphrase before (Stable) and opened Messenger with it keeps it: never set aside,
        never stored, still asked."""
        password = 'my own sixteen chars'
        self.engine.VAULTS[str(self.data)] = password
        self.server.auth.remember_password(password)
        self.server.auth.create(owner_setup=True); self.server.auth.create()   # it was opened with the passphrase
        self.start()
        s, d, _ = self.request('GET', '/api/view/trusted-owner')
        self.assertEqual(s, 403)
        s, d, _ = self.request('GET', '/api/view/session')
        self.assertEqual((s, d['error']['code']), (401, 'session_unlock_required'))
        self.assertFalse((self.data / 'box-unlock.json').exists())
        self.assertEqual((self.engine._vault(), self.engine.asides), (password, 0))
        s, d, cookie = self.request('POST', '/api/view/unlock', {'vault_password': password})
        self.assertEqual(s, 200, d)
        s, d, _ = self.request('POST', '/api/view/unlock', {'vault_password': password, 'remember_wizard': True}, cookie)
        self.assertEqual((s, d['error']['code']), (403, 'owner_only'))
        self.assertFalse((self.data / 'box-unlock.json').exists())

    def test_a_passphrase_owner_with_no_live_session_is_never_touched(self):
        self.engine.VAULTS[str(self.data)] = 'my own sixteen chars'
        self.server.auth.remember_password('my own sixteen chars')
        self.start()
        s, d, _ = self.request('GET', '/api/view/session')
        self.assertEqual((s, d['error']['code']), (401, 'session_unlock_required'))
        self.assertEqual(self.engine.asides, 0); self.assertFalse((self.data / 'box-unlock.json').exists())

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
        self.assertFalse((self.data / 'box-unlock.json').exists())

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


class SetAside(unittest.TestCase):
    def test_the_real_engine_sets_a_stranded_address_aside_and_keeps_it(self):
        from engine import MarmotEngine
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {'MESSENGER_WND_GUARD': '0', 'XDG_RUNTIME_DIR': d + '/run'}):
            e = MarmotEngine(d)
            (Path(d) / 'keyrings').mkdir(); (Path(d) / 'keyrings' / 'login.keyring').write_text('sealed')
            self.assertTrue(e.stranded_vault())
            (Path(d) / 'identity-public.json').write_text('{}'); (e.home / 'db').write_text('x')
            self.assertFalse(e.stranded_vault())   # a finished address is never a stranded vault
            self.assertTrue(e.status()['account_configured'])
            # A closed vault is not "locked" over D-Bus: that call starts a second keyring provider, which then holds
            # the bus name so the new vault's unlock fails (seen in the real image: "The messaging vault remains locked").
            with patch('engine.subprocess.run') as run:
                aside = e.set_aside()
            self.assertFalse(any('org.freedesktop.Secret.Service.Lock' in c.args[0] for c in run.call_args_list))
            self.assertFalse(e.status()['account_configured'])
            self.assertTrue(e.home.is_dir()); self.assertEqual(list(e.home.iterdir()), [])
            self.assertEqual((aside / 'keyrings' / 'login.keyring').read_text(), 'sealed')
            self.assertEqual((aside / 'marmot' / 'db').read_text(), 'x')
            self.assertEqual(stat.S_IMODE(aside.stat().st_mode), 0o700)


if __name__ == '__main__':
    unittest.main()
