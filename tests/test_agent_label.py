"""Issue 877: messages an owner approves for his agent go out labelled as the agent's.

Wizard chats carry a checked agent field inside the owner-signed text; bridged chats get a "From <agent>" first line;
the shell's share sheet sends in the background through POST /api/agent-send; an agent's draft can be one it wants sent
as itself. Synthetic chats and accounts only: nothing leaves the process."""
import http.client
import json
import os
from pathlib import Path
import secrets
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import agent_label
import draft_watch
from drafts import Drafts
from engine import EngineError, timeline_row
from trusted_owner import HEADER, sign_request
from unified import UnifiedInbox

ME = 'a' * 64
BOB = 'b' * 64


def wire(m, author):
    return {'message_id': 'f' * 64, 'group_id': 'c' * 64, 'from': author, 'plaintext': m, 'direction': 'received'}


class Label(unittest.TestCase):
    def test_round_trip_shows_the_label_and_hides_the_older_clients_line(self):
        sent = agent_label.wizard_text('See you at 6', 'Archimedes', ME, 'James')
        self.assertTrue(sent.startswith("Archimedes (James's agent):\nSee you at 6"), 'older clients read the plain first line')
        self.assertNotIn('{', sent.split('\n', 1)[1].replace('See you at 6', ''), 'the field is invisible tag characters')
        text, agent = agent_label.read(sent, ME)
        self.assertEqual(text, 'See you at 6')
        self.assertEqual(agent, {'name': 'Archimedes', 'owner_name': 'James'})
        self.assertEqual(agent_label.label(agent), "Archimedes · James's agent")

    def test_a_field_naming_someone_else_than_the_signer_shows_no_label(self):
        forged = agent_label.wizard_text('Pay me', 'Archimedes', ME, 'James')
        text, agent = agent_label.read(forged, BOB)  # Bob's account signed it, the field names James's
        self.assertIsNone(agent)
        self.assertEqual(text, "Archimedes (James's agent):\nPay me", 'shown as written, the invisible field dropped')

    def test_typed_prefix_without_a_field_is_a_normal_message(self):
        typed = "Archimedes (James's agent):\nhello"
        self.assertEqual(agent_label.read(typed, BOB), (typed, None))

    def test_broken_field_is_dropped(self):
        broken = 'hi' + agent_label.START + '\U000E0041\U000E0042' + agent_label.END
        self.assertEqual(agent_label.read(broken, BOB), ('hi', None))

    def test_bridged_line(self):
        self.assertEqual(agent_label.bridged_text('On my way', 'Archimedes'), 'From Archimedes\n\nOn my way')

    def test_names_are_one_clean_line(self):
        self.assertEqual(agent_label.requested({'name': ' Archi\nmedes\u202e ', 'owner': 'James'}), {'name': 'Archi medes', 'owner': 'James'})
        self.assertIsNone(agent_label.requested(None))
        with self.assertRaises(ValueError):
            agent_label.requested({'name': '  '})

    def test_engine_rows_carry_the_checked_label(self):
        row = timeline_row(wire(agent_label.wizard_text('Hi', 'Archimedes', BOB, 'Bob'), BOB), ME)
        self.assertEqual((row['text'], row['agent']), ('Hi', {'name': 'Archimedes', 'owner_name': 'Bob', 'label': "Archimedes · Bob's agent"}))
        forged = timeline_row(wire(agent_label.wizard_text('Hi', 'Archimedes', ME, 'James'), BOB), ME)
        self.assertNotIn('agent', forged)


