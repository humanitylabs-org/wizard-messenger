"""Issue 997: where a contact's read receipt goes, and what each account's row in Settings says about it.
Synthetic events only."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock

from bridge_health import BRIDGE_ERROR_LOG, BridgeHealth
from connector_inbox import ConnectorInbox
from engine import EngineError

OWNER = '@owner:messenger.internal'


def receipt(event_id, user, ts=1_700_000_000_000):
    return {'type': 'm.receipt', 'content': {event_id: {'m.read': {user: {'ts': ts}}}}}


class ReadReceipts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        engine = Mock()
        engine.status.return_value = {'state': 'locked'}
        self.inbox = ConnectorInbox(tmp.name, engine)
        self.addCleanup(lambda: self.inbox.store._conn and self.inbox.store._conn.close())
        self.store, self.inbox.owner = self.inbox.store, OWNER
        self.inbox.mx = Mock(side_effect=EngineError('offline', 'synthetic', 502))

    def chat(self, network, room, kind='person'):
        identity = self.store.identity(network, room, room.strip('!'), kind)
        self.store.add_message(room + '-mine', identity, OWNER, True, 'hi', 50)
        return identity

    def mark(self, identity):
        with self.store.db() as db:
            return db.execute('SELECT peer_read_ts FROM identity WHERE id=?', (identity['id'],)).fetchone()[0]

    def health(self, network):
        return self.inbox.peer_reads.health(network)

    def log(self, network, *entries):
        path = self.root / network / BRIDGE_ERROR_LOG
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a') as f:
            f.writelines(json.dumps(e) + '\n' for e in entries)

    def test_a_contacts_read_is_counted_and_the_owners_is_not(self):
        chat = self.chat('whatsapp', '!a')
        self.assertEqual(self.health('whatsapp'), {'sends': True, 'last': 0, 'unmatched': 0})
        self.inbox.ephemeral(chat, [receipt('!a-mine', OWNER)], live=True)
        self.assertEqual(self.health('whatsapp')['last'], 0)
        self.inbox.ephemeral(chat, [receipt('!a-mine', '@whatsapp_lid-1:messenger.internal')], live=True)
        self.assertEqual(self.health('whatsapp'), {'sends': True, 'last': 1_700_000_000, 'unmatched': 0})
        self.assertEqual(self.health('signal')['last'], 0)
        self.assertEqual(self.mark(chat), 50)

    def test_an_older_receipt_never_moves_the_time_back_and_one_without_a_time_is_now(self):
        chat = self.chat('signal', '!a')
        self.inbox.ephemeral(chat, [receipt('!a-mine', '@signal_1:messenger.internal')])
        self.inbox.ephemeral(chat, [receipt('!a-mine', '@signal_1:messenger.internal', 1_600_000_000_000)])
        self.assertEqual(self.health('signal')['last'], 1_700_000_000)
        self.inbox.ephemeral(chat, [{'type': 'm.receipt', 'content': {'!a-mine': {'m.read': {'@signal_1:messenger.internal': None}}}}])
        self.assertAlmostEqual(self.health('signal')['last'], time.time(), delta=5)

    def test_a_receipt_for_an_unknown_message_is_heard_but_matched_none(self):
        chat = self.chat('signal', '!a')
        self.inbox.ephemeral(chat, [receipt('$gone', '@signal_1:messenger.internal')], live=True)
        self.assertEqual(self.health('signal'), {'sends': True, 'last': 1_700_000_000, 'unmatched': 1})
        self.assertEqual(self.mark(chat), 0)

    def test_a_read_of_a_line_still_loading_marks_it_once_it_is_stored(self):
        chat = self.chat('telegram', '!a')
        self.inbox.mx = Mock(return_value={'origin_server_ts': 90})
        self.inbox.ephemeral(chat, [receipt('$later', '@telegram_1:messenger.internal')], live=True)
        self.store.add_message('$later', chat, OWNER, True, 'from history', 90)
        self.assertEqual(self.mark(chat), 90)

    def test_the_bridge_bot_counts_on_telegram_only(self):
        # A Telegram group of two has no room type, so Messenger keeps it as a person.
        group, pair = self.chat('telegram', '!group', 'group'), self.chat('telegram', '!pair')
        other = self.chat('whatsapp', '!wa', 'group')
        for chat, network in ((group, 'telegram'), (pair, 'telegram'), (other, 'whatsapp')):
            self.inbox.ephemeral(chat, [receipt(chat['address'] + '-mine', '@%sbot:messenger.internal' % network)], live=True)
        self.assertEqual([self.mark(c) for c in (group, pair, other)], [50, 50, 0])

    def homeserver(self, receipts):
        """A homeserver that holds these receipts already: only a sync from the start shows them."""
        asked = []

        def mx(path, *args, **kwargs):
            asked.append(path)
            if path.startswith('/sync?') and 'since=' not in path:
                return {'next_batch': 'n', 'rooms': {'join': {room: {'ephemeral': {'events': [event]}} for room, event in receipts.items()}}}
            if path.startswith('/sync?'):
                return {'next_batch': 'n'}
            if '/event/' in path:
                return {'origin_server_ts': 60}
            raise EngineError('offline', 'synthetic', 502)
        self.inbox.mx = Mock(side_effect=mx)
        self.inbox.room_meta = lambda room, data: {'network': 'telegram', 'label': room, 'kind': 'group' if 'group' in room else 'person'}
        return asked

    def test_an_update_reads_the_receipts_the_homeserver_already_holds_once(self):
        bot, bob = '@telegrambot:messenger.internal', '@telegram_1:messenger.internal'
        group, direct, skipped = self.chat('telegram', '!group', 'group'), self.chat('telegram', '!dm'), self.chat('telegram', '!edit')
        mine = self.chat('telegram', '!mine')
        unknown = self.chat('telegram', '!group2', 'group')
        asked = self.homeserver({'!group': receipt('!group-mine', bot), '!dm': receipt('!dm-mine', bob), '!edit': receipt('$edit', bob),
                                 '!mine': receipt('!mine-mine', OWNER), '!group2': receipt('$old', bob)})
        self.store.put('sync_token', 's')
        self.inbox.sync()
        self.assertEqual([self.mark(c) for c in (group, direct, skipped, mine, unknown)], [50, 50, 60, 0, 0])
        self.assertEqual(self.health('telegram')['unmatched'], 0)
        self.assertFalse([p for p in asked if 'group2' in p], 'no lookup for an old receipt in a group')
        self.inbox.sync()
        self.assertEqual(len([p for p in asked if p.startswith('/sync?') and 'since=' not in p]), 1)

    def test_a_failed_catch_up_is_tried_again_later(self):
        self.inbox.catch_up_reads()
        self.assertFalse(self.store.get('peer_reads_caught_up'))
        self.inbox.catch_up_reads()
        self.assertEqual(self.inbox.mx.call_count, 1, 'not on every sync')
        chat = self.chat('telegram', '!dm')
        self.homeserver({'!dm': receipt('!dm-mine', '@telegram_1:messenger.internal')})
        self.inbox.reads_retry_at = 0
        self.inbox.catch_up_reads()
        self.assertEqual(self.mark(chat), 50)

    def test_reads_from_before_the_count_still_say_when(self):
        chat = self.chat('telegram', '!a')
        self.store.touch_identity(chat['id'], peer_read_ts=1_690_000_000_000)
        self.assertEqual(self.health('telegram')['last'], 1_690_000_000)

    def test_networks_without_reads_say_so(self):
        for network in ('slack', 'dots'):
            self.assertFalse(self.health(network)['sends'])

    def test_receipts_the_bridge_dropped_are_counted_from_its_own_log(self):
        contact, me = {'user_id': '1'}, {'user_id': '2', 'is_from_me': True}
        self.log('telegram', {'level': 'warn', 'message': 'No target message found for read receipt', 'remote_sender': contact},
                 {'level': 'warn', 'message': 'No target message found for read receipt', 'remote_sender': me},
                 {'level': 'error', 'message': 'Failed to bridge read receipt', 'remote_sender': contact},
                 {'level': 'warn', 'message': 'No target message found for read receipt', 'remote_sender': contact, 'tg_event': 'start'},
                 {'level': 'warn', 'message': 'Something about a read receipt', 'remote_sender': contact},
                 {'level': 'warn', 'message': 'No target message found for read receipt'})
        self.assertEqual(self.health('telegram')['unmatched'], 2)
        self.assertEqual(self.health('telegram')['unmatched'], 2)  # read once, not again
        self.inbox.connectors.account_health.signed_in('telegram')
        self.assertEqual(self.health('telegram')['unmatched'], 0)

    def test_a_broken_log_line_is_skipped(self):
        path = self.root / 'line' / BRIDGE_ERROR_LOG
        path.parent.mkdir(parents=True)
        path.write_text('read receipt {\n["read receipt"]\n')
        self.assertEqual(BridgeHealth(self.root).lost_reads('line'), 0)

    def test_disconnecting_forgets_the_count(self):
        self.inbox.peer_reads.heard('signal', 1_700_000_000_000, True)
        self.inbox.peer_reads.forget('signal')
        self.inbox.peer_reads.forget('signal')
        self.assertEqual(self.health('signal')['last'], 0)

    def test_the_accounts_list_carries_it_for_a_signed_in_account_only(self):
        answer = {'logins': [{'id': '1', 'name': '+1', 'state': {'state_event': 'CONNECTED'}}]}
        self.inbox.connectors.config = Mock(return_value=('http://x', 't'))
        self.inbox.connectors.request = Mock(return_value=answer)
        self.assertEqual(self.inbox.connectors.status('whatsapp')['read_receipts'], {'sends': True, 'last': 0, 'unmatched': 0})
        answer['logins'] = []
        self.assertNotIn('read_receipts', self.inbox.connectors.status('whatsapp'))


if __name__ == '__main__':
    unittest.main()
