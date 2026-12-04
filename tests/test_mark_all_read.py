"""Issue 585 (switch mark-all-read): POST /api/unified/read-all clears every unread chat and group at once.

Synthetic chats only: no real contacts, nothing leaves the process."""
import tempfile
import time
import unittest
from unittest.mock import Mock

import permissions
from engine import EngineError
from unified import UnifiedInbox


def now_ms(offset=0):
    return int(time.time() * 1000) + offset


class MarkAllRead(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        engine = Mock(); engine.status.return_value = {'state': 'ready'}
        self.inbox = UnifiedInbox(self.tmp.name, engine)
        self.inbox.matrix_token = lambda: 'x'
        self.inbox.mx = Mock(return_value={})
        self.addCleanup(lambda: self.inbox.store._conn and self.inbox.store._conn.close())
        self.changes = []
        self.inbox.store.on_change = lambda: self.changes.append(1)

    def chat(self, address, name, kind='person', network='telegram'):
        ident = self.inbox.store.identity(network, address, name, kind)
        self.inbox.rooms[address] = {network: True, 'kind': kind, 'label': name, 'names': {}}
        return ident

    def stage(self):
        t = now_ms()
        store = self.inbox.store
        amy, bob, team, cora = (self.chat('!amy', 'Amy'), self.chat('!bob', 'Bob', network='whatsapp'),
                                self.chat('!team', 'Team', 'group'), self.chat('!cora', 'Cora'))
        store.add_message('$a1', amy, 'Amy', False, 'hi', t - 3000)
        store.add_message('$a2', amy, 'Amy', False, 'again', t - 2500)
        store.add_message('$b1', bob, 'Bob', False, 'hello', t - 2000)
        store.add_message('$t1', team, 'Carol', False, 'news', t - 1000)
        store.add_message('$c1', cora, 'Cora', False, 'old', t - 5000)
        store.add_message('$c2', cora, 'me', True, 'answered', t - 4000)
        self.inbox.dispatch('POST', '/api/unified/people/%s/read' % cora['person_id'], {'timestamp': t - 4000})
        self.inbox.mx.reset_mock()
        return t, (amy, bob, team, cora)

    def switch(self, on):
        self.inbox.switches.set('mark-all-read', on)

    def receipts(self, n):
        for _ in range(50):
            if self.inbox.mx.call_count >= n:
                break
            time.sleep(0.02)
        return sorted(c.args[0] for c in self.inbox.mx.call_args_list)

    def test_off_changes_nothing(self):
        t, _ = self.stage()
        with self.assertRaises(EngineError) as e:
            self.inbox.dispatch('POST', '/api/unified/read-all', {'timestamp': t})
        self.assertEqual((e.exception.code, e.exception.status), ('feature_off', 404))
        self.assertEqual(self.inbox.store.unread_total(), 3)
        self.assertEqual(self.inbox.mx.call_count, 0)

    def test_every_unread_chat_and_group_is_read_with_receipts(self):
        t, (amy, bob, team, cora) = self.stage()
        self.switch(True)
        self.assertEqual(self.inbox.store.unread_total(), 3)
        before = len(self.changes)
        result = self.inbox.dispatch('POST', '/api/unified/read-all', {'timestamp': t})
        self.assertEqual(result, {'ok': True, 'chats': 3})
        self.assertEqual(self.inbox.store.unread_total(), 0)
        self.assertEqual(len(self.changes), before + 1)  # one feed change for all of them
        people = {p['id']: p for p in self.inbox.store.people('person')}
        self.assertEqual(people[amy['person_id']]['unread'], 0)
        self.assertEqual(people[bob['person_id']]['unread'], 0)
        self.assertEqual(self.inbox.store.people('group')[0]['unread'], 0)
        # Read receipts go to each network, for the newest incoming message, as per-chat Mark as read sends them.
        sent = self.receipts(3)
        self.assertEqual(len(sent), 3)
        self.assertTrue(any(p.endswith('/receipt/m.read/%24a2') for p in sent), sent)
        self.assertTrue(any(p.endswith('/receipt/m.read/%24b1') for p in sent), sent)
        self.assertTrue(any(p.endswith('/receipt/m.read/%24t1') for p in sent), sent)
        # Nothing left: a second tap marks nothing and sends nothing.
        self.inbox.mx.reset_mock()
        self.assertEqual(self.inbox.dispatch('POST', '/api/unified/read-all', {'timestamp': t}), {'ok': True, 'chats': 0})
        time.sleep(0.1)
        self.assertEqual(self.inbox.mx.call_count, 0)

    def test_a_message_after_the_tap_stays_unread(self):
        t, (amy, *_rest) = self.stage()
        self.switch(True)
        self.inbox.store.add_message('$a3', amy, 'Amy', False, 'later', t + 60000)
        self.inbox.dispatch('POST', '/api/unified/read-all', {'timestamp': t})
        people = {p['id']: p for p in self.inbox.store.people('person')}
        self.assertEqual(people[amy['person_id']]['unread'], 1)
        self.assertEqual(self.inbox.store.unread_total(), 1)

    def test_bad_position_is_refused(self):
        self.stage()
        self.switch(True)
        for body in ({}, {'timestamp': 'now'}, {'timestamp': -1}, {'timestamp': True}):
            with self.assertRaises(EngineError) as e:
                self.inbox.dispatch('POST', '/api/unified/read-all', body)
            self.assertEqual(e.exception.code, 'invalid_input')
        self.assertEqual(self.inbox.store.unread_total(), 3)

    def test_owner_only(self):
        # No agent capability maps to it: an agent key can never mark everything read.
        self.assertIsNone(permissions.capability_for('POST', '/api/unified/read-all'))
        self.assertEqual(permissions.route_shape('/api/unified/read-all'), '/api/unified/read-all')


if __name__ == '__main__':
    unittest.main()
