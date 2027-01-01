"""Issue 990: share suggestions count who the owner forwards and shares to, and an agent's reply sends as the agent."""
import time
import unittest

import agent_label
import test_agent_label as routes
import test_forward
import unified
from engine import EngineError
from forward import use_key
from permissions import capability_for
from unified import PeopleStore

AS = {'name': 'Archimedes'}


class Counting(unittest.TestCase):
    setUp = test_forward.ForwardTests.setUp
    forward = test_forward.ForwardTests.forward

    def used(self, who):
        rows = [p for rows in self.inbox.dispatch('GET', '/api/unified/directory', {}).values() for p in rows]
        return next(p for p in rows if p['id'] == who['person_id']).get('used', [])

    def test_a_forward_counts_once_per_chat(self):
        for _ in range(2):  # the same tap again
            self.forward([{'ids': ['$t1']}, {'ids': ['$al']}], [self.carol['person_id'], self.group['person_id'], self.bob['person_id']])
        self.assertEqual([len(self.used(w)) for w in (self.carol, self.group, self.bob, self.alice)], [1, 1, 1, 0])
        self.forward([{'ids': ['$t1']}], [self.carol['person_id']], client_id='fwd-test-0002')
        self.assertEqual(len(self.used(self.carol)), 2)

    def test_a_forward_that_sent_nothing_does_not_count(self):
        self.forward([{'ids': ['$v1']}], [self.bob['person_id']])  # Wizard chats take no voice notes
        self.assertEqual(self.used(self.bob), [])

    def test_open_views_get_the_new_count(self):
        self.inbox.store.add_message('$c1', self.carol, '@c', False, 'Hi', 5000)
        before = self.inbox.store.seq
        self.inbox.dispatch('POST', '/api/unified/people/%s/shared' % self.carol['person_id'], {'client_id': 'placed-0001'})
        changed = self.inbox.updates(before, 0)['people']
        self.assertEqual([(p['id'], len(p['used'])) for p in changed], [(self.carol['person_id'], 1)])
        with self.assertRaises(EngineError):
            self.inbox.dispatch('POST', '/api/unified/people/%s/shared' % self.carol['person_id'], {})

    def test_earlier_forwards_are_counted_at_the_first_start(self):
        store, now = self.inbox.store, int(time.time() * 1000)
        old = now - (unified.SHARE_USE_DAYS + 1) * 86400000
        for n, at in enumerate((now - 5000, now - 4000, old)):
            for step in range(2):  # two messages in one forward
                store.add_message('$f%d%d' % (n, step), self.carol, '@me', True, 'x', at + step, client_id=use_key('earlier%d' % n, 'p') + '-%03d' % step)
                store.mark_forwarded(['$f%d%d' % (n, step)], 'Forwarded')
        for _ in range(2):
            again = PeopleStore(store.path)
            self.assertEqual(next(p for p in again.people() if p['id'] == self.carol['person_id'])['used'], [now - 4000, now - 5000])

    def test_the_count_follows_a_merge_keeps_twelve_and_goes_with_the_chat(self):
        store = self.inbox.store
        for n in range(14):
            store.share_used(self.carol['id'], 'share%04d' % n)
        store.merge(self.alice['person_id'], self.carol['person_id'])
        self.assertEqual(len(self.used(self.alice)), unified.SHARE_USE_KEEP)
        store.forget('whatsapp', '!carol')
        self.assertEqual(self.used(self.alice), [])

    def test_agents_have_no_route(self):
        for action in ('shared', 'agent-send'):
            self.assertIsNone(capability_for('POST', '/api/unified/people/p1/' + action))


class AgentShare(unittest.TestCase):
    setUp, call, wizard_sends = routes.MergedShareSend.setUp, routes.Route.call, routes.MergedShareSend.wizard_sends

    def share(self, **body):
        return self.inbox.dispatch('POST', '/api/unified/people/%s/agent-send' % self.person, dict({'text': 'hello', 'as_agent': AS}, **body))

    def times(self):
        return next(p for p in self.inbox.store.people() if p['id'] == self.person).get('used', [])

    def test_messengers_own_sheet_previews_then_sends_as_the_agent_once(self):
        shown = self.share(preview=True)
        self.assertEqual((shown['text'], shown['network_label']), ('hello', 'Wizard'))
        self.assertEqual(self.wizard_sends(), 0)
        for _ in range(2):
            self.share(client_id='view990send1')
        self.assertEqual((self.wizard_sends(), self.puts, len(self.times())), (1, [], 1))
        wire = self.server.engine.send.call_args[0][1]['text']
        self.assertEqual(agent_label.read(wire, routes.ME), ('hello', {'name': 'Archimedes', 'owner_name': 'James'}))
        with self.assertRaises(EngineError):
            self.share(client_id='view990send2', as_agent=None)
        self.assertEqual(self.wizard_sends(), 1)

    def test_wizards_share_sheet_counts_too(self):
        for _ in range(2):
            self.call({'chat_id': self.person, 'text': 'hello', 'request_id': 'shell990send', 'as_agent': AS})
        self.assertEqual(len(self.times()), 1)


if __name__ == '__main__':
    unittest.main()
