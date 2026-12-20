"""Photos sent together reach every network (wizard-os issue 1769, a fix, on for everyone).

An album used to go as ONE Matrix image carrying the other photos only in org.wizard.gallery, which only our patched
Telegram bridge reads: WhatsApp got photo 1 of 8 while Messages showed all 8 as sent (the bridge's SUCCESS for that
one event marked every tile sent). Now every bridge without albums gets one Matrix image per photo, in order, marked
org.wizard.album {id, index, count}; each photo has its own send answer, so a refused photo shows as not delivered.
"""
import tempfile
import time
import unittest
from unittest.mock import Mock

from unified import GALLERY_NETWORKS, MATRIX_NETWORKS, SENT_ALBUM_MARKER, UnifiedInbox


class PhotoGroupsEveryNetworkTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.inbox = UnifiedInbox(self.tmp.name, Mock())
        self.puts = []

        def mx(path, method, content=None):
            self.puts.append((path, content))
            return {'event_id': '$e' + path.rsplit('/', 1)[1]}
        self.inbox.mx = Mock(side_effect=mx)
        self.inbox.owner = '@owner:test'
        self.wa = self.inbox.store.identity('whatsapp', '!wa-room', 'WhatsApp friend')
        self.pid = self.wa['person_id']

    def stage(self, pid, n=8):
        ids = []
        for i in range(n):
            key = 'u%d' % i
            self.inbox.uploads[key] = {'person_id': pid, 'kind': 'image', 'mime': 'image/jpeg', 'filename': 'photo%d.jpg' % i,
                                       'mxc': 'mxc://test/p%d' % i, 'bytes': b'x', 'size': 1, 'expires': time.time() + 900}
            ids.append(key)
        return ids

    def send(self, pid, client_id='wa_album_1769', text='Our trip', n=8):
        return self.inbox.send(pid, {'client_id': client_id, 'text': text, 'upload_ids': self.stage(pid, n),
                                     'media': [{'w': 640, 'h': 480}] * n})

    def test_eight_photos_to_whatsapp_are_eight_images_in_order(self):
        result = self.send(self.pid)
        self.assertEqual([p.rsplit('/', 1)[1] for p, _ in self.puts],
                         ['wa_album_1769'] + ['wa_album_1769.p%02d' % i for i in range(1, 8)])
        contents = [c for _, c in self.puts]
        self.assertEqual([c['url'] for c in contents], ['mxc://test/p%d' % i for i in range(8)])
        self.assertTrue(all(c['msgtype'] == 'm.image' and 'org.wizard.gallery' not in c for c in contents))
        group = contents[0][SENT_ALBUM_MARKER]['id']
        self.assertEqual([c[SENT_ALBUM_MARKER] for c in contents], [{'id': group, 'index': i, 'count': 8} for i in range(8)])
        self.assertNotIn('org.wizard.line.album', contents[0])
        self.assertEqual(contents[0]['body'], 'Our trip')  # WhatsApp takes a caption on the first photo
        self.assertEqual(len(result['messages']), 8)
        self.assertEqual({m['album'] for m in result['messages']}, {'whatsapp:' + group})
        self.assertEqual([m['media']['album_index'] for m in result['messages']], list(range(8)))
        self.assertEqual(result['messages'][0]['original'], 'Our trip')

    def test_every_bridge_without_albums_gets_one_image_per_photo(self):
        self.assertEqual(GALLERY_NETWORKS, frozenset(('telegram',)))
        for network in sorted(MATRIX_NETWORKS - GALLERY_NETWORKS - {'line'}):
            with self.subTest(network=network):
                ident = self.inbox.store.identity(network, '!%s-room' % network, network)
                self.puts.clear()
                self.send(ident['person_id'], client_id='album_' + network, n=3)
                self.assertEqual(len(self.puts), 3)
                self.assertTrue(all(SENT_ALBUM_MARKER in c and 'org.wizard.gallery' not in c for _, c in self.puts))
        tg = self.inbox.store.identity('telegram', '!tg-room', 'Telegram friend')
        self.puts.clear()
        self.send(tg['person_id'], client_id='album_tg', n=3)
        self.assertEqual(len(self.puts), 1)  # the patched Telegram bridge sends the gallery as one native album
        self.assertIn('org.wizard.gallery', self.puts[0][1])

    def test_sync_echo_keeps_one_album_and_adds_no_rows(self):
        first = self.send(self.pid)
        for path, content in reversed(self.puts):
            self.inbox.ingest(self.wa, {}, {'event_id': '$e' + path.rsplit('/', 1)[1], 'sender': self.inbox.owner,
                                            'type': 'm.room.message', 'content': content, 'origin_server_ts': 1000})
        rows = self.inbox.store.messages(self.pid)
        self.assertEqual(len(rows), 8)
        self.assertEqual(len({r['album'] for r in rows}), 1)
        again = self.send(self.pid)
        self.assertEqual(len(self.puts), 8)  # a repeated send repeats nothing
        self.assertEqual([m['id'] for m in again['messages']], [m['id'] for m in first['messages']])

    def test_echo_seen_before_the_receipts_is_still_one_album(self):
        # Another device of the owner (or a restart) reads the photos from sync only: the marker groups them.
        other = UnifiedInbox(tempfile.mkdtemp(dir=self.tmp.name), Mock())
        other.owner = self.inbox.owner
        ident = other.store.identity('whatsapp', '!wa-room', 'WhatsApp friend')
        self.send(self.pid)
        for path, content in self.puts:
            other.ingest(ident, {}, {'event_id': '$e' + path.rsplit('/', 1)[1], 'sender': other.owner,
                                     'type': 'm.room.message', 'content': content, 'origin_server_ts': 1000})
        rows = other.store.messages(ident['person_id'])
        self.assertEqual(len({r['album'] for r in rows}), 1)
        self.assertTrue(rows[0]['album'].startswith('whatsapp:'))
        self.assertEqual([r['media']['album_index'] for r in other.album_rows(rows[3]['id'])], list(range(8)))
        # Someone else's photo with the same marker is never grouped as ours.
        other.ingest(ident, {}, {'event_id': '$theirs', 'sender': '@whatsapp_1:test', 'type': 'm.room.message',
                                 'content': dict(self.puts[0][1]), 'origin_server_ts': 2000})
        self.assertIsNone(other.store.message('$theirs')['album'])

    def test_a_refused_photo_shows_failed_alone_and_goes_again_alone(self):
        result = self.send(self.pid)
        ids = [m['id'] for m in result['messages']]
        for i, event in enumerate(ids):
            if i == 5:
                self.inbox.send_status(self.wa, {'m.relates_to': {'rel_type': 'm.reference', 'event_id': event}, 'status': 'FAIL'})
            else:
                self.inbox.send_status(self.wa, {'m.relates_to': {'rel_type': 'm.reference', 'event_id': event}, 'status': 'SUCCESS'})
        failed = {r['id']: r['failed'] for r in self.inbox.album_rows(ids[0])}
        self.assertEqual([k for k, v in failed.items() if v], [ids[5]])
        sixth = self.puts[5][1]
        self.inbox.mx = Mock(side_effect=lambda path, method='GET', content=None:
                             {'content': dict(sixth)} if method == 'GET' else {'event_id': '$again'})
        self.inbox.retry_send(ids[5])
        resent = self.inbox.mx.call_args.args[2]
        self.assertEqual(resent['url'], 'mxc://test/p5')
        self.assertNotIn(SENT_ALBUM_MARKER, resent)  # its old group is gone; it goes as a photo of its own


if __name__ == '__main__':
    unittest.main()
