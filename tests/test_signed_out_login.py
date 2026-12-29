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
import connector_inbox
import send_again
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


class TwoLogins(unittest.TestCase):
    """A WhatsApp bridge with an old login and the current one, and a chat of each."""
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

    def status(self, identity, target, state, **extra):
        meta = self.inbox.room_meta(identity['address'], {})
        self.inbox.ingest(identity, meta, {'event_id': '$mss-' + target[1:], 'type': unified.SEND_STATUS, 'sender': BOT,
                                           'origin_server_ts': int(time.time() * 1000),
                                           'content': dict({'m.relates_to': {'rel_type': 'm.reference', 'event_id': target}, 'status': state}, **extra)})


class SignedOutLoginTests(TwoLogins):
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


NOT_YET = "You're not logged in (receiver login is not logged in)"  # bridgev2 while the account is still reconnecting


class EndedSignInTests(TwoLogins):
    """wizard-os issue 1930: an old WhatsApp sign-in (its linked device is gone) beside the linked one."""
    def setUp(self):
        super().setUp()
        self.posts, self.down = [], False
        self.whoami[0]['state'].update(error='wa-not-logged-in', message=NOT_LOGGED_IN)

        def request(network, path, method='GET', *a, **k):
            if network != 'whatsapp':
                raise EngineError('connector_not_configured', 'x', 409)
            if self.down:
                raise EngineError('upstream_unavailable', 'x', 502)
            if method == 'POST':
                self.posts.append(path)
                self.whoami = [l for l in self.whoami if path != '/logout/' + l['id']]
                return {}
            return {'logins': self.whoami}
        for p in (patch.object(self.inbox.connectors, 'request', side_effect=request),
                  patch.object(self.inbox.connectors, 'config', return_value=('u', 't' * 20)),
                  patch.object(self.inbox.send_again, 'start')):  # the tests call look() themselves
            p.start()
            self.addCleanup(p.stop)

    def learn(self):
        self.inbox.mine_checked = 0
        self.inbox.learn_me()

    def live(self, state):
        self.whoami[-1]['state'] = {'state_event': state}

    def shown(self):
        s = self.inbox.connectors.status('whatsapp')
        return s['state'], s.get('connection'), [l['id'] for l in s['logins']]

    def refused(self, client_id='client-1930-0001'):
        """A message to the live chat that the bridge refused because the account is not back yet."""
        chat, = self.chats(LIVE)
        out = self.send(chat['person_id'], client_id=client_id)
        self.status(chat, out['event_id'], 'FAIL_RETRIABLE', message=NOT_YET)
        return chat, out['event_id']

    def test_accounts_show_the_linked_sign_in(self):
        self.assertEqual(self.shown(), ('connected', 'connected', [NEW]))
        for state in ('TRANSIENT_DISCONNECT', 'CONNECTING', ''):
            self.live(state)
            self.assertEqual(self.shown(), ('degraded', 'reconnecting', [NEW]), state)
        self.live('BAD_CREDENTIALS')  # nothing is linked any more: that is what the owner must hear
        self.assertEqual(self.shown(), ('degraded', 'signin', [OLD, NEW]))

    def test_a_bridge_that_is_restarting_keeps_its_account(self):
        self.down = True
        self.assertEqual(self.shown(), ('unavailable', None, []))
        self.down = False
        self.shown()
        self.down = True
        self.assertEqual(self.shown(), ('degraded', 'reconnecting', [NEW]))
        self.inbox.connectors.linked.keep('whatsapp', [])  # Disconnect
        self.assertEqual(self.shown(), ('unavailable', None, []))

    def test_the_ended_sign_in_is_removed_once_the_other_works_and_its_chats_stay(self):
        dead, live = self.chats(DEAD, LIVE)
        self.live('CONNECTING')
        self.learn()
        self.assertEqual(self.posts, [])
        self.live('CONNECTED')
        self.learn()
        self.assertEqual(self.posts, ['/logout/' + OLD])
        self.learn()
        self.assertEqual(self.posts, ['/logout/' + OLD])
        self.assertEqual(signed_out_login.logins(self.inbox.store), {'whatsapp': [OLD]}, 'its chats still say signed out')
        self.assertEqual(self.inbox.store.identity('whatsapp', DEAD, 'Ana', 'dm')['id'], dead['id'])
        self.assertEqual(signed_out_login.check(self.inbox, dead, ask=False)['twin']['id'], live['id'])

    def test_a_sign_in_that_may_come_back_is_not_removed(self):
        self.whoami[0]['state']['error'] = 'wa-temporary-ban'
        self.learn()
        self.whoami[0]['state']['error'] = 'wa-logged-out'
        self.inbox.connectors.pending['whatsapp'] = (time.monotonic() + 60, ('a', 'b', 'c'), '')  # signing in again now
        self.learn()
        self.assertEqual(self.posts, [])
        self.inbox.connectors.pending.clear()
        self.learn()
        self.assertEqual(self.posts, ['/logout/' + OLD])

    def test_a_bridge_that_refuses_the_removal_is_asked_again(self):
        with patch.object(self.inbox, 'connectors', wraps=self.inbox.connectors) as connectors:
            connectors.request.side_effect = EngineError('owner_transport_failed', 'x', 502)
            connectors.signing_in.return_value = False
            self.inbox.remove_ended('whatsapp', self.whoami)
        self.learn()
        self.assertEqual(self.posts, ['/logout/' + OLD])

    def test_a_message_refused_while_reconnecting_is_sent_once_the_account_is_back(self):
        self.live('TRANSIENT_DISCONNECT')
        self.learn()
        chat, event = self.refused()
        self.assertEqual(self.inbox.row(event)['failed'], 'WhatsApp is reconnecting. This sends by itself once it is back')
        self.inbox.send_again.look()
        self.down = True
        self.inbox.send_again.look()
        self.down = False
        self.assertEqual(len(self.sent), 1)
        self.live('CONNECTED')
        self.inbox.send_again.look()
        self.assertEqual(self.sent[1:], [(LIVE, {'msgtype': 'm.text', 'body': 'hello'})])
        self.assertFalse(self.inbox.row('$sent2')['failed'])
        self.inbox.send_again.look()
        self.assertEqual((len(self.sent), self.inbox.send_again.waiting), (2, {}))

    def test_a_send_whose_answer_is_lost_goes_out_once_and_holds_nobody_up(self):
        self.live('CONNECTING')
        self.learn()
        chat, first = self.refused()
        chat, second = self.refused('client-1930-0002')
        self.live('CONNECTED')
        real, txns = self.inbox.mx, []

        def mx(path, method='GET', *a, **k):
            """Synapse takes the first message's send, but its answer is lost once."""
            if method == 'PUT' and '/send/' in path:
                txns.append(path.rsplit('/', 1)[1])
                if len(txns) == 1:
                    raise EngineError('owner_transport_failed', 'x', 504)
            return real(path, method, *a, **k)
        with patch.object(self.inbox, 'mx', side_effect=mx):
            self.inbox.send_again.look()
            self.assertEqual(list(self.inbox.send_again.waiting), [first])
            self.inbox.send_again.look()
        self.assertEqual(self.inbox.send_again.waiting, {})
        self.assertEqual(txns[2], txns[0], 'the same Matrix transaction, so Synapse posts it once')
        self.assertNotEqual(txns[1], txns[0])

    def test_a_waiting_message_of_a_network_with_no_account_left_says_signed_out(self):
        self.live('CONNECTING')
        self.learn()
        chat, event = self.refused()
        self.whoami = []
        self.inbox.send_again.look()
        self.assertEqual(self.inbox.row(event)['failed'], 'This WhatsApp account is signed out')

    def test_a_waiting_message_is_kept_over_a_restart_and_gives_up_in_the_end(self):
        self.live('CONNECTING')
        self.learn()
        chat, event = self.refused()
        again = send_again.SendAgain(self.inbox)
        self.assertEqual(list(again.waiting), [event])
        again.waiting[event]['at'] -= send_again.WINDOW + 1
        self.live('CONNECTED')
        again.look()
        self.assertEqual(self.inbox.row(event)['failed'], 'WhatsApp did not reconnect in time')
        self.assertEqual((len(self.sent), again.waiting), (1, {}))

    def test_a_waiting_message_of_an_account_that_got_signed_out_says_so(self):
        self.live('CONNECTING')
        self.learn()
        chat, event = self.refused()
        self.live('BAD_CREDENTIALS')
        self.inbox.send_again.look()
        self.assertEqual(self.inbox.row(event)['failed'], 'This WhatsApp account is signed out')
        self.assertEqual((len(self.sent), self.inbox.send_again.waiting), (1, {}))

    def test_a_message_the_owner_sent_again_or_deleted_is_not_sent_twice(self):
        self.live('CONNECTING')
        self.learn()
        chat, event = self.refused()
        self.inbox.retry_send(event)  # the owner's own Retry
        self.live('CONNECTED')
        self.inbox.send_again.waiting[event]['at'] -= send_again.UNSEEN + 1
        self.inbox.send_again.look()
        self.assertEqual((len(self.sent), self.inbox.send_again.waiting), (2, {}))

    def test_a_bridge_that_keeps_refusing_is_not_asked_for_ever(self):
        self.learn()
        chat, event = self.refused()
        for n in range(send_again.TRIES + 3):
            self.inbox.send_again.look()
            event = '$sent%d' % len(self.sent)
            if self.inbox.row(event)['failed']:
                break
            self.status(chat, event, 'FAIL_RETRIABLE', message=NOT_YET)
        self.assertEqual(len(self.sent), 1 + send_again.TRIES)
        self.assertEqual(self.inbox.row(event)['failed'], 'WhatsApp did not accept it')
        self.assertEqual(self.inbox.send_again.waiting, {})


