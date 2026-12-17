"""Issue 884: the relay list for Wizard-to-Wizard chats is the owner's setting (Settings › Wizard chats › Relays).

Defaults have two operators; at most four; wnd starts with the stored list; a change restarts wnd with the new
list and rewrites the account's nip65 and inbox (kind 10050) lists, then publishes a key package there.
"""
import json, os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ['MESSENGER_WND_GUARD'] = '0'
import engine
import relays

EU, SECOND = 'wss://relay.eu.whitenoise.chat', 'wss://nostr.21crypto.ch'


class Alive:
    def poll(self): return None
    def wait(self, timeout=None): return 0
    def terminate(self): pass
    def kill(self): pass


class FakeWnd(engine.MarmotEngine):
    """wnd as seen through _rpc, with the account's two relay lists and a launch log."""
    def __init__(self, data):
        super().__init__(data)
        self.lists = {'nip65': ['wss://relay.eu.whitenoise.chat', 'wss://relay.us.whitenoise.chat'],
                      'inbox': ['wss://relay.eu.whitenoise.chat', 'wss://relay.us.whitenoise.chat']}
        self.accounts = [{'account_id': 'a' * 64, 'npub': 'npub1x', 'profile': {}}]
        self.calls, self.launches, self.online = [], [], True
        self.daemon, self.unlocked = Alive(), True

    def _sync_quietly(self):
        pass  # the tests call sync_account_relays themselves (no background thread outliving the temp dir)

    def _launch(self):
        self.launches.append(['wnd', *self.daemon_args(None)])
        self.daemon = Alive()

    def _rpc(self, request, timeout=90):
        if request == 'Shutdown':
            return ''
        command = request['Execute']['cli']['command']
        name = command if isinstance(command, str) else next(iter(command))
        self.calls.append(json.dumps(command))
        if name == 'Whoami':
            return json.dumps({'ok': True, 'result': {'accounts': self.accounts}})
        if not self.online:
            return json.dumps({'ok': False, 'error': {'code': 'relay_transport', 'message': 'x'}})
        if name == 'Relays':
            sub = command['Relays']['command']; verb = next(iter(sub)); arg = sub[verb]
            have = self.lists[arg['relay_type']]
            if verb == 'Add' and arg['url'] not in have: have.append(arg['url'])
            if verb == 'Remove' and arg['url'] in have: have.remove(arg['url'])
            return json.dumps({'ok': True, 'result': {'relays': list(have)}})
        if name == 'Keys':
            return json.dumps({'ok': True, 'result': {'key_package_bytes': 470}})
        raise AssertionError(name)


