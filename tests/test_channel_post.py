"""Issue 757: a room the owner may not post in (a Telegram channel he only follows, or one whose levels the bridge got
wrong) is known as such, says so, asks the bridge to re-read it, and a refused send is a refusal (403), not a 502."""
import tempfile
import unittest
from unittest.mock import Mock, call, patch

import test_web as fixtures
import unified
from engine import EngineError
from unified import UnifiedInbox, can_post

OWNER = '@owner:messenger.internal'


def state(levels):
    return [{'type': 'm.bridge', 'state_key': 'x', 'sender': '@telegrambot:messenger.internal',
             'content': {'protocol': {'id': 'telegram'}, 'channel': {'id': '1', 'displayname': 'Wingman Connect'}, 'com.beeper.room_type.v2': 'group'}},
            {'type': 'm.room.power_levels', 'state_key': '', 'content': levels}]


class ChannelPost(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.inbox = UnifiedInbox(self.temp.name, fixtures.FakeEngine())
        self.inbox.owner = OWNER

    def tearDown(self):
        self.temp.cleanup()

    def test_can_post_reads_the_power_levels(self):
        channel = {'events_default': 42, 'users': {'@telegram_channel-1:messenger.internal': 75}}
        self.assertFalse(can_post(channel, OWNER))
        self.assertTrue(can_post({**channel, 'users': {OWNER: 95}}, OWNER))
        self.assertTrue(can_post({'events_default': 0}, OWNER))
        self.assertFalse(can_post({'events_default': 0, 'events': {'m.room.message': 50}, 'users': {OWNER: 10}}, OWNER))
        self.assertTrue(can_post({'events_default': 42, 'users_default': 50}, OWNER))
        self.assertIsNone(can_post(None, OWNER))

    def test_a_read_only_channel_is_marked_and_the_bridge_asked_once(self):
        self.inbox.mx = Mock(return_value=state({'events_default': 42, 'users': {}}))
        self.inbox.room_meta('!chan', {})
        ident = self.inbox.store.identity('telegram', '!chan', 'Wingman Connect', 'group')
        self.inbox.provision = Mock(return_value={})
        with patch('threading.Thread', side_effect=lambda target, daemon: Mock(start=target)):
            first = self.inbox.timeline(ident['person_id'])['person']['identities']
            self.inbox.timeline(ident['person_id'])  # within the hour: not asked again
        self.assertEqual([i['can_post'] for i in first], [False])
        self.assertEqual(self.inbox.provision.call_args_list, [call('/wizard/resync/%21chan', 'POST', {})])
        # The bridge raised the owner's level: the new power_levels event refreshes the room.
        self.inbox.mx = Mock(return_value=state({'events_default': 42, 'users': {OWNER: 95}}))
        self.inbox.room_meta('!chan', {'timeline': {'events': [{'type': 'm.room.power_levels', 'state_key': ''}]}})
        self.assertEqual([i['can_post'] for i in self.inbox.timeline(ident['person_id'])['person']['identities']], [True])

    def test_a_room_cached_before_issue_757_is_read_again_once(self):
        self.inbox.mx = Mock(return_value=state({'events_default': 42}))
        self.inbox.rooms['!old'] = {'network': 'telegram', 'telegram': True, 'kind': 'group', 'label': 'Old'}
        self.assertFalse(self.inbox.room_meta('!old', {'timeline': {'events': [{'type': 'm.room.message'}]}})['can_post'])
        self.inbox.mx.reset_mock()
        self.inbox.room_meta('!old', {'timeline': {'events': [{'type': 'm.room.message'}]}})
        self.inbox.mx.assert_not_called()

    def test_a_send_the_homeserver_refuses_is_a_403(self):
        self.inbox.matrix_token = lambda: 'staged'
        self.inbox.rooms['!chan'] = {'network': 'telegram', 'can_post': False}
        with patch('unified.http', side_effect=EngineError('upstream_rejected', 'Upstream rejected the request (M_FORBIDDEN)', 502)):
            with self.assertRaises(EngineError) as refused:
                self.inbox.mx('/rooms/%21chan/send/m.room.message/w1', 'PUT', {'body': 'hi'})
            with self.assertRaises(EngineError) as other:  # refused for another reason (left, banned): plain words
                self.inbox.mx('/rooms/%21group/send/m.room.message/w2', 'PUT', {'body': 'hi'})
            with self.assertRaises(EngineError) as read:
                self.inbox.mx('/rooms/%21chan/messages', 'GET')
        self.assertEqual((refused.exception.code, refused.exception.status, refused.exception.message),
                         ('send_not_allowed', 403, unified.CANT_POST))
        self.assertEqual((other.exception.code, other.exception.status, other.exception.message),
                         ('send_not_allowed', 403, unified.NOT_ALLOWED))
        self.assertEqual((read.exception.code, read.exception.status), ('upstream_rejected', 502))


if __name__ == '__main__':
    unittest.main()
