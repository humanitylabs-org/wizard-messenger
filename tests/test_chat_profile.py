"""Issue 885: with the private-profiles switch on, the owner's name travels inside each Wizard chat, never in a public
profile. A fake wnd (two members per chat, a timeline per chat) stands in for the daemon."""
import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ['MESSENGER_WND_GUARD'] = '0'
import agent_label
import chat_profile
import engine

ME = {'account_id': 'a' * 64, 'npub': 'npub1' + 'q' * 58}
PEER = {'account_id': 'b' * 64, 'npub': 'npub1' + 'p' * 58}
GROUP = 'cd' * 16
PASS = 'a-long-test-passphrase-885'


class Alive:
    def poll(self): return None


class FakeWnd(engine.MarmotEngine):
    def __init__(self, data, public_name='James', peer_public=''):
        super().__init__(data)
        self.profile = {'display_name': public_name} if public_name else {}
        self.peer_public = peer_public
        self.calls = []
        self.sent = []          # texts sent into GROUP
        self.timeline = []      # messages in GROUP
        self.groups = [{'group_id': GROUP, 'name': 'Direct message', 'profile': {'name': 'Direct message', 'description': ''}}]
        self.invites_list = []
        self.created = []

    def _unlock(self, password):
        engine.vault_password(password)
        self.daemon = Alive(); self.unlocked = True

    def _rpc(self, request, timeout=90):
        command = request['Execute']['cli']['command']
        name = command if isinstance(command, str) else next(iter(command))
        self.calls.append((name, command))
        ok = lambda result: json.dumps({'ok': True, 'result': result})
        if name == 'Whoami':
            return ok({'accounts': [dict(ME, profile=dict(self.profile))]})
        if name == 'Profile':
            update = command['Profile']['command']['Update']
            for k in ('name', 'display_name', 'about', 'picture'):
                if update[k] is not None: self.profile[k] = update[k]
            return ok({})
        if name == 'Keys':
            return ok({})
        if name == 'Users':
            return ok({'profile': {'display_name': self.peer_public}})
        if name == 'Groups':
            sub = command['Groups']['command']
            if sub == 'List': return ok({'groups': self.groups})
            if sub == 'Invites': return ok({'invites': self.invites_list})
            key = next(iter(sub))
            if key == 'Members':
                return ok({'members': [dict(ME, member_id=ME['account_id']), dict(PEER, member_id=PEER['account_id'])]})
            if key == 'Create':
                self.created.append(sub['Create'])
                group = {'group_id': 'ef' * 16, 'name': sub['Create']['name'], 'profile': {'description': sub['Create']['description'] or ''}}
                self.groups.append(group)
                return ok(group)
        if name == 'Messages':
            sub = command['Messages']['command']
            if 'Send' in sub:
                text = sub['Send']['args'][0]
                self.sent.append((sub['Send']['group_flag'], text))
                self.timeline.append({'message_id': '%064x' % (len(self.timeline) + 1), 'group_id': sub['Send']['group_flag'], 'from': ME['account_id'],
                                      'plaintext': text, 'direction': 'sent', 'timeline_at': 1000 + len(self.timeline), 'kind': 9})
                return ok({'message_ids': ['x'], 'published': True})
            if 'Timeline' in sub:
                return ok({'account_id': ME['account_id'], 'messages': list(self.timeline)})
        if name == 'Media':  # issue 886: a new chat names the media server (SetEndpoints)
            return ok({})
        raise AssertionError(name)

    def receive(self, text, at):
        self.timeline.append({'message_id': '%064x' % (len(self.timeline) + 1), 'group_id': GROUP, 'from': PEER['account_id'],
                              'plaintext': text, 'direction': 'received', 'timeline_at': at, 'kind': 9})


class Format(unittest.TestCase):
    def test_round_trip_and_ordinary_messages(self):
        text = chat_profile.message_text('Zoë "Z" Müller')
        self.assertTrue(text.startswith('Wizard profile: Zoë "Z" Müller'))
        self.assertEqual(chat_profile.read(text), {'name': 'Zoë "Z" Müller'})
        self.assertIsNone(chat_profile.read('Wizard profile: James'))  # no field: an ordinary message
        self.assertIsNone(chat_profile.read('hello'))
        agent = agent_label.wizard_text('hi', 'Archimedes', ME['account_id'], 'James')
        self.assertIsNone(chat_profile.read(agent))
        self.assertEqual(agent_label.read(agent, ME['account_id'])[1]['name'], 'Archimedes')  # issue 877 unchanged
        self.assertEqual(chat_profile.short_npub(PEER['npub']), PEER['npub'][:8] + '…' + PEER['npub'][-4:])


