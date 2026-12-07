"""Issue 669 (app switch passphrase-lock): on a Wizard where the box keeps Messenger's key (issue 667), an owner who
wants one can put a passphrase on it. The kept key is then stored only wrapped with that passphrase, so a restart, a
Lock and a new device all ask for it, as before issue 667; taking it off again (with the passphrase) brings back the
no-passphrase Messenger. With the switch off nothing changes."""
import json
import stat
from unittest.mock import patch
from test_box_key import BoxKeyHTTP, TAILNET, TOKEN

PASS = 'correct horse battery staple'


class PassphraseLock(BoxKeyHTTP):
    def owner(self):
        cookie = self.first_setup()
        s, d, _ = self.request('GET', '/api/view/session', cookie=cookie, headers=TAILNET)
        self.assertEqual(s, 200, d)
        return cookie, d['result']['csrf_token']

    def lock(self, cookie, csrf, action='on', passphrase=PASS):
        return self.request('POST', '/api/view/passphrase-lock', {'action': action, 'passphrase': passphrase}, cookie=cookie, csrf=csrf)

    def turn_on(self):
        cookie, csrf = self.owner()
        self.server.switches.set('passphrase-lock', True)
        s, d, _ = self.lock(cookie, csrf)
        self.assertEqual((s, d['result']), (200, {'on': True, 'available': True}), d)
        return cookie, csrf

    def test_switch_off_offers_nothing_and_changes_nothing(self):
        cookie, csrf = self.owner()
        s, d, _ = self.request('GET', '/api/view/passphrase-lock', cookie=cookie)
        self.assertEqual((s, d['result']), (200, {'on': False, 'available': False}))
        s, d, _ = self.lock(cookie, csrf)
        self.assertEqual((s, d['error']['code']), (403, 'switch_off'))
        self.assertEqual(json.loads((self.data / 'box-unlock.json').read_text())['version'], 1)
        self.start()   # a restart still opens with no passphrase on any front-door device
        s, d, _ = self.request('GET', '/api/view/session', headers=TAILNET)
        self.assertEqual(s, 200, d)

    def test_the_passphrase_wraps_the_key_and_is_never_stored(self):
        self.turn_on()
        raw = (self.data / 'box-unlock.json').read_text()
        value = json.loads(raw)
        self.assertEqual(value['version'], 2); self.assertNotIn('vault_password', value)
        self.assertNotIn(PASS, raw); self.assertNotIn(self.engine.VAULTS[str(self.data)], raw)
        self.assertEqual(stat.S_IMODE((self.data / 'box-unlock.json').stat().st_mode), 0o600)
        self.assertIsNone(self.server.box_key.password())   # keep_unlocked has nothing to open the vault with

    def test_a_restart_asks_for_the_passphrase_on_every_device(self):
        cookie, _ = self.turn_on()
        self.start()
        from web import keep_unlocked
        with patch('web.time.sleep', side_effect=StopIteration):
            try: keep_unlocked(self.server)
            except StopIteration: pass
        self.assertEqual(self.engine.status()['state'], 'locked')   # the box no longer opens it by itself
        # The view sees no trusted Wizard, so it shows the passphrase screen.
        s, d, _ = self.request('GET', '/api/view/trusted-owner', headers=TAILNET)
        self.assertEqual(s, 403, d)
        s, d, c = self.request('GET', '/api/view/session', headers=TAILNET)
        self.assertEqual((s, d['error']['code']), (401, 'session_unlock_required')); self.assertIsNone(c)
        # The owner's own browser: status says locked; its passphrase opens it again (the view's api/setup unlock).
        s, d, _ = self.request('GET', '/api/view/session', cookie=cookie)
        csrf = d['result']['csrf_token']
        s, d, _ = self.request('POST', '/api/setup', {'action': 'unlock', 'vault_password': 'not the passphrase at all'}, cookie=cookie, csrf=csrf)
        self.assertEqual((s, d['error']['code']), (401, 'vault_unlock_failed'))
        s, d, _ = self.request('POST', '/api/setup', {'action': 'unlock', 'vault_password': PASS}, cookie=cookie, csrf=csrf)
        self.assertEqual(s, 200, d); self.assertOwnerHome(cookie)

    def test_a_new_device_unlocks_with_the_passphrase(self):
        self.turn_on()
        s, d, c = self.request('POST', '/api/view/unlock', {'vault_password': 'not the passphrase at all'}, headers=TAILNET)
        self.assertEqual((s, d['error']['code']), (401, 'vault_unlock_failed')); self.assertIsNone(c)
        s, d, c = self.request('POST', '/api/view/unlock', {'vault_password': PASS}, headers=TAILNET)
        self.assertEqual(s, 200, d); self.assertOwnerHome(c)

    def test_lock_messenger_stays_locked_until_the_passphrase(self):
        cookie, csrf = self.turn_on()
        s, d, _ = self.request('POST', '/api/setup', {'action': 'lock'}, cookie=cookie, csrf=csrf)
        self.assertEqual((s, d['result']['state']), (200, 'locked'))
        s, d, _ = self.request('GET', '/api/view/session', headers=TAILNET)
        self.assertEqual((s, d['error']['code']), (401, 'session_unlock_required'))
        self.assertEqual(self.engine.status()['state'], 'locked')
        s, d, _ = self.request('POST', '/api/setup', {'action': 'unlock', 'vault_password': PASS}, cookie=cookie, csrf=csrf)
        self.assertEqual(s, 200, d); self.assertOwnerHome(cookie)

    def test_taking_it_off_needs_the_passphrase_and_brings_back_no_passphrase(self):
        cookie, csrf = self.turn_on()
        self.server.switches.set('passphrase-lock', False)   # never left with a lock it can't remove
        s, d, _ = self.request('GET', '/api/view/passphrase-lock', cookie=cookie)
        self.assertEqual(d['result'], {'on': True, 'available': True})
        s, d, _ = self.lock(cookie, csrf, 'off', 'not the passphrase at all')
        self.assertEqual((s, d['error']['code']), (401, 'vault_unlock_failed'))
        s, d, _ = self.lock(cookie, csrf, 'off')
        self.assertEqual((s, d['result']), (200, {'on': False, 'available': True}), d)
        self.assertEqual(json.loads((self.data / 'box-unlock.json').read_text())['version'], 1)
        self.start()
        s, d, c = self.request('GET', '/api/view/session', headers=TAILNET)
        self.assertEqual(s, 200, d); self.assertOwnerHome(c)

    def test_only_the_owner_sets_it(self):
        cookie, csrf = self.owner(); self.server.switches.set('passphrase-lock', True)
        s, d, _ = self.lock(cookie, csrf, passphrase='too short')
        self.assertEqual((s, d['error']['code']), (400, 'invalid_vault_password'))
        s, d, _ = self.lock(None, None)
        self.assertEqual(s, 401, d)
        s, d, _ = self.lock(cookie, None)
        self.assertEqual((s, d['error']['code']), (403, 'csrf_forbidden'))
        s, d, _ = self.request('POST', '/api/view/passphrase-lock', {'action': 'on', 'passphrase': PASS}, headers={'Authorization': 'Bearer ' + TOKEN})
        self.assertEqual(s, 403, d)   # the agent gate or owner_only: never an agent's
        self.assertFalse(self.server.box_key.locked())


# Only the tests above: the box-key tests run in their own module.
for _name in dir(BoxKeyHTTP):
    if _name.startswith('test_'):
        setattr(PassphraseLock, _name, None)
del BoxKeyHTTP
