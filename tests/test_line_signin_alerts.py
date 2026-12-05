"""LINE needs a fresh sign-in: one notification, and locked messages lead to the sign-in (issue 637, bug fix, no switch).

A real UnifiedInbox ingests beeper/line's "[Unable to decrypt LINE message.]" notices the way the bridge posts them,
with the real phone notifier sending to a recorder; the LINE account's state comes from a stand-in Connectors whose
status() answers like connectors.py does for the bridge's BAD_CREDENTIALS / line-e2ee-key-missing state.
"""
import json
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import phone_notify
import signin_alerts
from unified import LINE_LOCKED, UnifiedInbox, unavailable_label, unavailable_media

BASE = 'https://box.example.ts.net/messenger/'
AIKO = '@line_u1:messenger.internal'
SIGNIN = {'network': 'line', 'label': 'LINE', 'state': 'degraded', 'connection': 'signin',
          'message': "LINE can't unlock new messages: its encryption keys on this box are out of date."}
CONNECTED = {'network': 'line', 'label': 'LINE', 'state': 'connected', 'connection': 'connected'}


class FakeConnectors:
    def __init__(self, status):
        self.now = status
        self.asked = 0

    def config(self, network):
        if network != 'line':
            raise RuntimeError('connector_not_configured')
        return {}

    def status(self, network):
        self.asked += 1
        return dict(self.now)


class LineSignin(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        engine = Mock()
        engine.status.return_value = {'state': 'locked'}
        self.inbox = UnifiedInbox(self.tmp.name, engine)
        self.addCleanup(self.inbox.stop.set)
        self.g = self.inbox.store.identity('line', '!g', 'Trip group', 'group')
        self.inbox.rooms['!g'] = {'line': True, 'kind': 'group', 'label': 'Trip group', 'names': {AIKO: 'Aiko'}}
        self.sent = []
        self.clock = 0.0
        self.inbox.phone_notifier = phone_notify.Notifier(self.inbox, send=lambda args: self.sent.append(args) or True,
                                                          clock=lambda: self.clock)
        self.inbox.store.put(phone_notify.KV_BASE, BASE)
        self.n = 0

    def notice(self, body=LINE_LOCKED):
        self.n += 1
        self.clock += 61  # past the per-chat quiet window: each would notify on its own
        event = {'event_id': '$u%d' % self.n, 'type': 'm.room.message', 'sender': AIKO,
                 'origin_server_ts': int(time.time() * 1000), 'content': {'msgtype': 'm.notice', 'body': body}}
        self.inbox.ingest(self.g, self.inbox.rooms['!g'], event, live=True)
        return event['event_id']

    def settle(self):
        time.sleep(0.3)
        return list(self.sent)

    def test_the_notice_is_a_locked_message_not_the_bridge_sentence(self):
        self.assertEqual(unavailable_media(LINE_LOCKED), ('locked', ''))
        self.assertEqual(unavailable_label('locked'), "🔒 LINE couldn't unlock this message")
        eid = self.notice()
        row = next(r for r in self.inbox.timeline(self.g['person_id'])['messages'] if r['id'] == eid)
        self.assertEqual((row.get('unavailable'), row.get('original'), row.get('network')), ('locked', '', 'line'))
        self.assertEqual(self.inbox.store.people('group')[0]['last'].get('unavailable'), 'locked')

    def test_failed_messages_never_notify_one_by_one(self):
        with patch.object(signin_alerts, 'check_soon') as soon:
            for _ in range(4):
                self.notice()
            self.assertEqual(self.settle(), [])
            self.assertEqual(soon.call_count, 4)  # each one asks for a look at LINE's state (one thread per burst)
        self.notice('おはよう')  # an ordinary LINE message still notifies
        self.assertEqual([a['message'] for a in self.settle()], ['Aiko: おはよう'])

    def test_one_notification_when_line_needs_a_sign_in_until_it_works_again(self):
        self.inbox.connectors = FakeConnectors(SIGNIN)
        first = signin_alerts.check(self.inbox, now=100)
        self.assertEqual(len(first), 1)
        args = self.settle()
        self.assertEqual(args, [{'title': 'LINE needs you to sign in again', 'priority': 'high', 'app': 'messenger',
                                 'message': "New LINE messages can't be unlocked until you sign in to LINE again. Tap to sign in.",
                                 'link': BASE + '#signin=line'}])
        # Every minute after, and after a restart (the store remembers), nothing more.
        for at in (160, 220):
            self.assertEqual(signin_alerts.check(self.inbox, now=at), [])
        again = UnifiedInbox.__new__(UnifiedInbox)
        again.store, again.connectors = self.inbox.store, self.inbox.connectors
        self.assertEqual(signin_alerts.check(again, post=self.fail, now=300), [])
        self.assertEqual(json.loads(self.inbox.store.get(signin_alerts.KV)), {'line': 100})
        # LINE works again: forgotten, so losing the keys again notifies again.
        self.inbox.connectors.now = CONNECTED
        self.assertEqual(signin_alerts.check(self.inbox, now=400), [])
        self.assertEqual(self.inbox.store.get(signin_alerts.KV), '')
        self.inbox.connectors.now = SIGNIN
        self.assertEqual(len(signin_alerts.check(self.inbox, now=500)), 1)
        self.assertEqual(len(self.settle()), 2)

    def test_a_locked_message_brings_the_notification_without_waiting_for_the_minute(self):
        self.inbox.connectors = FakeConnectors(SIGNIN)
        for _ in range(3):
            self.notice()
        until = time.time() + 8
        while not self.sent and time.time() < until:
            time.sleep(0.05)
        got = self.settle()
        self.assertEqual([a['title'] for a in got], ['LINE needs you to sign in again'])

    def test_no_line_account_or_no_bridge_answer_posts_nothing(self):
        self.assertEqual(signin_alerts.check(self.inbox), [])  # no connectors at all
        broken = FakeConnectors(SIGNIN)
        broken.status = Mock(side_effect=RuntimeError('bridge down'))
        self.inbox.connectors = broken
        self.assertEqual(signin_alerts.check(self.inbox), [])
        self.assertEqual(self.settle(), [])

    def test_the_link_only_takes_a_known_open_target(self):
        self.assertEqual(phone_notify.arguments({'title': 't', 'message': 'm', 'priority': 'high', 'home': True,
                                                 'open': 'signin=line'}, BASE)['link'], BASE + '#signin=line')
        self.assertEqual(phone_notify.arguments({'title': 't', 'message': 'm', 'priority': 'high', 'home': True,
                                                 'open': 'signin=line&x=<b>'}, BASE)['link'], BASE)


if __name__ == '__main__':
    unittest.main()
