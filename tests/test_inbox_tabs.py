"""Your own tabs next to Unread (issue 807, approved, always on): kept on the box, owner session only."""
import unittest

import test_web as fixtures
from unified import UnifiedInbox
import inbox_tabs

TAB = {'id': 'wa1', 'name': 'WhatsApp · Unread', 'nets': ['whatsapp'], 'kind': 'unread', 'value': ''}


class InboxTabs(unittest.TestCase):
    setUp_base = fixtures.ViewBoundary.setUp
    tearDown = fixtures.ViewBoundary.tearDown
    request = fixtures.ViewBoundary.request
    session = fixtures.ViewBoundary.session
    owner_headers = fixtures.ViewBoundary.owner_headers

    def setUp(self):
        self.setUp_base()
        self.inbox = UnifiedInbox(self.temp.name, self.server.engine)
        self.server.unified = self.inbox
        self.owner = self.owner_headers()

    def test_saved_tabs_survive_a_new_inbox_and_keep_their_order(self):
        status, _, body = self.request('GET', '/api/unified/inbox-tabs', headers=self.owner)
        self.assertEqual((status, body['result']), (200, {'tabs': [], 'max': 3}))
        tabs = [TAB, {'id': 'w2', 'name': '  Work  ', 'nets': [], 'kind': 'label', 'value': 'Work'},
                {'id': 'm3', 'name': 'Medium', 'nets': ['signal', 'signal'], 'kind': 'priority', 'value': 'medium'}]
        status, _, body = self.request('POST', '/api/unified/inbox-tabs', {'tabs': tabs}, self.owner)
        self.assertEqual(status, 200, body)
        self.assertEqual([t['name'] for t in body['result']['tabs']], ['WhatsApp · Unread', 'Work', 'Medium'])
        self.assertEqual(body['result']['tabs'][2]['nets'], ['signal'])
        # Another device (a fresh read from the box's store) sees the same tabs.
        again = UnifiedInbox(self.temp.name, self.server.engine)
        self.assertEqual([t['id'] for t in inbox_tabs.tabs(again.store)], ['wa1', 'w2', 'm3'])

    def test_more_than_three_or_a_bad_tab_is_refused(self):
        four = [dict(TAB, id='t%d' % i) for i in range(4)]
        status, _, body = self.request('POST', '/api/unified/inbox-tabs', {'tabs': four}, self.owner)
        self.assertEqual(status, 409, body)
        for bad in ({'id': 'a', 'name': 'All', 'nets': [], 'kind': 'all', 'value': ''},
                    {'id': 'u', 'name': 'Unread', 'nets': [], 'kind': 'unread', 'value': ''},
                    {'id': 'p', 'name': 'P', 'nets': [], 'kind': 'priority', 'value': 'urgent'},
                    {'id': 'n', 'name': 'N', 'nets': ['Bad Net!'], 'kind': 'all', 'value': ''},
                    {'id': 'x y', 'name': 'X', 'nets': ['line'], 'kind': 'all', 'value': ''},
                    dict(TAB, name='   ')):
            status, _, body = self.request('POST', '/api/unified/inbox-tabs', {'tabs': [bad]}, self.owner)
            self.assertEqual(status, 400, (bad, body))
        status, _, body = self.request('POST', '/api/unified/inbox-tabs', {'tabs': [TAB, TAB]}, self.owner)
        self.assertEqual(status, 400, body)

    def test_no_agent_key_reads_or_writes_them(self):
        status, _, data = self.request('POST', '/api/view/agents', {'name': 'Oscar'}, self.owner)
        self.assertEqual(status, 200, data)
        ident = data['result']['agent']['id']
        self.request('POST', '/api/view/agents/' + ident, {'level': 'draft_and_send'}, self.owner)
        key = {'Authorization': 'Bearer ' + data['result']['key']}
        self.assertEqual(self.request('GET', '/api/unified/inbox-tabs', headers=key)[0], 403)
        self.assertEqual(self.request('POST', '/api/unified/inbox-tabs', {'tabs': [TAB]}, key)[0], 403)


if __name__ == '__main__':
    unittest.main()
