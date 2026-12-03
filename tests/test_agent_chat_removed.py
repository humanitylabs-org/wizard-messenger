"""Issue 571: the Agent and Reports chats are removed from Messenger completely.

An upgraded box drops what they stored (kv `agent_chat`, the agents' wake subscriptions in `agent_chat_wake`, and the
photo and voice files in <data>/unified/agent-chat/) once, and touches nothing else: human chats, drafts, settings
and other kv values stay. The owner route and the agent tools are gone.
"""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import agent_tools
from engine import EngineError
from unified import UnifiedInbox


class AgentChatRemoved(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = Path(self.temp.name)

    def inbox(self):
        inbox = UnifiedInbox(str(self.data), Mock())
        self.addCleanup(inbox.close)
        return inbox

    def kv_keys(self, inbox):
        with sqlite3.connect(inbox.store.path) as db:
            return {k for (k,) in db.execute('SELECT key FROM kv')}

    def test_an_upgrade_drops_the_agent_chat_data_and_nothing_else(self):
        first = self.inbox()
        anna = first.store.identity('telegram', '!anna:messenger.internal', 'Anna')
        first.store.add_message('$m1', anna, '@anna', False, 'Hi there', 1_700_000_000_000)
        first.store.put('draft_watch', json.dumps({'chats': [anna['person_id']]}))
        first.store.put('agent_chat', json.dumps({'seq': 2, 'entries': [{'id': 'n1', 'kind': 'note', 'text': 'Call the plumber'}]}))
        first.store.put('agent_chat_wake', json.dumps({'subs': {'wizard-main': {'url': 'http://x/', 'secret': 's' * 20}}}))
        media = first.root / 'agent-chat'
        media.mkdir()
        (media / ('ab' * 16)).write_bytes(b'photo')
        keep = first.root / 'keep.txt'
        keep.write_text('mine')
        first.close()

        again = self.inbox()
        self.assertFalse({'agent_chat', 'agent_chat_wake'} & self.kv_keys(again))
        self.assertIn('draft_watch', self.kv_keys(again))
        self.assertFalse(media.exists())
        self.assertEqual(keep.read_text(), 'mine')
        self.assertEqual(json.loads(again.store.get('draft_watch')), {'chats': [anna['person_id']]})
        with sqlite3.connect(again.store.path) as db:
            self.assertEqual(db.execute('SELECT original FROM message').fetchall(), [('Hi there',)])
        self.assertEqual(again.store.person(anna['person_id'])['display_name'], 'Anna')

    def test_a_fresh_box_starts_without_it(self):
        inbox = self.inbox()
        self.assertNotIn('agent_chat', self.kv_keys(inbox))
        self.assertFalse((inbox.root / 'agent-chat').exists())

    def test_the_owner_route_is_gone(self):
        inbox = self.inbox()
        for method, path in (('GET', '/api/unified/agent-chat'), ('POST', '/api/unified/agent-chat/note'),
                             ('POST', '/api/unified/agent-chat/sweep')):
            with self.assertRaises(EngineError) as caught:
                inbox.dispatch(method, path, {'text': 'x'})
            self.assertEqual(caught.exception.status, 404, path)
        self.assertNotIn('agent_chat', self.kv_keys(inbox))

    def test_agents_see_no_agent_chat_tools(self):
        handler = Mock()
        names = {t['name'] for t in agent_tools.listed(handler)}
        gone = {'messenger_agent_chat_inbox', 'messenger_agent_chat_ack', 'messenger_agent_chat_post',
                'messenger_agent_chat_done', 'messenger_agent_chat_attachment', 'messenger_agent_chat_wake_me'}
        self.assertFalse(gone & names)
        self.assertFalse(gone & set(agent_tools.BODIES))
        self.assertFalse(gone & set(agent_tools.ROUTES))
        self.assertNotIn('agent_chat', json.dumps(agent_tools.TOOLS))


if __name__ == '__main__':
    unittest.main()