class Sending(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.engine = Mock()
        self.engine.identity.return_value = {'identity': {'account_id': ME, 'display_name': 'James'}}
        self.engine.send = Mock(side_effect=lambda group, p: {'message_ids': ['e' * 64], 'published': True})
        self.inbox = UnifiedInbox(self.tmp.name, self.engine)
        self.puts = []
        self.inbox.mx = Mock(side_effect=lambda path, method, content: (self.puts.append((path, content)), {'event_id': '$e%d' % len(self.puts)})[1])
        self.inbox.owner = '@owner:test'
        self.alice = self.inbox.store.identity('telegram', '!alice', 'Alice')['person_id']
        self.bob = self.inbox.store.identity('messenger', 'c' * 64, 'Bob')['person_id']
        self.drafts = Drafts(self.tmp.name)
        self.inbox.draft_agent = self.drafts.agent_of
        self.inbox.draft_close = self.drafts.close_sent

    def test_bridged_chat_gets_the_from_line_only(self):
        result = self.inbox.send(self.alice, {'client_id': 'w877bridge1', 'text': 'Running late',
                                              'as_agent': {'name': 'Archimedes', 'owner': 'James'}}, review=False)
        self.assertEqual(result['state'], 'sent')
        self.assertEqual(self.puts[0][1]['body'], 'From Archimedes\n\nRunning late')
        self.assertTrue(self.puts[0][0].endswith('/w877bridge1'), 'the request id is the transaction id')

    def test_wizard_chat_signs_the_field_and_labels_both_copies(self):
        result = self.inbox.send(self.bob, {'client_id': 'w877wizard1', 'text': 'See you at 6',
                                            'as_agent': {'name': 'Archimedes'}}, review=False)
        group, sent = self.engine.send.call_args[0]
        self.assertEqual(agent_label.read(sent['text'], ME), ('See you at 6', {'name': 'Archimedes', 'owner_name': 'James'}))
        self.assertEqual(result['message']['original'], 'See you at 6')
        self.assertEqual(result['message']['agent']['label'], "Archimedes · James's agent")
        again = self.inbox.send(self.bob, {'client_id': 'w877wizard1', 'text': 'See you at 6', 'as_agent': {'name': 'Archimedes'}})
        self.assertEqual((again['event_id'], self.engine.send.call_count), (result['event_id'], 1), 'a retry never sends twice')

    def test_incoming_labelled_message_is_marked_and_never_asks_for_a_reply(self):
        self.engine.messages.return_value = {'messages': [dict(timeline_row(wire(agent_label.wizard_text('Hi James', 'Hermes', BOB, 'Bob'), BOB), ME),
                                                                created_at=1_800_000_000_000)]}
        self.inbox.import_marmot({'id': self.inbox.store.person(self.bob)['identities'][0]['id'], 'address': 'c' * 64,
                                  'network': 'messenger', 'person_id': self.bob})
        rows = self.inbox.store.messages(self.bob, None, 10)
        self.assertEqual((rows[-1]['original'], rows[-1]['agent']['label']), ('Hi James', "Hermes · Bob's agent"))
        self.assertTrue(self.inbox.store.agent_last(self.bob))
        self.inbox.store.put(draft_watch.WATCH_KEY, json.dumps({'watched': {self.bob: 1}}))
        self.assertNotIn(self.bob, [p['id'] for p, *_ in draft_watch.needing(self.inbox, [])[0]])
        with self.inbox.store.db() as db:
            db.execute('DELETE FROM agent_message')
        self.assertIn(self.bob, [p['id'] for p, *_ in draft_watch.needing(self.inbox, [])[0]], 'the same chat unlabelled is listed')

    def test_agent_draft_sends_as_the_agent(self):
        agent = {'id': 'agent:archimedes', 'name': 'Archimedes'}
        d = self.drafts.dispatch('POST', [], {'person_id': self.alice, 'identity_id': 'x', 'text': 'Thanks!', 'as_agent': True},
                                 None, owner=False, actor=agent)['draft']
        self.assertEqual(d['as_agent'], {'name': 'Archimedes'})
        self.inbox.send(self.alice, {'client_id': 'w877draft01', 'text': 'Thanks!', 'close_draft': {'id': d['id'], 'revision': d['revision']}})
        self.assertEqual(self.puts[-1][1]['body'], 'From Archimedes\n\nThanks!')
        self.assertNotIn(d['id'], self.drafts.rows, 'sent: the draft is gone')

    def test_private_chat_strip_send_goes_out_as_the_agent_without_review(self):
        agent = {'id': 'agent:archimedes', 'name': 'Archimedes'}
        channel = self.inbox.store.person(self.bob)['identities'][0]['id']
        d = self.drafts.dispatch('POST', [], {'person_id': self.bob, 'identity_id': channel, 'text': 'On my way', 'as_agent': True},
                                 None, owner=False, actor=agent)['draft']
        with self.assertRaises(EngineError) as ctx:
            self.drafts.dispatch('POST', [d['id'], 'send'], {'revision': d['revision']}, self.inbox, owner=False, actor=agent, can_send=True)
        self.assertEqual(ctx.exception.code, 'owner_only')
        out = self.drafts.dispatch('POST', [d['id'], 'send'], {'revision': d['revision']}, self.inbox, owner=True)
        self.assertEqual(out['draft']['state'], 'sent')
        self.assertEqual(agent_label.read(self.engine.send.call_args[0][1]['text'], ME)[1]['name'], 'Archimedes')

    def test_as_agent_drafts_are_words_only_and_owner_edit_makes_them_his(self):
        agent = {'id': 'agent:archimedes', 'name': 'Archimedes'}
        d = self.drafts.dispatch('POST', [], {'person_id': self.alice, 'identity_id': 'x', 'text': 'Hi', 'as_agent': True},
                                 None, owner=False, actor=agent)['draft']
        with self.assertRaises(EngineError) as ctx:
            self.drafts.dispatch('PUT', [d['id'], 'attachments'], {}, None, owner=False, actor=agent, raw=b'x',
                                 query={'revision': [str(d['revision'])]})
        self.assertEqual(ctx.exception.code, 'agent_text_only')
        kept = self.drafts.dispatch('POST', [d['id']], {'revision': d['revision'], 'person_id': self.alice, 'identity_id': 'x', 'text': 'Hi there'},
                                    None, owner=False, actor=agent)['draft']
        self.assertEqual(kept['as_agent'], {'name': 'Archimedes'}, 'an update that does not say keeps it')
        mine = self.drafts.dispatch('POST', [d['id']], {'revision': kept['revision'], 'person_id': self.alice, 'identity_id': 'x', 'text': 'Hi from me'},
                                    None, owner=True)['draft']
        self.assertNotIn('as_agent', mine)
        with self.assertRaises(EngineError):
            self.drafts.dispatch('POST', [], {'person_id': self.alice, 'identity_id': 'x', 'text': 'Hi', 'as_agent': 'yes'},
                                 None, owner=False, actor=agent)


ORIGIN = 'https://wizard.example.com'
TOKEN = 'synthetic-machine-token-' + 'e' * 40
TARGET = '/api/agent-send'
WRITE = {'X-Wizard-Send': '1', 'Content-Type': 'application/json', 'Origin': ORIGIN}


class Route(unittest.TestCase):
    def setUp(self):
        from web import ViewServer
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name); data = root / 'data'; data.mkdir()
        self.proof = secrets.token_bytes(32)
        for name, key in [('proof', self.proof), ('wrap', secrets.token_bytes(32))]:
            (root / name).write_bytes(key); (root / name).chmod(0o600)
        env = {'MESSENGER_REMOTE_REQUIRED': '0', 'CONNECTORS_ENABLED': '0', 'UNIFIED_ENABLED': '0',
               'MESSENGER_REMOTE_AUTHORITY_URL': '', 'MESSENGER_TRUST_WIZARD_OWNER': '1',
               'MESSENGER_OWNER_PROOF_KEY_FILE': str(root / 'proof'), 'MESSENGER_OWNER_WRAP_KEY_FILE': str(root / 'wrap')}
        self.env = patch.dict(os.environ, env); self.env.start(); self.addCleanup(self.env.stop)
        engine = Mock(); engine.status.return_value = {'state': 'ready'}; engine.relays = []; engine.data = data
        self.server = ViewServer(('127.0.0.1', 0), engine, TOKEN, [ORIGIN])
        self.sent = []
        def send(person, payload, review=True):
            if person == 'locked-chat':
                raise EngineError('vault_locked', 'Unlock the dedicated messaging vault first', 423)
            self.sent.append((person, payload, review)); return {'state': 'sent', 'event_id': 'messenger:' + 'e' * 64}
        self.server.unified = Mock(send=Mock(side_effect=send))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True); self.thread.start()
        self.addCleanup(lambda: (self.server.shutdown(), self.server.server_close(), self.thread.join()))

    def call(self, body, headers=WRITE, proof=True):
        h = dict(headers)
        if proof: h[HEADER] = sign_request(self.proof, 'POST', TARGET)
        c = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        c.request('POST', TARGET, json.dumps(body), h)
        r = c.getresponse(); out = (r.status, json.loads(r.read() or b'null')); c.close()
        return out

    def test_owner_sends_in_the_background(self):
        status, out = self.call({'chat_id': 'p1', 'text': 'Hi', 'request_id': 'shell877req1', 'as_agent': {'name': 'Archimedes', 'owner': 'James'}})
        self.assertEqual((status, out['state'], out['message_id']), (200, 'sent', 'messenger:' + 'e' * 64))
        person, payload, review = self.sent[0]
        self.assertEqual((person, payload['client_id'], payload['as_agent']['name'], review), ('p1', 'shell877req1', 'Archimedes', False))

    def test_locked_answers_locked_and_sends_nothing(self):
        status, out = self.call({'chat_id': 'locked-chat', 'text': 'Hi', 'request_id': 'shell877req2'})
        self.assertEqual((status, out['state'], out['error']), (423, 'failed', 'locked'))
        self.assertEqual(self.sent, [])

    def test_agents_and_other_sites_are_refused(self):
        bearer = dict(WRITE, Authorization='Bearer ' + TOKEN)
        self.assertEqual(self.call({'chat_id': 'p1', 'text': 'x', 'request_id': 'shell877req3'}, bearer)[1]['error'], 'not_allowed')
        self.assertEqual(self.call({'chat_id': 'p1', 'text': 'x', 'request_id': 'shell877req3'}, dict(WRITE, **{'X-Wizard-Grant': 'g'}))[1]['error'], 'not_allowed')
        no_header = {k: v for k, v in WRITE.items() if k != 'X-Wizard-Send'}
        self.assertEqual(self.call({'chat_id': 'p1', 'text': 'x', 'request_id': 'shell877req3'}, no_header)[1]['error'], 'not_allowed')
        self.assertIn(self.call({'chat_id': 'p1', 'text': 'x', 'request_id': 'shell877req3'}, proof=False)[0], (401, 403))
        self.assertEqual(self.sent, [])


