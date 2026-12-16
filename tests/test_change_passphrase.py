"""Wizard-os issue 1680 (switch change-passphrase): the owner changes his Messages passphrase in Settings. The vault
key, and with it the address and every chat, never changes: the box keeps it wrapped with the new passphrase only, so
the new passphrase opens Messages after a restart, a Lock and on a new device, and the old one is refused. Works on a
Passphrase lock Wizard (issue 669) and on a Messenger whose owner chose his passphrase at setup (before issue 667)."""
import json
from test_box_key import BoxKeyHTTP, TAILNET, TOKEN

OLD = 'correct horse battery staple'
NEW = 'a brand new passphrase for messages'
OWN = 'my own sixteen chars'


class ChangePassphrase(BoxKeyHTTP):
    def switch(self, on=True):
        self.server.switches.set('change-passphrase', on)

    def owner(self):
        cookie = self.first_setup()
        s, d, _ = self.request('GET', '/api/view/session', cookie=cookie, headers=TAILNET)
        self.assertEqual(s, 200, d)
        return cookie, d['result']['csrf_token']

    def post(self, cookie, csrf, body):
        return self.request('POST', '/api/view/passphrase-lock', body, cookie=cookie, csrf=csrf)

    def change(self, cookie, csrf, current=OLD, new=NEW):
        return self.post(cookie, csrf, {'action': 'change', 'passphrase': current, 'new_passphrase': new})

    def locked_owner(self):
        cookie, csrf = self.owner()
        s, d, _ = self.post(cookie, csrf, {'action': 'on', 'passphrase': OLD})
        self.assertEqual(s, 200, d)
        return cookie, csrf

    def own_passphrase_owner(self):
        """A Messenger set up before the box kept its key: the owner's passphrase is the vault's own key."""
        self.engine.VAULTS[str(self.data)] = OWN
        self.server.auth.remember_password(OWN)
        self.start()
        s, d, cookie = self.request('POST', '/api/view/unlock', {'vault_password': OWN})
        self.assertEqual(s, 200, d)
        return cookie, d['result']['csrf_token']

    def assertOpensOnlyWith(self, new, old):
        """After a restart: the old passphrase is refused on a new device, the new one opens Messages."""
        self.start()
        self.assertEqual(self.engine.status()['state'], 'locked')
        s, d, _ = self.request('GET', '/api/view/session', headers=TAILNET)
        self.assertEqual((s, d['error']['code']), (401, 'session_unlock_required'))
        s, d, c = self.request('POST', '/api/view/unlock', {'vault_password': old}, headers=TAILNET)
        self.assertEqual((s, d['error']['code']), (401, 'vault_unlock_failed')); self.assertIsNone(c)
        s, d, c = self.request('POST', '/api/view/unlock', {'vault_password': new}, headers=TAILNET)
        self.assertEqual(s, 200, d); self.assertOwnerHome(c)
        return c

    def test_switch_off_nothing_changes(self):
        cookie, csrf = self.locked_owner()
        s, d, _ = self.request('GET', '/api/view/passphrase-lock', cookie=cookie)
        self.assertEqual(d['result'], {'on': True, 'available': True})
        s, d, _ = self.change(cookie, csrf)
        self.assertEqual((s, d['error']['code']), (409, 'passphrase_change_unavailable'))
        self.assertEqual(self.server.box_key.open_with(OLD), self.engine.VAULTS[str(self.data)])

    def test_switch_off_an_own_passphrase_messenger_still_shows_nothing(self):
        cookie, csrf = self.own_passphrase_owner()
        s, d, _ = self.request('GET', '/api/view/passphrase-lock', cookie=cookie)
        self.assertEqual(d['result'], {'on': False, 'available': False})
        s, d, _ = self.change(cookie, csrf, OWN)
        self.assertEqual(s, 409, d); self.assertFalse((self.data / 'box-unlock.json').exists())

    def test_passphrase_lock_change_keeps_the_vault(self):
        cookie, csrf = self.locked_owner(); self.switch()
        vault = self.engine.VAULTS[str(self.data)]
        s, d, _ = self.request('GET', '/api/view/passphrase-lock', cookie=cookie)
        self.assertEqual(d['result'], {'on': True, 'available': True, 'change': True, 'kind': 'lock'})
        s, d, _ = self.change(cookie, csrf, 'not the passphrase at all')
        self.assertEqual((s, d['error']['code']), (401, 'vault_unlock_failed'))
        s, d, _ = self.change(cookie, csrf, OLD, 'too short')
        self.assertEqual((s, d['error']['code']), (400, 'invalid_vault_password'))
        s, d, _ = self.change(cookie, csrf)
        self.assertEqual((s, d['result']), (200, {'on': True, 'available': True, 'change': True, 'kind': 'lock'}), d)
        raw = (self.data / 'box-unlock.json').read_text()
        self.assertNotIn(NEW, raw); self.assertNotIn(vault, raw)
        self.assertOwnerHome(cookie)   # the open session goes on
        self.assertOpensOnlyWith(NEW, OLD)
        self.assertEqual((self.engine.VAULTS[str(self.data)], self.engine.asides), (vault, 0))   # same vault, same address

    def test_an_own_passphrase_messenger_changes_it_and_keeps_its_account(self):
        cookie, csrf = self.own_passphrase_owner(); self.switch()
        s, d, _ = self.request('GET', '/api/view/passphrase-lock', cookie=cookie)
        self.assertEqual(d['result'], {'on': True, 'available': True, 'change': True, 'kind': 'vault'})
        s, d, _ = self.change(cookie, csrf, 'not the passphrase at all')
        self.assertEqual((s, d['error']['code']), (401, 'vault_unlock_failed'))
        self.assertFalse((self.data / 'box-unlock.json').exists())
        s, d, _ = self.change(cookie, csrf, OWN)
        self.assertEqual((s, d['result']['kind']), (200, 'lock'), d)
        self.assertEqual(json.loads((self.data / 'box-unlock.json').read_text())['version'], 2)
        self.assertIsNone(self.server.box_key.password())   # nothing on the box opens it by itself
        c = self.assertOpensOnlyWith(NEW, OWN)
        self.assertEqual((self.engine.VAULTS[str(self.data)], self.engine.asides), (OWN, 0))   # same vault, same address
        # The owner's own browser after a Lock: the new passphrase opens it again through api/setup.
        s, d, _ = self.request('GET', '/api/view/session', cookie=c)
        csrf = d['result']['csrf_token']
        self.request('POST', '/api/setup', {'action': 'lock'}, cookie=c, csrf=csrf)
        s, d, _ = self.request('POST', '/api/setup', {'action': 'unlock', 'vault_password': OWN}, cookie=c, csrf=csrf)
        self.assertEqual(s, 401, d)
        s, d, _ = self.request('POST', '/api/setup', {'action': 'unlock', 'vault_password': NEW}, cookie=c, csrf=csrf)
        self.assertEqual(s, 200, d); self.assertOwnerHome(c)

    def test_fingerprint_copies_of_the_old_passphrase_are_dropped(self):
        cookie, csrf = self.locked_owner(); self.switch()
        keys = self.server.passkeys
        keys.keys = [{'id': 'k1', 'wrap': 'A' * 48}, {'id': 'k2'}]
        s, d, _ = self.change(cookie, csrf)
        self.assertEqual(s, 200, d)
        self.assertEqual([k.get('wrap') for k in keys.keys], [None, None])

    def test_only_the_owner_changes_it(self):
        cookie, csrf = self.locked_owner(); self.switch()
        s, d, _ = self.change(None, None)
        self.assertEqual(s, 401, d)
        s, d, _ = self.change(cookie, None)
        self.assertEqual((s, d['error']['code']), (403, 'csrf_forbidden'))
        s, d, _ = self.request('POST', '/api/view/passphrase-lock', {'action': 'change', 'passphrase': OLD, 'new_passphrase': NEW},
                               headers={'Authorization': 'Bearer ' + TOKEN})
        self.assertEqual(s, 403, d)
        self.assertEqual(self.server.box_key.open_with(OLD), self.engine.VAULTS[str(self.data)])


# Only the tests above: the box-key tests run in their own module.
for _name in dir(BoxKeyHTTP):
    if _name.startswith('test_'):
        setattr(ChangePassphrase, _name, None)
del BoxKeyHTTP
