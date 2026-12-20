"""Issue 521 (switch forward-to-chat): forward messages to other people and chats, from the box's own copies."""
import json
import tempfile
import unittest
from unittest.mock import Mock

from engine import EngineError
from unified import UnifiedInbox

GHOST = '@telegram_9:messenger.internal'


class ForwardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.engine = Mock()
        self.engine.status.return_value = {'state': 'locked'}
        self.engine.send.side_effect = lambda group, payload: {'message_ids': ['%064x' % (self.engine.send.call_count + 7)], 'published': True}
        self.inbox = UnifiedInbox(self.tmp.name, self.engine)
        self.inbox.matrix_token = lambda: 'x'
        self.calls = []

        def mx(path, method='GET', body=None, timeout=15):
            self.calls.append((method, path, body))
            return {'event_id': '$s%d' % len(self.calls)}
        self.inbox.mx = mx
        self.inbox.matrix_upload = Mock(return_value={'content_uri': 'mxc://box/reuploaded'})
        store = self.inbox.store
        self.alice = store.identity('telegram', '!alice', 'Alice')
        self.carol = store.identity('whatsapp', '!carol', 'Carol')
        self.group = store.identity('telegram', '!lunch', 'Lunch crew', kind='group')
        self.bob = store.identity('messenger', 'groupbob', 'Bob Wizard')
        with store.db() as db:
            db.execute('INSERT OR REPLACE INTO room_meta(room,json) VALUES(?,?)',
                       ('!lunch', json.dumps({'names': {GHOST: 'Alice'}, 'joined': [GHOST]})))
            db.execute('INSERT OR REPLACE INTO room_meta(room,json) VALUES(?,?)', ('!alice', json.dumps({'names': {GHOST: 'Alice'}})))
        store.add_message('$t1', self.alice, GHOST, False, 'See you at 9', 1000)
        album = {'msgtype': 'm.image', 'body': 'Hike', 'url': 'mxc://box/p1', 'info': {'mimetype': 'image/jpeg', 'size': 2400000, 'w': 4000, 'h': 3000},
                 'org.wizard.gallery': [
                     {'msgtype': 'm.image', 'body': 'Hike', 'url': 'mxc://box/p1', 'info': {'mimetype': 'image/jpeg', 'size': 2400000, 'w': 4000, 'h': 3000}},
                     {'msgtype': 'm.image', 'body': 'p2.jpg', 'url': 'mxc://box/p2', 'info': {'mimetype': 'image/jpeg', 'size': 2600000, 'w': 3000, 'h': 4000}}]}
        self.inbox.store_gallery('$al', self.alice, GHOST, False, album, 2000)
        store.add_message('$v1', self.alice, GHOST, False, '', 3000, msgtype='m.audio',
                          media={'mxc': 'mxc://box/voice', 'mime': 'audio/ogg', 'size': 18000, 'duration': 7000, 'voice': True,
                                 'filename': 'voice-message.ogg', 'waveform': [10, 50, 100]})
        store.add_message('$mine', self.alice, '@me', True, 'My own line', 4000)
        self.inbox.switches.set('forward-to-chat', True)

    def forward(self, items, targets, note='', client_id='fwd-test-0001'):
        return self.inbox.dispatch('POST', '/api/unified/forward', {'items': items, 'targets': targets, 'note': note, 'client_id': client_id})

    def puts(self):
        return [c for c in self.calls if c[0] == 'PUT' and '/send/m.room.message/' in c[1]]

    def test_switch_off_has_no_route(self):
        self.inbox.switches.set('forward-to-chat', False)
        with self.assertRaises(EngineError) as e:
            self.forward([{'ids': ['$t1']}], [self.carol['person_id']])
        self.assertEqual(e.exception.status, 404)
        self.assertEqual(self.puts(), [])

    def test_text_album_voice_to_a_chat_and_a_group_in_order(self):
        items = [{'ids': ['$t1']}, {'ids': ['$al', '$al#photo:01']}, {'ids': ['$v1']}]
        out = self.forward(items, [self.carol['person_id'], self.group['person_id']], note='Look at this')
        self.assertEqual([r['state'] for r in out['results']], ['sent', 'sent'])
        puts = self.puts()
        # WhatsApp (Carol) gets one image per photo (wizard-os issue 1769); the Telegram group one gallery event.
        self.assertEqual(len(puts), 9, 'note + 3 items, in each of 2 chats, each once')
        for room, sends in (('!carol', puts[:5]), ('!lunch', puts[5:])):
            self.assertTrue(all(self.inbox.room(room) in c[1] for c in sends), [c[1] for c in sends])
            note, text, *photos, voice = [c[2] for c in sends]
            self.assertEqual(note['body'], 'Look at this')
            self.assertEqual(text['body'], 'See you at 9')
            # One album, the box's own files (same mxc: full quality, never a link to the first chat).
            album = photos[0].get('org.wizard.gallery') or photos
            self.assertEqual([g['url'] for g in album], ['mxc://box/p1', 'mxc://box/p2'])
            self.assertEqual(album[0]['info']['w'], 4000)
            self.assertEqual(voice['msgtype'], 'm.audio')
            self.assertIn('org.matrix.msc3245.voice', voice)
            self.assertEqual(voice['url'], 'mxc://box/voice')
        self.inbox.matrix_upload.assert_not_called()
        # Labels: Alice is in the group, so the group's copies name her; Carol's chat just says Forwarded.
        carol_rows = self.inbox.store.messages(self.carol['person_id'])
        labels = {r.get('original'): r.get('forwarded') for r in carol_rows}
        self.assertEqual(labels['See you at 9'], 'Forwarded')
        self.assertIsNone(labels['Look at this'], 'the note is the owner\'s own words')
        group_rows = self.inbox.store.messages(self.group['person_id'])
        self.assertIn('Forwarded from Alice', {r.get('forwarded') for r in group_rows})

    def test_retry_sends_nothing_twice(self):
        items = [{'ids': ['$t1']}, {'ids': ['$al', '$al#photo:01']}]
        self.forward(items, [self.carol['person_id']])
        first = len(self.puts())
        self.forward(items, [self.carol['person_id']])
        self.assertEqual(len(self.puts()), first)
        self.assertEqual(len({c[1] for c in self.puts()}), first, 'one transaction per step')

    def test_own_message_and_marmot_text(self):
        out = self.forward([{'ids': ['$mine']}, {'text': 'From the Wizard tab'}], [self.bob['person_id']])
        self.assertEqual(out['results'][0]['state'], 'sent')
        self.assertEqual([c.args[1]['text'] for c in self.engine.send.call_args_list], ['My own line', 'From the Wizard tab'])
        self.assertEqual({r['forwarded'] for r in out['results'][0]['messages']}, {'Forwarded'})

    def test_media_to_a_wizard_chat_goes_as_bytes_from_the_box(self):
        blob = self.inbox.root / 'p1.jpg'
        blob.write_bytes(b'\xff\xd8\xff\xe0' + b'\0' * 100)
        self.inbox.media = Mock(return_value=Mock(path=blob))
        self.engine.send_media.return_value = {'message_ids': ['a' * 64], 'published': True, 'attachments': [{'sha256': '0' * 64}]}
        out = self.forward([{'ids': ['$al#photo:01']}], [self.bob['person_id']])
        self.assertEqual(out['results'][0]['state'], 'sent', out)
        self.inbox.media.assert_called_with('$al#photo:01', 'full')
        self.assertEqual(self.engine.send_media.call_count, 1)

    def test_one_failing_item_does_not_stop_the_rest(self):
        out = self.forward([{'ids': ['$v1']}, {'ids': ['$t1']}], [self.bob['person_id']])
        result = out['results'][0]
        self.assertEqual(result['state'], 'partial')
        self.assertEqual(result['problems'][0]['code'], 'media_unsupported')
        self.assertEqual([c.args[1]['text'] for c in self.engine.send.call_args_list], ['See you at 9'])

    def test_bad_requests(self):
        for payload in ({'items': [], 'targets': [self.carol['person_id']]}, {'items': [{'ids': ['$t1']}], 'targets': []},
                        {'items': [{'nope': 1}], 'targets': [self.carol['person_id']]}):
            with self.assertRaises(EngineError):
                self.inbox.dispatch('POST', '/api/unified/forward', dict(payload, client_id='fwd-test-0002'))
        with self.assertRaises(EngineError) as e:
            self.forward([{'ids': ['$t1']}], ['no-such-person'])
        self.assertEqual(e.exception.status, 404)
        self.assertEqual(self.puts(), [])

    def test_agents_have_no_route(self):
        from permissions import capability_for
        self.assertIsNone(capability_for('POST', '/api/unified/forward'))


if __name__ == '__main__':
    unittest.main()
