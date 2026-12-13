"""Issue 471 (always on since the switch was removed): the box keeps reactions inside what the chat's network takes."""
import json
import tempfile
import unittest
from unittest.mock import Mock

import unified
from engine import EngineError
from unified import UnifiedInbox, reaction_allowed, reaction_rules

LIMITED = ['\u2764\ufe0f', '\U0001F44D', '\U0001F525']
FEATURES = {'type': 'com.beeper.room_features', 'state_key': 'fi.mau.telegram://telegram/9',
            'content': {'reaction': 2, 'reaction_count': 1, 'allowed_reactions': LIMITED}}


class RuleTests(unittest.TestCase):
    def test_rules_from_the_bridges_room_features(self):
        self.assertEqual(reaction_rules([{'type': 'm.room.name', 'content': {'name': 'x'}}]), {'reactions': True, 'allowed': None, 'custom': False, 'count': 0})
        self.assertEqual(reaction_rules([FEATURES])['allowed'], LIMITED)
        # Telegram Premium: any emoji goes (the bridge sends a custom emoji for one it lacks).
        premium = dict(FEATURES, content=dict(FEATURES['content'], custom_emoji_reactions=True))
        self.assertEqual(reaction_rules([premium]), {'reactions': True, 'allowed': None, 'custom': True, 'count': 1})
        # A chat with reactions turned off.
        self.assertFalse(reaction_rules([dict(FEATURES, content={'reaction': -2})])['reactions'])

    def test_compared_without_variation_selectors(self):
        rules = reaction_rules([FEATURES])
        self.assertTrue(reaction_allowed(rules, '\u2764'))
        self.assertTrue(reaction_allowed(rules, '\U0001F44D\ufe0f'))
        self.assertFalse(reaction_allowed(rules, '\u26a1'))
        self.assertTrue(reaction_allowed(reaction_rules([]), '\u26a1'))
        self.assertFalse(reaction_allowed({'reactions': False, 'allowed': None}, '\u26a1'))


class ReactTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        engine = Mock()
        engine.status.return_value = {'state': 'locked'}
        self.inbox = UnifiedInbox(self.tmp.name, engine)
        self.inbox.matrix_token = lambda: 'x'
        self.a = self.inbox.store.identity('telegram', '!zoe', 'Zoe')
        self.inbox.rooms['!zoe'] = {'network': 'telegram', 'kind': 'person', 'label': 'Zoe', 'names': {}}
        self.state = [FEATURES]
        self.calls = []

        def mx(path, method='GET', body=None, timeout=15):
            self.calls.append((method, path, body))
            if method == 'GET' and path.endswith('/state'):
                return self.state
            return {'event_id': '$r%d' % len(self.calls)}
        self.inbox.mx = mx
        self.inbox.ingest(self.a, self.inbox.rooms['!zoe'], {'event_id': '$m', 'type': 'm.room.message', 'sender': '@telegram_9:messenger.internal',
                                                             'origin_server_ts': 1000, 'content': {'msgtype': 'm.text', 'body': 'hi'}})

    def sent(self):
        return [c for c in self.calls if c[0] == 'PUT' and '/send/m.reaction/' in c[1]]

    def test_a_stale_stored_off_value_changes_nothing(self):
        # The full-reactions switch is gone: a value a box still holds for it is ignored.
        self.inbox.switches.path.write_text(json.dumps({'switches': {'full-reactions': False}}))
        self.assertNotIn('full-reactions', [s['id'] for s in self.inbox.switches.listing()['switches']])
        with self.assertRaises(EngineError) as e:
            self.inbox.react('$m', {'key': '\u26a1'})
        self.assertEqual((e.exception.code, e.exception.status), ('reaction_not_allowed', 409))
        self.assertEqual(self.sent(), [])
        r = self.inbox.dispatch('GET', '/api/unified/messages/$m/reactions', {})
        self.assertEqual(r['allowed'], LIMITED)

    def test_refuses_one_the_chat_does_not_take_before_sending(self):
        with self.assertRaises(EngineError) as e:
            self.inbox.react('$m', {'key': '\u26a1'})
        self.assertEqual((e.exception.code, e.exception.status), ('reaction_not_allowed', 409))
        self.assertEqual(e.exception.message, 'Telegram only allows some reactions in this chat')
        self.assertEqual(self.sent(), [])
        self.assertEqual(self.inbox.row('$m')['reactions'], [])
        # One it takes goes through, then taking it back is never refused.
        self.inbox.react('$m', {'key': '\U0001F525'})
        self.assertEqual([c[2]['m.relates_to']['key'] for c in self.sent()], ['\U0001F525'])
        self.state = [dict(FEATURES, content={'reaction': -2})]
        self.inbox.react('$m', {'key': '\U0001F525'})
        self.assertEqual(self.inbox.row('$m')['reactions'], [])

    def test_rules_are_read_once_per_room_for_a_while(self):
        for key in ('\U0001F525', '\U0001F44D', '\u2764'):
            self.inbox.react('$m', {'key': key})
        self.assertEqual(sum(1 for c in self.calls if c[1].endswith('/state')), 1)

    def test_no_reactions_at_all(self):
        self.state = [dict(FEATURES, content={'reaction': -2})]
        with self.assertRaises(EngineError) as e:
            self.inbox.react('$m', {'key': '\U0001F44D'})
        self.assertEqual(e.exception.message, "Telegram doesn't allow reactions in this chat")

    def test_the_view_gets_the_chats_rules(self):
        r = self.inbox.dispatch('GET', '/api/unified/messages/$m/reactions', {})
        self.assertEqual(r, {'reactions': True, 'allowed': LIMITED, 'custom': False, 'count': 1, 'limit': 1, 'network': 'Telegram'})
        self.state = []
        self.inbox._reaction_rules.clear()
        self.assertIsNone(self.inbox.dispatch('GET', '/api/unified/messages/$m/reactions', {})['allowed'])

    def test_an_unreadable_room_state_lets_reactions_through(self):

        def broken(path, method='GET', body=None, timeout=15):
            if method == 'GET':
                raise EngineError('matrix_unavailable', 'down', 502)
            self.calls.append((method, path, body))
            return {'event_id': '$x'}
        self.inbox.mx = broken
        self.inbox.react('$m', {'key': '\u26a1'})
        self.assertEqual(len(self.sent()), 1)


