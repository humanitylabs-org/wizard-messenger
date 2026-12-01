"""Issue 541: a message the bridge took but its network never did must not look sent.

The bridges answer each send with com.beeper.message_send_status (mautrix-go bridgev2 ToMSSEvent) once the box's
init turns message_status_events on; their error notice replies to the event it could not bridge (ToNoticeEvent).
"""
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock

import agent_tools
import connector_setup
import permissions
import unified
from unified import UnifiedInbox
from unified_setup import setup

BOT = '@instagrambot:messenger.internal'
OWNER = '@owner:messenger.internal'


def status(target, state, **extra):
    return dict({'m.relates_to': {'rel_type': 'm.reference', 'event_id': target}, 'status': state}, **extra)


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        data = Path(self.tmp.name)
        (data / 'instagram').mkdir()
        (data / 'instagram' / 'config.yaml').write_text(json.dumps({'matrix': {'message_status_events': True}}))
        self.inbox = UnifiedInbox(self.tmp.name, Mock())
        self.a = self.inbox.store.identity('instagram', '!ig', 'Emma')
        self.pid = self.a['person_id']
        self.inbox.matrix_token = lambda: 'x'
        self.inbox.rooms['!ig'] = {'network': 'instagram', 'kind': 'person', 'label': 'Emma', 'names': {}}
        self.sent = []

        def mx(path, method='GET', body=None, timeout=15):
            if method == 'PUT':
                self.sent.append((path, body))
                return {'event_id': '$sent%d' % len(self.sent)}
            if '/event/' in path:
                return {'content': {'msgtype': 'm.text', 'body': 'Arrived a bit early'}}
            return {}
        self.inbox.mx = mx

    def ingest(self, eid, content, etype='m.room.message', sender=BOT):
        self.inbox.ingest(self.a, self.inbox.rooms['!ig'], {'event_id': eid, 'type': etype, 'sender': sender,
                                                           'origin_server_ts': int(time.time() * 1000), 'content': content})

    def send(self, text='Arrived a bit early', client_id='client-541-0001'):
        return self.inbox.send(self.pid, {'client_id': client_id, 'text': text})

    def last(self):
        return next(p for p in self.inbox.store.people('person') if p['id'] == self.pid)['last']

    def test_box_init_turns_send_answers_on_for_every_bridge(self):
        root = Path(self.tmp.name) / 'box'
        setup(root)
        connector_setup.setup_connectors(root, [])
        for network in connector_setup.EXTRA_NETWORKS + ('telegram',):
            config = json.loads((root / network / 'config.yaml').read_text())
            self.assertIs(config['matrix']['message_status_events'], True, network)
            self.assertIs(config['matrix']['message_error_notices'], True, network)
        self.assertEqual(unified.confirming_networks(root), unified.MATRIX_NETWORKS)

    def test_sent_waits_for_the_network_then_shows_sent(self):
        out = self.send()
        self.assertTrue(out['message']['sending'])
        self.assertNotIn('failed', {k for k, v in out['message'].items() if v})
        self.assertTrue(self.last()['sending'])
        self.ingest('$mss', status(out['event_id'], 'SUCCESS'), etype=unified.SEND_STATUS)
        row = self.inbox.row(out['event_id'])
        self.assertFalse(row.get('sending'))
        self.assertIsNone(row['failed'])
        self.assertNotIn('sending', self.last())
        self.assertEqual(self.inbox.store.expire_unanswered(int(time.time() * 1000) + 10 ** 7), [])

    def test_bridge_refusal_marks_that_message_not_delivered(self):
        out = self.send()
        self.ingest('$mss', status(out['event_id'], 'FAIL', reason='M_FOREIGN', message='meta error 1357031'), etype=unified.SEND_STATUS)
        self.assertEqual(self.inbox.row(out['event_id'])['failed'], 'Instagram did not accept it')
        self.assertEqual(self.last()['failed'], 'Instagram did not accept it')

    def test_late_error_notice_still_lands_on_the_message_it_replies_to(self):
        old = self.send(client_id='client-541-0001')
        self.inbox.store.bump(old['event_id'], ',timestamp=?', (int(time.time() * 1000) - 10 * 60 * 1000,))
        newer = self.send(text='Testing', client_id='client-541-0002')
        self.ingest('$notice', {'msgtype': 'm.notice', 'body': '\u26a0\ufe0f Your message was not bridged: meta error 1357031',
                                'm.relates_to': {'m.in_reply_to': {'event_id': old['event_id']}}})
        self.assertEqual(self.inbox.row(old['event_id'])['failed'], 'Instagram did not accept it')
        self.assertIsNone(self.inbox.row(newer['event_id'])['failed'])  # not "the newest recent one"
        self.assertEqual([r['id'] for r in self.inbox.store.messages(self.pid, None, 10)], [old['event_id'], newer['event_id']])

    def test_notice_about_a_reaction_marks_no_message(self):
        out = self.send()
        self.ingest('$notice', {'msgtype': 'm.notice', 'body': '\u26a0\ufe0f Your reaction was not bridged: x',
                                'm.relates_to': {'m.in_reply_to': {'event_id': '$a-reaction'}}})
        self.assertIsNone(self.inbox.row(out['event_id'])['failed'])

    def test_no_answer_in_time_is_not_delivered_and_a_late_success_still_counts(self):
        out = self.send()
        self.assertEqual(self.inbox.store.expire_unanswered(int(time.time() * 1000) + 30000), [])
        self.assertEqual(self.inbox.store.expire_unanswered(int(time.time() * 1000) + unified.CONFIRM_TEXT_MS + 1000), [out['event_id']])
        self.assertEqual(self.inbox.row(out['event_id'])['failed'], 'no answer from Instagram')
        self.ingest('$mss', status(out['event_id'], 'SUCCESS'), etype=unified.SEND_STATUS)
        self.assertIsNone(self.inbox.row(out['event_id'])['failed'])

    def test_answer_before_the_row_is_stored_is_kept(self):
        self.ingest('$mss', status('$sent1', 'FAIL'), etype=unified.SEND_STATUS)
        out = self.send()
        self.assertEqual(out['event_id'], '$sent1')
        self.assertEqual(self.inbox.row('$sent1')['failed'], 'Instagram did not accept it')

    def test_network_without_send_answers_keeps_old_behaviour(self):
        tg = self.inbox.store.identity('telegram', '!tg', 'Tom')
        self.inbox.rooms['!tg'] = {'telegram': True, 'kind': 'person', 'label': 'Tom', 'names': {}}
        out = self.inbox.send(tg['person_id'], {'client_id': 'client-541-tg01', 'text': 'hi'})
        self.assertFalse(out['message'].get('sending'))
        self.assertEqual(self.inbox.store.expire_unanswered(int(time.time() * 1000) + 10 ** 7), [])

    def test_retry_sends_again_and_takes_the_failed_bubble_place(self):
        out = self.send()
        self.ingest('$mss', status(out['event_id'], 'FAIL'), etype=unified.SEND_STATUS)
        again = self.inbox.dispatch('POST', '/api/unified/messages/%s/retry' % out['event_id'], {})
        self.assertEqual(again['replaced'], [out['event_id']])
        path, body = self.sent[-1]
        self.assertIn('/send/m.room.message/client-541-0001.r', path)
        self.assertEqual(body['body'], 'Arrived a bit early')
        self.assertEqual(again['message']['client_id'], 'client-541-0001')  # the view swaps it in by client id
        self.assertTrue(again['message']['sending'])
        self.assertEqual([r['id'] for r in self.inbox.store.messages(self.pid, None, 10)], [again['event_id']])
        # The failed event never comes back from history.
        self.ingest(out['event_id'], {'msgtype': 'm.text', 'body': 'Arrived a bit early'}, sender=OWNER)
        self.assertEqual([r['id'] for r in self.inbox.store.messages(self.pid, None, 10)], [again['event_id']])
        with self.assertRaises(Exception):
            self.inbox.dispatch('POST', '/api/unified/messages/%s/retry' % again['event_id'], {})  # not failed: nothing to retry
        self.assertEqual(permissions.capability_for('POST', '/api/unified/messages/x/retry'), 'send')

    def test_agents_see_the_same_state(self):
        out = self.send()
        self.ingest('$mss', status(out['event_id'], 'FAIL'), etype=unified.SEND_STATUS)
        handler = Mock()
        handler.service.unified = self.inbox
        thread = agent_tools.read_thread(handler, None, {'chat_id': self.pid})
        self.assertEqual(thread['messages'][-1]['not_delivered'], 'Instagram did not accept it')
        chats = agent_tools.list_chats(handler, None, {})
        self.assertEqual(chats['chats'][0]['last']['not_delivered'], 'Instagram did not accept it')


if __name__ == '__main__':
    unittest.main()