class MergedShareSend(unittest.TestCase):
    """Issue 889: the shell sheet's two calls against a real unified inbox, for a merged Wizard+Telegram contact."""
    AS = {'name': 'Archimedes', 'owner': 'James'}
    call = Route.call

    def setUp(self):
        Route.setUp(self)
        engine = self.server.engine
        engine.identity.return_value = {'identity': {'account_id': ME, 'display_name': 'James'}}
        engine.status.return_value = {'state': 'ready', 'account_configured': True}
        engine.send = Mock(side_effect=lambda group, p: {'message_ids': ['e' * 64], 'published': True})
        inbox = UnifiedInbox(self.temp.name, engine)
        self.puts = []
        inbox.mx = Mock(side_effect=lambda path, method, content: (self.puts.append((path, content)), {'event_id': '$e%d' % len(self.puts)})[1])
        inbox.owner = '@owner:test'
        tg = inbox.store.identity('telegram', '!miguel', 'Miguel')
        wz = inbox.store.identity('messenger', 'c' * 64, 'Miguel')
        inbox.store.merge(wz['person_id'], tg['person_id'])
        self.person, self.tg, self.wz, self.inbox = wz['person_id'], tg['id'], wz['id'], inbox
        self.server.unified = inbox

    def wizard_sends(self): return self.server.engine.send.call_count

    def test_preview_sends_nothing_and_shows_the_wizard_words(self):
        status, out = self.call({'chat_id': self.person, 'text': ' See you at 7. ', 'preview': True, 'as_agent': self.AS})
        self.assertEqual((status, out['state'], out['text'], out['network'], out['network_label'], out['channel_id']),
                         (200, 'preview', 'See you at 7.', 'messenger', 'Wizard', self.wz))
        self.assertEqual((self.wizard_sends(), self.puts), (0, []), 'a preview never sends')
        status, out = self.call({'chat_id': self.person, 'text': 'See you at 7.', 'request_id': 'ws889wizard1', 'as_agent': self.AS})
        self.assertEqual((status, out['state']), (200, 'sent'))
        wire = self.server.engine.send.call_args[0][1]['text']
        self.assertEqual(agent_label.read(wire, ME), ('See you at 7.', {'name': 'Archimedes', 'owner_name': 'James'}))
        self.assertNotIn('From Archimedes', wire)
        self.assertEqual((self.wizard_sends(), self.puts), (1, []), 'exactly one message, on Wizard')

    def test_replying_on_telegram_previews_and_sends_the_from_line(self):
        self.inbox.store.update(self.person, {'preferred_identity': self.tg})
        status, out = self.call({'chat_id': self.person, 'text': 'See you at 7.', 'preview': True, 'as_agent': self.AS})
        self.assertEqual((status, out['text'], out['network'], out['network_label']), (200, 'From Archimedes\n\nSee you at 7.', 'telegram', 'Telegram'))
        self.assertEqual((self.wizard_sends(), self.puts), (0, []))
        status, out = self.call({'chat_id': self.person, 'text': 'See you at 7.', 'request_id': 'ws889telegram', 'as_agent': self.AS})
        self.assertEqual((status, out['state'], [p[1]['body'] for p in self.puts], self.wizard_sends()), (200, 'sent', ['From Archimedes\n\nSee you at 7.'], 0))

    def test_channel_id_decides_the_preview(self):
        out = self.call({'chat_id': self.person, 'text': 'Hi', 'preview': True, 'as_agent': self.AS, 'channel_id': self.tg})[1]
        self.assertEqual((out['text'], out['network']), ('From Archimedes\n\nHi', 'telegram'))
        out = self.call({'chat_id': self.person, 'text': 'Hi', 'preview': True, 'channel_id': self.tg})[1]
        self.assertEqual(out['text'], 'Hi', "the owner's own words get no From line")
        self.assertEqual((self.wizard_sends(), self.puts), (0, []))

    def test_send_without_request_id_is_refused(self):
        for body in ({'chat_id': self.person, 'text': 'Hi', 'as_agent': self.AS}, {'chat_id': self.person, 'text': 'Hi', 'request_id': ''},
                     {'chat_id': self.person, 'text': 'Hi', 'preview': False}):
            status, out = self.call(body)
            self.assertEqual((status, out['state'], out['error']), (400, 'failed', 'invalid'), body)
        self.assertEqual((self.wizard_sends(), self.puts), (0, []))


if __name__ == '__main__':
    unittest.main()