class ReactionCountTests(ReactTests):
    """Issue 781: several own reactions where the bridge's reaction_count allows them (Telegram Premium 3)."""

    def features(self, count):
        content = dict(FEATURES['content'], custom_emoji_reactions=True)
        content.pop('reaction_count')
        if count is not None:
            content['reaction_count'] = count
        self.state = [dict(FEATURES, content=content)]
        self.inbox.__dict__.pop('_reaction_rules', None)

    def mine(self):
        return [r['key'] for r in self.inbox.row('$m')['reactions'] if r['mine']]

    def redacted(self):
        return [c[1].split('/redact/')[1].split('/')[0] for c in self.calls if '/redact/' in c[1]]

    def test_premium_keeps_three_and_the_fourth_replaces_the_oldest(self):
        self.features(3)
        for key in ('\U0001F44D', '\u2764\ufe0f', '\U0001F525'):
            self.inbox.react('$m', {'key': key})
        self.assertEqual(sorted(self.mine()), sorted(['\U0001F44D', '\u2764\ufe0f', '\U0001F525']))
        self.assertEqual(self.redacted(), [])
        first = self.sent()[0]
        self.inbox.react('$m', {'key': '\U0001F602'})
        self.assertEqual(sorted(self.mine()), sorted(['\u2764\ufe0f', '\U0001F525', '\U0001F602']))
        self.assertEqual(len(self.redacted()), 1)  # only the oldest (the 👍)
        self.assertNotIn('\U0001F44D', self.mine())
        self.assertEqual(first[2]['m.relates_to']['key'], '\U0001F44D')
        # Tapping ❤️ again removes only ❤️.
        self.inbox.react('$m', {'key': '\u2764\ufe0f'})
        self.assertEqual(sorted(self.mine()), sorted(['\U0001F525', '\U0001F602']))
        self.assertEqual(len(self.redacted()), 2)
        self.assertEqual(len(self.sent()), 4)

    def test_one_or_missing_keeps_one_reaction(self):
        for count in (1, None, 0):
            with self.subTest(count=count):
                for row in self.inbox.row('$m')['reactions']:
                    if row['mine']:
                        self.inbox.react('$m', {'key': row['key']})
                self.features(count)
                self.inbox.react('$m', {'key': '\U0001F44D'})
                self.inbox.react('$m', {'key': '\U0001F525'})
                self.assertEqual(self.mine(), ['\U0001F525'])

    def test_one_per_person_networks_without_a_limit(self):
        for network in ('whatsapp', 'signal', 'instagram'):
            with self.subTest(network=network):
                ident = self.inbox.store.identity(network, '!' + network, network)
                self.inbox.rooms['!' + network] = {'network': network, 'kind': 'person', 'label': network, 'names': {}}
                eid = '$' + network
                self.inbox.ingest(ident, self.inbox.rooms['!' + network], {'event_id': eid, 'type': 'm.room.message', 'sender': '@x:messenger.internal',
                                                                           'origin_server_ts': 1000, 'content': {'msgtype': 'm.text', 'body': 'hi'}})
                self.state = []
                self.inbox.react(eid, {'key': '\U0001F44D'})
                self.inbox.react(eid, {'key': '\u2764\ufe0f'})
                self.assertEqual([r['key'] for r in self.inbox.row(eid)['reactions'] if r['mine']], ['\u2764\ufe0f'])
                self.assertEqual(self.inbox.dispatch('GET', '/api/unified/messages/%s/reactions' % eid, {})['limit'], 1)

    def test_networks_with_many_reactions_and_no_limit_keep_them_all(self):
        ident = self.inbox.store.identity('slack', '!slack', 'team')
        self.inbox.rooms['!slack'] = {'network': 'slack', 'kind': 'group', 'label': 'team', 'names': {}}
        self.inbox.ingest(ident, self.inbox.rooms['!slack'], {'event_id': '$s', 'type': 'm.room.message', 'sender': '@slack_1:messenger.internal',
                                                             'origin_server_ts': 1000, 'content': {'msgtype': 'm.text', 'body': 'ship it'}})
        self.state = []
        for key in ('\U0001F44D', '\u2764\ufe0f', '\U0001F525', '\U0001F680'):
            self.inbox.react('$s', {'key': key})
        self.assertEqual(len([r for r in self.inbox.row('$s')['reactions'] if r['mine']]), 4)
        self.assertEqual(self.redacted(), [])
        self.assertIsNone(self.inbox.dispatch('GET', '/api/unified/messages/$s/reactions', {})['limit'])

    def test_the_view_gets_the_limit(self):
        self.features(3)
        r = self.inbox.dispatch('GET', '/api/unified/messages/$m/reactions', {})
        self.assertEqual((r['count'], r['limit']), (3, 3))


if __name__ == '__main__':
    unittest.main()
