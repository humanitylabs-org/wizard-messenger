"""Report spam & block from the chat menu (issue 511, switch spam-block).

A recorded homeserver stands in for each chat's bridge: the command line the box sends into the one-to-one room is
answered like mautrix-go v0.32's `block-user [--report-spam]` / `unblock-user` (bridgev2/commands/managechat.go):
a ✅ reaction from the bridge bot on the command when done, a notice ("Failed to block user: ...") when refused.
No real account is contacted.
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

import test_web as fixtures
import spam_block
from engine import EngineError
from switches import SwitchStore
from unified import UnifiedInbox

D = ':messenger.internal'


class Bridges:
    """The homeserver as the box sees it: room state (com.beeper.room_features), sends, and /messages pages."""

    def __init__(self):
        self.sent = []
        self.timeline = {}
        self.features = {}
        self.refuse = {}   # room -> notice body the bridge answers with
        self.silent = set()
        self.n = 0

    def __call__(self, path, method='GET', body=None, timeout=15):
        room = path.split('/')[2].replace('%21', '!').replace('%3A', ':')
        if path.endswith('/state') and method == 'GET':
            f = self.features.get(room)
            return [{'type': 'com.beeper.room_features', 'state_key': '', 'content': f}] if f is not None else []
        if '/send/m.room.message/' in path and method == 'PUT':
            self.n += 1
            eid = '$cmd%d' % self.n
            self.sent.append((room, body['body']))
            network = body['body'].split(' ')[0].lstrip('!')
            network = {'tg': 'telegram', 'wa': 'whatsapp', 'ig': 'instagram', 'fb': 'facebook'}.get(network, network)
            bot = '@' + network + 'bot' + D
            page = self.timeline.setdefault(room, [])
            page.insert(0, {'event_id': eid, 'type': 'm.room.message', 'sender': '@owner' + D, 'content': body})
            if room in self.silent:
                pass
            elif room in self.refuse:
                page.insert(0, {'event_id': '$n%d' % self.n, 'type': 'm.room.message', 'sender': bot,
                                'content': {'msgtype': 'm.notice', 'body': self.refuse[room]}})
            else:
                page.insert(0, {'event_id': '$r%d' % self.n, 'type': 'm.reaction', 'sender': bot,
                                'content': {'m.relates_to': {'rel_type': 'm.annotation', 'event_id': eid, 'key': '✅\ufe0f'}}})
            return {'event_id': eid}
        if '/messages' in path and method == 'GET':
            return {'chunk': list(self.timeline.get(room, []))}
        raise EngineError('unexpected', path, 500)


DM = {'block_user': True}
DM_REPORT = {'block_user': True, 'report_spam': True}


class Base(unittest.TestCase):
    def make(self, data):
        self.inbox = UnifiedInbox(data, Mock())
        self.inbox.switches = SwitchStore()
        self.inbox.switches.set('spam-block', True)
        self.hs = Bridges()
        self.inbox.mx = self.hs
        self.inbox.matrix_token = lambda: 'x'
        self.spam = self.chat('telegram', '!spam', 'Crypto Deals', DM_REPORT)
        self.sig = self.chat('signal', '!sig', 'Unknown Sig', DM_REPORT)
        self.wa = self.chat('whatsapp', '!wa', 'Fern Ito', DM)
        self.line = self.chat('line', '!line', 'Ann Lee', None)
        self.group = self.inbox.store.identity('telegram', '!grp' + D, 'Team', 'group')['person_id']
        for room, pid in (('!spam', self.spam), ('!grp', self.group)):
            self.message(room, '$m-' + room, 'hello', 1000)

    def chat(self, network, room, name, features):
        ident = self.inbox.store.identity(network, room + D, name, 'person')
        self.hs.features[room + D] = features
        self.message(room, '$first-' + room, 'hi from ' + name, 500)
        return ident['person_id']

    def message(self, room, eid, body, ts, sender=None):
        with self.inbox.store.db() as db:
            ident = dict(db.execute('SELECT * FROM identity WHERE address=?', (room + D,)).fetchone())
        network = ident['network']
        self.inbox.ingest(ident, {'kind': ident['kind'], 'label': ident['label'], 'names': {}},
                          {'event_id': eid, 'type': 'm.room.message', 'sender': sender or '@' + network + '_1' + D,
                           'origin_server_ts': ts, 'content': {'msgtype': 'm.text', 'body': body}})

    def listed(self):
        return [p['id'] for p in self.inbox.store.people('person')]

    def go(self, method, path, body=None):
        return self.inbox.dispatch(method, '/api/unified/' + path, body or {})


class Pure(unittest.TestCase):
    def test_offer_per_network(self):
        self.assertEqual(spam_block.offer(['telegram']), {'label': 'Report spam & block', 'report': True})
        self.assertEqual(spam_block.offer(['signal']), {'label': 'Report spam & block', 'report': True})
        for n in ('whatsapp', 'instagram', 'facebook'):
            self.assertEqual(spam_block.offer([n]), {'label': 'Block & delete', 'report': False})
        self.assertEqual(spam_block.offer(['telegram', 'whatsapp']), {'label': 'Block & delete', 'report': False})
        for none in ([], ['line'], ['telegram', 'line'], ['private'], ['slack']):
            self.assertIsNone(spam_block.offer(none))

    def test_commands_and_replies(self):
        self.assertEqual(spam_block.command('telegram', True, True), '!tg block-user --report-spam')
        self.assertEqual(spam_block.command('whatsapp', True, False), '!wa block-user')
        self.assertEqual(spam_block.command('signal', False, False), '!signal unblock-user')
        for line in ('!tg block-user --report-spam', '!wa block-user', '!ig unblock-user', '!fb block-user '):
            self.assertTrue(spam_block.is_command(line), line)
        for line in ('block-user', '!tg block-user now', 'please !tg block-user', '!tg help', None):
            self.assertFalse(spam_block.is_command(line), line)
        self.assertTrue(spam_block.is_reply('Failed to block user: FLOOD_WAIT (42)'))
        self.assertTrue(spam_block.is_reply("You're not logged in"))
        self.assertTrue(spam_block.is_reply('That command can only be ran in portal rooms.'))
        self.assertFalse(spam_block.is_reply('Your message was not bridged: x'))
        self.assertEqual(spam_block.bridge_error('Failed to block user: failed to report spam: PEER_ID_INVALID'),
                         'failed to report spam: PEER_ID_INVALID')

    def test_prefixes_come_from_the_bridge_templates(self):
        self.assertEqual(spam_block.PREFIX, {'telegram': '!tg', 'signal': '!signal', 'whatsapp': '!wa',
                                             'instagram': '!ig', 'facebook': '!fb'})


class Block(Base):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.make(self.tmp.name)

    def test_report_and_block_on_telegram_hides_the_chat_and_reads_it(self):
        self.assertIn(self.spam, self.listed())
        unread = self.inbox.store.unread_total()
        result = self.go('POST', 'people/%s/block' % self.spam, {'report': True})
        self.assertEqual(result, {'person_id': self.spam, 'blocked': True, 'reported': True, 'networks': ['telegram']})
        self.assertEqual(self.hs.sent, [('!spam' + D, '!tg block-user --report-spam')])
        self.assertNotIn(self.spam, self.listed())
        self.assertEqual(self.inbox.store.unread_total(), unread - 1)  # its old lines stop counting
        listing = self.go('GET', 'blocked')['blocked']
        self.assertEqual([(b['person_id'], b['name'], b['networks'], b['reported']) for b in listing],
                         [(self.spam, 'Crypto Deals', ['telegram'], True)])

    def test_block_only_where_the_network_takes_no_report(self):
        self.go('POST', 'people/%s/block' % self.wa, {'report': True})
        self.assertEqual(self.hs.sent, [('!wa' + D, '!wa block-user')])
        self.go('POST', 'people/%s/block' % self.sig, {})
        self.assertEqual(self.hs.sent[-1], ('!sig' + D, '!signal block-user --report-spam'))
        self.assertEqual(set(self.listed()) & {self.wa, self.sig}, set())

    def test_the_bridges_own_refusal_is_shown_and_nothing_is_hidden(self):
        self.hs.refuse['!sig' + D] = 'Failed to block user: no received messages with server GUIDs available to report'
        with self.assertRaises(EngineError) as caught:
            self.go('POST', 'people/%s/block' % self.sig, {})
        self.assertEqual(caught.exception.code, 'block_refused')
        self.assertEqual(caught.exception.message,
                         'Signal did not block them: no received messages with server GUIDs available to report')
        self.assertIn(self.sig, self.listed())
        self.assertEqual(self.go('GET', 'blocked')['blocked'], [])

    def test_no_answer_is_said_plainly(self):
        self.hs.silent.add('!wa' + D)
        with self.assertRaises(EngineError) as caught:
            spam_block.block(self.inbox, self.wa, {}, wait=0.2)
        self.assertIn('no answer from the bridge', caught.exception.message)
        self.assertIn(self.wa, self.listed())

    def test_groups_and_networks_that_cannot_block_are_refused(self):
        for pid in (self.group, self.line):
            with self.assertRaises(EngineError) as caught:
                self.go('POST', 'people/%s/block' % pid, {})
            self.assertEqual(caught.exception.code, 'block_unsupported')
        # The bridge says this chat can't block (Telegram's Saved Messages, a note-to-self): nothing is sent.
        self.hs.features['!wa' + D] = {'reaction': 1}
        with self.assertRaises(EngineError):
            self.go('POST', 'people/%s/block' % self.wa, {})
        self.assertEqual(self.hs.sent, [])

    def test_a_room_without_a_report_feature_blocks_without_reporting(self):
        self.hs.features['!spam' + D] = DM
        self.assertFalse(self.go('POST', 'people/%s/block' % self.spam, {})['reported'])
        self.assertEqual(self.hs.sent, [('!spam' + D, '!tg block-user')])

    def test_unblock_brings_the_chat_back_with_its_history(self):
        self.go('POST', 'people/%s/block' % self.spam, {})
        self.assertEqual(self.go('POST', 'people/%s/unblock' % self.spam, {}), {'person_id': self.spam, 'blocked': False})
        self.assertEqual(self.hs.sent[-1], ('!spam' + D, '!tg unblock-user'))
        self.assertIn(self.spam, self.listed())
        timeline = self.inbox.timeline(self.spam, None, 50)
        self.assertEqual([m['original'] for m in timeline['messages']], ['hi from Crypto Deals', 'hello'])
        self.assertEqual(self.go('GET', 'blocked')['blocked'], [])
        with self.assertRaises(EngineError):
            self.go('POST', 'people/%s/unblock' % self.spam, {})

    def test_the_command_and_the_bridge_answer_never_become_chat_lines(self):
        self.go('POST', 'people/%s/block' % self.wa, {})
        ident = self.inbox.store.person(self.wa)['identities'][0]
        meta = {'kind': 'person', 'label': 'Fern Ito', 'names': {}}
        self.message('!wa', '$mine', 'real message', 2000, sender='@owner' + D)
        for event in reversed(self.hs.timeline['!wa' + D]):
            self.inbox.ingest(ident, meta, dict(event, origin_server_ts=2100))
        # A refusal notice arriving later (another device, a restart) is not a send failure either.
        self.inbox._spam_block['pending'].clear()
        self.inbox.ingest(ident, meta, {'event_id': '$late', 'type': 'm.room.message', 'sender': '@whatsappbot' + D,
                                        'origin_server_ts': 2200, 'content': {'msgtype': 'm.notice', 'body': 'Failed to block user: timeout'}})
        self.inbox.switches.set('spam-block', False)
        rows = self.inbox.timeline(self.wa, None, 50)['messages']
        self.assertEqual([(m['original'], m.get('failed')) for m in rows],
                         [('hi from Fern Ito', None), ('real message', None)])

    def test_with_the_switch_off_nothing_is_offered_and_every_chat_shows(self):
        self.go('POST', 'people/%s/block' % self.spam, {})
        self.inbox.switches.set('spam-block', False)
        self.assertIn(self.spam, self.listed())
        for method, path in (('GET', 'blocked'), ('POST', 'people/%s/block' % self.wa), ('POST', 'people/%s/unblock' % self.spam)):
            with self.assertRaises(EngineError) as caught:
                self.go(method, path)
            self.assertEqual(caught.exception.status, 404)
        self.assertEqual(len(self.hs.sent), 1)

    def test_a_merged_person_hides_only_the_blocked_chat(self):
        tg = self.chat('telegram', '!tg2', 'Fern TG', DM_REPORT)
        self.inbox.store.merge(self.wa, tg)
        self.assertEqual(spam_block.offer(['whatsapp', 'telegram'])['label'], 'Block & delete')
        self.go('POST', 'people/%s/block' % self.wa, {})
        self.assertEqual(sorted(r for r, _ in self.hs.sent), ['!tg2' + D, '!wa' + D])
        self.assertNotIn(self.wa, self.listed())


class OwnerOnly(unittest.TestCase):
    setUp_base = fixtures.ViewBoundary.setUp
    tearDown = fixtures.ViewBoundary.tearDown
    request = fixtures.ViewBoundary.request
    session = fixtures.ViewBoundary.session
    owner_headers = fixtures.ViewBoundary.owner_headers

    def setUp(self):
        self.setUp_base()
        self.inbox = UnifiedInbox(self.temp.name, self.server.engine)
        self.server.unified = self.inbox
        self.inbox.switches = SwitchStore()
        self.inbox.switches.set('spam-block', True)
        self.hs = Bridges()
        self.inbox.mx = self.hs
        ident = self.inbox.store.identity('telegram', '!spam' + D, 'Crypto Deals', 'person')
        self.hs.features['!spam' + D] = DM_REPORT
        self.pid = ident['person_id']
        self.owner = self.owner_headers()
        status, _, data = self.request('POST', '/api/view/agents', {'name': 'Helper'}, self.owner)
        agent = data['result']['agent']['id']
        self.key = {'Authorization': 'Bearer ' + data['result']['key']}
        self.request('POST', '/api/view/agents/' + agent, {'level': 'draft_and_send'}, self.owner)

    def test_the_owner_blocks_and_no_agent_can(self):
        for method, path in (('POST', '/api/unified/people/%s/block' % self.pid), ('POST', '/api/unified/people/%s/unblock' % self.pid),
                             ('GET', '/api/unified/blocked')):
            status, _, data = self.request(method, path, {}, self.key)
            self.assertIn(status, (401, 403), data)
        self.assertEqual(self.hs.sent, [])
        status, _, data = self.request('POST', '/api/unified/people/%s/block' % self.pid, {'report': True}, self.owner)
        self.assertEqual(status, 200, data)
        self.assertEqual(self.hs.sent, [('!spam' + D, '!tg block-user --report-spam')])
        status, _, data = self.request('GET', '/api/unified/blocked', None, self.owner)
        self.assertEqual(status, 200, data)
        self.assertEqual(data['result']['blocked'][0]['person_id'], self.pid)

    def test_no_mcp_tool_blocks(self):
        import agent_tools
        from types import SimpleNamespace
        names = json.dumps(agent_tools.listed(SimpleNamespace(service=SimpleNamespace(unified=self.inbox))))
        self.assertIn('messenger_', names)
        self.assertNotIn('block', names)


if __name__ == '__main__':
    unittest.main()