class SwitchOff(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.e = FakeWnd(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_nothing_changes(self):
        self.e.setup({'action': 'create', 'vault_password': PASS, 'display_name': 'Jim'})
        self.assertEqual(self.e.profile['display_name'], 'Jim')  # published as before
        self.assertFalse(self.e.sync_private_profiles())
        self.assertEqual(self.e.sent, [])
        self.e.create_dm({'pubkey': 'c' * 64, 'name': 'Bob'})
        self.assertIsNone(self.e.created[-1]['description'])
        self.assertEqual(self.e.messages(GROUP)['notices'], [])


class SwitchOn(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.e = FakeWnd(self.tmp.name)
        self.e.setup({'action': 'unlock', 'vault_password': PASS})
        self.e.switches.set(chat_profile.SWITCH, True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_existing_identity_clears_profile_once_and_shares_name_in_chat(self):
        self.assertTrue(self.e.sync_private_profiles())
        self.assertEqual({k: self.e.profile.get(k) for k in ('name', 'display_name', 'about', 'picture')},
                         {'name': '', 'display_name': '', 'about': '', 'picture': ''})
        self.assertEqual(self.e.sent, [(GROUP, chat_profile.message_text('James'))])
        self.assertEqual(self.e.identity()['identity']['display_name'], 'James')  # kept on the box
        # Once: a second tick neither publishes nor sends again.
        profiles = sum(1 for n, _ in self.e.calls if n == 'Profile')
        self.assertFalse(self.e.sync_private_profiles())
        self.assertEqual(sum(1 for n, _ in self.e.calls if n == 'Profile'), profiles)
        page = self.e.messages(GROUP)
        self.assertEqual(page['messages'], [])  # the profile message is never a bubble
        self.assertEqual([n['text'] for n in page['notices']], [chat_profile.LINE])

    def test_emptied_profile_goes_out_again_until_every_relay_took_it(self):
        now = [5000.0]
        self.e.profiles.clock = lambda: now[0]
        clears = lambda: sum(1 for n, c in self.e.calls if n == 'Profile' and c['Profile']['command']['Update']['name'] == '')
        for _ in range(10):
            self.e.sync_private_profiles()
            self.e.sync_private_profiles()  # sooner than CLEAR_EVERY: nothing
            now[0] += chat_profile.CLEAR_EVERY
        self.assertEqual(clears(), chat_profile.CLEAR_PASSES)

    def test_rename_stays_off_the_relays_and_goes_into_chats(self):
        self.e.sync_private_profiles()
        before = sum(1 for n, _ in self.e.calls if n == 'Profile')
        self.e.setup({'action': 'create', 'vault_password': PASS, 'display_name': 'Jamie'})
        self.assertEqual(sum(1 for n, _ in self.e.calls if n == 'Profile'), before)
        self.assertEqual(self.e.identity()['identity']['display_name'], 'Jamie')
        self.assertTrue(self.e.sync_private_profiles())
        self.assertEqual(self.e.sent[-1], (GROUP, chat_profile.message_text('Jamie')))

    def test_peer_name_from_chat_wins_newest_first_and_survives_restart(self):
        self.e.peer_public = 'Public Bob'
        self.e.receive('hi', 10)
        self.e.receive(chat_profile.message_text('Bob'), 11)
        page = self.e.messages(GROUP)
        self.assertEqual([m['text'] for m in page['messages']], ['hi'])
        self.assertEqual(self.e.dms()['dms'][0]['members'][1]['display_name'], 'Bob')
        self.e.receive(chat_profile.message_text('Robert'), 12)
        self.e.messages(GROUP)
        self.assertEqual(self.e.dms()['dms'][0]['members'][1]['display_name'], 'Robert')
        again = FakeWnd(self.tmp.name)  # a restart: the names are on the box
        again.setup({'action': 'unlock', 'vault_password': PASS})
        self.assertEqual(again.dms()['dms'][0]['members'][1]['display_name'], 'Robert')

    def test_invitation_names_the_inviter_and_short_npub_until_then(self):
        self.assertEqual(self.e.dms()['dms'][0]['members'][1]['display_name'], chat_profile.short_npub(PEER['npub']))
        invite = {'group_id': '12' * 16, 'name': 'Direct message', 'welcomer_account_id': PEER['account_id'],
                  'profile': {'description': chat_profile.description('Bob')}}
        self.e.invites_list = [invite]
        listed = self.e.invites()['invites'][0]
        self.assertEqual(engine.peer_member(listed['members'], self.e.identity()['identity'])['display_name'], 'Bob')

    def test_own_invitation_carries_owner_name_but_never_names_the_peer(self):
        self.e.sync_private_profiles()
        result = self.e.create_dm({'pubkey': 'c' * 64, 'name': 'Bob'})
        self.assertEqual(chat_profile.read(self.e.created[-1]['description']), {'name': 'James'})
        names = [m['display_name'] for m in self.e.dms()['dms'][-1]['members']]
        self.assertNotIn('James', names[1:])
        self.assertTrue(result['invite_sent'])

    def test_switch_off_publishes_the_name_again(self):
        self.e.sync_private_profiles()
        self.e.switches.set(chat_profile.SWITCH, False)
        self.assertTrue(self.e.sync_private_profiles())
        self.assertEqual(self.e.profile['display_name'], 'James')
        self.assertFalse(self.e.sync_private_profiles())


if __name__ == '__main__':
    unittest.main()