class RelayList(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.data = self.tmp.name
        self.env = mock.patch.dict(os.environ, {}, clear=False); self.env.start(); os.environ.pop('MESSENGER_RELAYS', None)

    def tearDown(self):
        self.env.stop(); self.tmp.cleanup()

    def test_defaults_are_two_operators(self):
        self.assertEqual(relays.load(self.data), [EU, SECOND])
        self.assertNotIn('whitenoise', SECOND); self.assertNotIn('aiwizards', SECOND)

    def test_add_remove_reset_and_cap(self):
        self.assertEqual(relays.change(self.data, 'add', 'relay.damus.io/'), [EU, SECOND, 'wss://relay.damus.io'])
        relays.change(self.data, 'add', 'wss://nos.lol')
        with self.assertRaises(relays.RelayError) as full:
            relays.change(self.data, 'add', 'wss://offchain.pub')
        self.assertEqual(full.exception.code, 'relays_full')
        self.assertEqual(relays.change(self.data, 'remove', 'wss://relay.damus.io'), [EU, SECOND, 'wss://nos.lol'])
        self.assertTrue(relays.customized(self.data))
        self.assertEqual(relays.change(self.data, 'reset'), [EU, SECOND])
        self.assertEqual(relays.change(self.data, 'remove', 'wss://not.in.the.list'), [EU, SECOND])
        self.assertFalse(relays.customized(self.data))  # removing a relay that isn't there changes nothing
        self.assertFalse(relays.customized(self.data))

    def test_never_empty_and_only_wss(self):
        relays.change(self.data, 'remove', SECOND)
        with self.assertRaises(relays.RelayError) as empty:
            relays.change(self.data, 'remove', EU)
        self.assertEqual(empty.exception.code, 'relays_empty')
        for bad in ['ws://relay.example.com', 'https://x y', 'wss://', 'wss://a.b/?q=1', 'wss://u:p@a.b', 'x' * 300]:
            with self.assertRaises(relays.RelayError, msg=bad):
                relays.normalize(bad)

    def test_unreadable_file_falls_back_to_defaults(self):
        with open(os.path.join(self.data, relays.FILE), 'w') as f: f.write('{nope')
        self.assertEqual(relays.load(self.data), [EU, SECOND])

    def test_probe_refuses_private_addresses(self):
        relays.forget_probe()
        with mock.patch('urllib.request.OpenerDirector.open') as opened:
            result = relays.probe('wss://127.0.0.1:7777')
        opened.assert_not_called()
        self.assertFalse(result['reachable'])


class EngineRelays(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ.pop('MESSENGER_RELAYS', None)
        self.e = FakeWnd(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_wnd_starts_with_the_stored_list(self):
        self.e._launch()
        args = self.e.launches[-1]
        self.assertEqual(args[args.index('--discovery-relays') + 1], f'{EU},{SECOND}')
        self.assertEqual(args[args.index('--default-account-relays') + 1], f'{EU},{SECOND}')

    def test_replaceable_reads_come_from_a_relay_that_answers(self):
        # wnd reads the current profile / relay lists from one relay only: the first that answers, not a dead first one.
        with mock.patch.object(relays, 'probe_all', return_value=[{'url': EU, 'reachable': False}, {'url': SECOND, 'reachable': True}]):
            self.assertEqual(relays.first_reachable([EU, SECOND]), SECOND)
        with mock.patch.object(relays, 'probe_all', return_value=[{'url': EU, 'reachable': False}, {'url': SECOND, 'reachable': False}]):
            self.assertIsNone(relays.first_reachable([EU, SECOND]))
        self.assertEqual(self.e.daemon_args(SECOND)[:2], ['--relay', SECOND])
        self.assertNotIn('--relay', self.e.daemon_args(None))

    def test_existing_account_moves_onto_the_list_once(self):
        self.assertTrue(self.e.sync_account_relays())
        self.assertEqual(self.e.lists, {'nip65': [EU, SECOND], 'inbox': [EU, SECOND]})
        self.assertIn('{"Keys": {"command": "Publish"}}', self.e.calls)
        self.e.calls.clear()
        self.assertFalse(self.e.sync_account_relays())  # already on it: nothing published again
        self.assertEqual(self.e.calls, [])
        self.assertTrue(self.e.relay_settings()['published'])

    def test_change_restarts_wnd_and_republishes(self):
        self.e.change_relays('add', 'wss://relay.damus.io')
        args = self.e.launches[-1]
        self.assertEqual(args[args.index('--default-account-relays') + 1], f'{EU},{SECOND},wss://relay.damus.io')
        self.e.sync_account_relays()
        self.assertEqual(self.e.lists['inbox'], [EU, SECOND, 'wss://relay.damus.io'])
        self.e.change_relays('reset')
        self.assertEqual(self.e.launches[-1][-1], f'{EU},{SECOND}')
        self.e.sync_account_relays()
        self.assertEqual(self.e.lists['nip65'], [EU, SECOND])
        self.assertEqual(self.e.accounts[0]['account_id'], 'a' * 64)  # identity untouched

    def test_offline_publish_is_retried_later(self):
        self.e.online = False
        self.assertFalse(self.e.sync_account_relays(now=1000))
        self.assertFalse(self.e.relay_settings()['published'])
        self.e.online = True
        self.assertFalse(self.e.sync_account_relays(now=1001))  # waits for the retry time
        self.assertTrue(self.e.sync_account_relays(now=1000 + 31))

    def test_bad_input_is_a_400(self):
        with self.assertRaises(engine.EngineError) as bad:
            self.e.change_relays('add', 'http://nope')
        self.assertEqual(bad.exception.status, 400)


if __name__ == '__main__':
    unittest.main()


class GroupRoutesPatch(unittest.TestCase):
    """Existing chats publish to and read from the union of their own relays and the account's relay list."""
    def test_patch_is_recorded_and_applied_after_relay_expiry(self):
        import hashlib
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        patch = root / 'engine' / 'patches' / '0004-group-routes-account-relays.patch'
        text = patch.read_text()
        self.assertIn('fn with_account_relays(', text)
        self.assertIn('endpoints: with_account_relays(route.endpoints, &state.key_package_endpoints)', text)
        provenance = json.loads((root / 'engine' / 'provenance.json').read_text())['group_routes_patch']
        self.assertEqual(provenance['sha256'], hashlib.sha256(patch.read_bytes()).hexdigest())
        dockerfile = (root / 'Dockerfile').read_text()
        self.assertLess(dockerfile.index('am /engine-patches/0003-relay-expiry.patch'), dockerfile.index('am /engine-patches/0004-group-routes-account-relays.patch'))
        self.assertIn('relay-expiry,group-routes-account-relays,', dockerfile)  # issue 887's patch label follows
