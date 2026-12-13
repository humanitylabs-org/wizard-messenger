"""Issue 762: a chat whose WhatsApp login is signed out never sends into its dead room.

One contact, two rooms (split portals): the old login's room (receiver 15550000, signed out: /whoami
BAD_CREDENTIALS) and the current login's room (receiver 15559999, CONNECTED). Same portal id in both m.bridge events.
"""
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
from urllib.parse import unquote

from engine import EngineError
from unified_setup import setup
from connector_setup import setup_connectors
from connector_inbox import ConnectorInbox
import signed_out_login
import unified

SERVER = 'messenger.internal'
BOT = '@whatsappbot:' + SERVER
PEER = '@whatsapp_lid-123:' + SERVER
OLD, NEW = '15550000', '15559999'
DEAD, LIVE = '!dead:' + SERVER, '!live:' + SERVER
NOT_LOGGED_IN = "You're not logged into WhatsApp. Relogin to continue using the bridge."


def state(receiver, portal='123@lid'):
    return [{'type': 'm.bridge', 'state_key': 'x', 'sender': BOT,
             'content': {'protocol': {'id': 'whatsapp'}, 'com.beeper.room_type': 'dm',
                         'channel': {'id': portal, 'displayname': 'Ana', 'fi.mau.receiver': receiver}}},
            {'type': 'm.room.member', 'state_key': PEER, 'content': {'membership': 'join', 'displayname': 'Ana'}},
            {'type': 'm.room.member', 'state_key': '@owner:' + SERVER, 'content': {'membership': 'join'}}]


class SignedOutLoginTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR'))
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        with patch.dict(os.environ, {'TELEGRAM_API_ID': '', 'TELEGRAM_API_HASH': ''}):
            setup(self.root)
        setup_connectors(self.root, ('whatsapp',))
        engine = Mock()
        engine.status.return_value = {'state': 'dormant'}
        self.inbox = inbox = ConnectorInbox(self.root, engine)
        self.addCleanup(inbox.close)
        self.addCleanup(inbox.store._conn.close)
        inbox.store.put('matrix_token', 'synthetic-read-token')
        self.rooms = {DEAD: state(OLD), LIVE: state(NEW)}
        self.sent, self.events = [], {}

        def mx(path, method='GET', body=None, timeout=15):
            room = unquote(path.split('/')[2]) if path.startswith('/rooms/') else ''
            if path.endswith('/state'):
                return self.rooms[room]
            if method == 'PUT' and '/send/' in path:
                self.sent.append((room, body))
                event_id = '$sent%d' % len(self.sent)
                self.events[event_id] = body
                return {'event_id': event_id}
            if '/event/' in path:
                return {'content': self.events[unquote(path.rsplit('/event/', 1)[1])]}
            return {}
        inbox.mx = mx
        self.whoami = [{'id': OLD, 'name': '+1 555 0000', 'state': {'state_event': 'BAD_CREDENTIALS'}},
                       {'id': NEW, 'name': '+1 555 9999', 'state': {'state_event': 'CONNECTED'}}]

    def learn(self):
        def request(network, path, *a, **k):
            if network != 'whatsapp':
                raise EngineError('connector_not_configured', 'x', 409)
            return {'logins': self.whoami}
        self.inbox.mine_checked = 0
        with patch.object(self.inbox.connectors, 'request', side_effect=request), \
                patch.object(self.inbox.connectors, 'config', return_value=('u', 't' * 20)):
            self.inbox.learn_me()

    def chats(self, *rooms):
        out = []
        for room in rooms:
            meta = self.inbox.room_meta(room, {})
            out.append(self.inbox.store.identity('whatsapp', room, meta['label'], meta['kind']))
        return out

    def send(self, person_id, text='hello', client_id='client-762-0001', **extra):
        return self.inbox.send(person_id, dict({'client_id': client_id, 'text': text}, **extra))

    def test_room_meta_keeps_portal_and_receiver_and_whoami_signed_out_logins(self):
        self.learn()
        meta = self.inbox.room_meta(DEAD, {})
        self.assertEqual((meta['portal'], meta['receiver']), ('123@lid', OLD))
        self.assertEqual(signed_out_login.logins(self.inbox.store), {'whatsapp': [OLD]})
        self.whoami[0]['state']['state_event'] = 'CONNECTED'  # signed in again: the room is live again
        self.learn()
        self.assertEqual(signed_out_login.logins(self.inbox.store), {})

    def test_dead_chat_is_filed_under_the_live_chat_and_sends_through_the_live_room(self):
        self.learn()
        dead, live = self.chats(DEAD, LIVE)
        self.assertNotEqual(dead['person_id'], live['person_id'])
        # A send before the chats are filed together still never goes to the dead room.
        self.send(dead['person_id'], client_id='client-762-0000')
        self.assertEqual(self.sent[-1][0], LIVE)
        self.assertEqual(signed_out_login.hide(self.inbox), 1)
        person = self.inbox.store.person(live['person_id'])
        self.assertEqual(sorted(i['address'] for i in person['identities']), sorted([DEAD, LIVE]))
        self.assertNotIn(dead['person_id'], [p['id'] for p in self.inbox.store.people('person')])
        # The owner picks the old channel on purpose: it still goes through the live room.
        out = self.send(live['person_id'], identity_id=dead['id'])
        self.assertEqual(self.sent[-1][0], LIVE)
        self.assertEqual(self.inbox.store.message(out['event_id'])['address'], LIVE)
        # The owner may split them again; that is never undone.
        self.inbox.store.unmerge(live['person_id'], dead['id'])
        self.assertEqual(signed_out_login.hide(self.inbox), 0)

    def test_without_a_live_room_the_composer_says_signed_out_and_sends_are_refused(self):
        self.learn()
        dead, = self.chats(DEAD)
        thread = self.inbox.timeline(dead['person_id'])
        ident = thread['person']['identities'][0] if 'person' in thread else thread['identities'][0]
        self.assertIs(ident['can_post'], False)
        self.assertEqual(ident['cant_post'], 'This WhatsApp account is signed out. Sign in to WhatsApp again to send here.')
        self.assertIs(ident['signed_out'], True)  # issue 774: the page links its line to WhatsApp's sign-in
        with self.assertRaises(EngineError) as raised:
            self.send(dead['person_id'])
        self.assertEqual((raised.exception.code, raised.exception.status), ('account_signed_out', 409))
        self.assertEqual(self.sent, [])

    def test_signed_in_rooms_change_nothing(self):
        self.whoami[0]['state']['state_event'] = 'CONNECTED'
        self.learn()
        dead, live = self.chats(DEAD, LIVE)
        self.send(dead['person_id'])
        self.assertEqual(self.sent[-1][0], DEAD)
        self.assertEqual(signed_out_login.hide(self.inbox), 0)

    def status(self, identity, target, state, **extra):
        meta = self.inbox.room_meta(identity['address'], {})
        self.inbox.ingest(identity, meta, {'event_id': '$mss-' + target[1:], 'type': unified.SEND_STATUS, 'sender': BOT,
                                           'origin_server_ts': int(time.time() * 1000),
                                           'content': dict({'m.relates_to': {'rel_type': 'm.reference', 'event_id': target}, 'status': state}, **extra)})

    def test_bridge_refusal_shows_its_reason_and_the_notice_keeps_it(self):
        dead, live = self.chats(DEAD, LIVE)
        out = self.send(dead['person_id'])  # nothing known yet about the old login: it goes to its own room
        self.assertEqual(self.sent[-1][0], DEAD)
        self.status(dead, out['event_id'], 'FAIL_RETRIABLE', reason='m.event_not_handled', message=NOT_LOGGED_IN)
        self.assertEqual(self.inbox.row(out['event_id'])['failed'], 'This WhatsApp account is signed out')
        self.inbox.ingest(dead, self.inbox.room_meta(DEAD, {}), {
            'event_id': '$notice', 'type': 'm.room.message', 'sender': BOT, 'origin_server_ts': int(time.time() * 1000),
            'content': {'msgtype': 'm.notice', 'body': 'not bridged', 'm.relates_to': {'m.in_reply_to': {'event_id': out['event_id']}}}})
        self.assertEqual(self.inbox.row(out['event_id'])['failed'], 'This WhatsApp account is signed out')
        other = self.send(live['person_id'], client_id='client-762-0002')
        self.status(live, other['event_id'], 'FAIL_PERMANENT', message='Recipient is not on WhatsApp.')
        self.assertEqual(self.inbox.row(other['event_id'])['failed'], 'WhatsApp did not accept it: Recipient is not on WhatsApp')

    def test_retry_of_a_message_that_failed_in_the_dead_room_goes_through_the_live_room(self):
        dead, live = self.chats(DEAD, LIVE)
        out = self.send(dead['person_id'])
        self.status(dead, out['event_id'], 'FAIL_RETRIABLE', message=NOT_LOGGED_IN)
        self.learn()
        again = self.inbox.retry_send(out['event_id'])
        self.assertEqual(self.sent[-1], (LIVE, {'msgtype': 'm.text', 'body': 'hello'}))
        self.assertEqual(self.inbox.store.message(again['event_id'])['address'], LIVE)
        self.assertEqual(again['replaced'], [out['event_id']])


if __name__ == '__main__':
    unittest.main()