class SignInAgainTests(unittest.TestCase):
    """Issue 773: signing in again to the SAME account keeps its login id, so /whoami turns CONNECTED for it. The
    old session was marked BAD_CREDENTIALS just before (beeper/line does that the moment LINE logs it out). Existing
    one-on-one and group chats must send straight away, not after learn_me's next 5-minute check."""
    LOGIN = {'line': 'u0f3a9c1', 'whatsapp': '15550000', 'telegram': '123456789'}

    def make(self, network):
        tmp = tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR'))
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        with patch.dict(os.environ, {'TELEGRAM_API_ID': '', 'TELEGRAM_API_HASH': ''}):
            setup(root)
        setup_connectors(root, () if network == 'telegram' else (network,))  # Telegram is not an optional connector
        engine = Mock()
        engine.status.return_value = {'state': 'dormant'}
        inbox = ConnectorInbox(root, engine)
        self.addCleanup(inbox.close)
        self.addCleanup(inbox.store._conn.close)
        inbox.store.put('matrix_token', 'synthetic-read-token')
        login, bot = self.LOGIN[network], '@%sbot:%s' % (network, SERVER)
        rooms = {'!dm:' + SERVER: ('Aiko', 'dm', 'peer1'), '!group:' + SERVER: ('Trip group', 'group', 'group1')}
        sent, whoami, asked = [], {'state': 'BAD_CREDENTIALS'}, []

        def room_state(room):
            name, kind, portal = rooms[room]
            members = [{'type': 'm.room.member', 'state_key': '@%s_%s:%s' % (network, p, SERVER),
                        'content': {'membership': 'join', 'displayname': p}} for p in (['p1'] if kind == 'dm' else ['p1', 'p2'])]
            return [{'type': 'm.bridge', 'state_key': 'x', 'sender': bot,
                     'content': {'protocol': {'id': network}, 'com.beeper.room_type': kind if kind == 'dm' else 'group',
                                 'channel': {'id': portal, 'displayname': name, 'fi.mau.receiver': login}}},
                    {'type': 'm.room.member', 'state_key': '@owner:' + SERVER, 'content': {'membership': 'join'}}] + members

        def mx(path, method='GET', body=None, timeout=15):
            room = unquote(path.split('/')[2]) if path.startswith('/rooms/') else ''
            if path.endswith('/state'):
                return room_state(room)
            if method == 'PUT' and '/send/' in path:
                sent.append(room)
                return {'event_id': '$sent%d' % len(sent)}
            return {}
        inbox.mx = mx

        def request(net, path, *a, **k):
            if net != network:
                raise EngineError('connector_not_configured', 'x', 409)
            asked.append(path)
            return {'logins': [{'id': login, 'name': 'Owner', 'state': {'state_event': whoami['state']}}]}
        patches = [patch.object(inbox.connectors, 'request', side_effect=request),
                   patch.object(inbox.connectors, 'config', return_value=('u', 't' * 20))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        chats = []
        for room in rooms:
            meta = inbox.room_meta(room, {})
            chats.append(inbox.store.identity(network, room, meta['label'], meta['kind']))
        return inbox, chats, sent, whoami, asked

    def composer(self, inbox, person_id):
        thread = inbox.timeline(person_id)
        ident = (thread['person'] if 'person' in thread else thread)['identities'][0]
        return ident['can_post'], ident.get('cant_post')

    def test_signing_in_again_to_the_same_account_sends_at_once(self):
        for network, label in (('line', 'LINE'), ('whatsapp', 'WhatsApp'), ('telegram', 'Telegram')):
            with self.subTest(network=network):
                inbox, (dm, group), sent, whoami, asked = self.make(network)
                inbox.learn_me()  # the box saw the old session signed out
                self.assertEqual(signed_out_login.logins(inbox.store), {network: [self.LOGIN[network]]})
                refusal = 'This %s account is signed out. Sign in to %s again to send here.' % (label, label)
                self.assertEqual(self.composer(inbox, dm['person_id']), (False, refusal))
                self.assertIs(inbox.timeline(dm['person_id'])['person']['identities'][0].get('signed_out'), True)
                with self.assertRaises(EngineError) as raised:
                    inbox.send(dm['person_id'], {'client_id': 'client-773-0000', 'text': 'hi'})
                self.assertEqual(raised.exception.code, 'account_signed_out')
                # Signed in again: the same login id is CONNECTED. learn_me would not ask again for 5 minutes.
                whoami['state'] = 'CONNECTED'
                inbox.connectors.signed_in(network)
                for chat, n in ((dm, 1), (group, 2)):
                    can_post, cant_post = self.composer(inbox, chat['person_id'])
                    self.assertIsNot(can_post, False)
                    self.assertIsNone(cant_post)
                    inbox.send(chat['person_id'], {'client_id': 'client-773-000%d' % n, 'text': 'hello'})
                    self.assertEqual(sent[-1], chat['address'])
                self.assertEqual(signed_out_login.logins(inbox.store), {})

    def test_still_signed_out_is_refused_and_the_bridge_is_not_asked_on_every_look(self):
        inbox, (dm, group), sent, whoami, asked = self.make('line')
        inbox.learn_me()
        before = len(asked)
        for _ in range(5):
            self.assertIs(self.composer(inbox, dm['person_id'])[0], False)
            with self.assertRaises(EngineError):
                inbox.send(group['person_id'], {'client_id': 'client-773-0100', 'text': 'hi'})
        self.assertEqual(len(asked) - before, 1, 'asked once within RECHECK seconds')
        self.assertEqual(sent, [])
        # Without a finished sign-in in Messages (signed in elsewhere), the next check after RECHECK still sees it.
        whoami['state'] = 'CONNECTED'
        stamps = inbox.__dict__['_signed_out_asked']
        stamps['line'] -= signed_out_login.RECHECK
        inbox.send(dm['person_id'], {'client_id': 'client-773-0101', 'text': 'hello'})
        self.assertEqual(sent, [dm['address']])

    def test_signed_in_elsewhere_is_seen_within_half_a_minute_and_open_chats_get_it_in_the_feed(self):
        inbox, (dm, group), sent, whoami, asked = self.make('line')
        inbox.learn_me()
        seq = inbox.store.seq
        whoami['state'] = 'CONNECTED'  # signed in again without Messages' sign-in (no signed_in call)
        inbox.learn_me()  # learn_me's own 5-minute pause: not asked yet
        self.assertEqual(signed_out_login.logins(inbox.store), {'line': [self.LOGIN['line']]})
        inbox.signed_out_checked['line'] -= connector_inbox.RECHECK_OUT
        inbox.learn_me()
        self.assertEqual(signed_out_login.logins(inbox.store), {})
        rows, touched = inbox.store.since(seq)
        self.assertEqual(touched, {dm['person_id'], group['person_id']}, 'both chats go out in the change feed')

    def test_an_unreachable_bridge_keeps_what_was_known(self):
        inbox, (dm, group), sent, whoami, asked = self.make('line')
        inbox.learn_me()
        with patch.object(inbox.connectors, 'request', side_effect=EngineError('bridge_unavailable', 'x', 502)):
            self.assertIs(self.composer(inbox, dm['person_id'])[0], False)


if __name__ == '__main__':
    unittest.main()
