"""Big files and videos (issue 524).

Messenger refused anything over 25 MB going out and Synapse's 50 MB default made the bridges post "Too large file"
for anything bigger coming in. Now:
- the generated homeserver.yaml takes 4 GB (Telegram Premium's limit);
- a file or video over 25 MB goes up in parts to a spool file on the data disk and from there to Synapse as a stream
  (never held in memory), up to the chat network's own limit, which the box reads from the bridge's room features;
- a big received file is served while it still downloads, from its part file, with Range;
- the owner sender streams a FileBody to the homeserver.
"""
import hashlib
import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

import unified
import unified_setup
from connector_sender import LocalOwnerSender
from engine import EngineError
from unified import FileBody, UnifiedInbox, file_limit, size_words

MP4 = (b'\0\0\0\x18ftypisom\0\0\x02\0isomiso2' + b'\0\0\0\x10mdat' + b'\0' * 8)


def features(**files):
    return [{'type': 'com.beeper.room_features', 'state_key': '', 'content': {'file': files}}]


class LimitTests(unittest.TestCase):
    def test_the_bridge_says_the_limit_else_the_network_default(self):
        self.assertEqual(file_limit(features(**{'m.video': {'max_size': 2147483648}}), 'm.video', 'telegram'), 2 * 1024 ** 3)
        self.assertEqual(file_limit(features(**{'m.file': {'max_size': 104857600}}), 'm.video', 'signal'), 100 * 1024 ** 2)
        self.assertEqual(file_limit([], 'm.file', 'telegram'), 2 * 1024 ** 3)
        self.assertEqual(file_limit([], 'm.file', 'whatsapp'), 2000 * 1024 ** 2)
        self.assertEqual(file_limit([], 'm.file', 'signal'), 100 * 1024 ** 2)
        self.assertEqual(file_limit([], 'm.file', 'messenger'), unified.UPLOAD_MAX)
        # never above what the box's homeserver takes
        self.assertEqual(file_limit(features(**{'m.file': {'max_size': 9 * 1024 ** 3}}), 'm.file', 'telegram'), unified.BIG_UPLOAD_MAX)

    def test_sizes_read_like_a_person_says_them(self):
        self.assertEqual([size_words(n) for n in (2 * 1024 ** 3, 100 * 1024 ** 2, int(1.5 * 1024 ** 3), 2000 * 1024 ** 2)],
                         ['2 GB', '100 MB', '1.5 GB', '2.0 GB'])

    def test_the_homeserver_takes_4_gb(self):
        with tempfile.TemporaryDirectory() as root:
            unified_setup.setup(root)
            config = json.loads((Path(root) / 'matrix' / 'homeserver.yaml').read_text())
            self.assertEqual(config['max_upload_size'], '4096M')

    def test_synapse_and_every_bridge_spool_on_the_data_disk(self):
        import yaml
        compose = yaml.safe_load((Path(__file__).resolve().parents[1] / 'runtipi' / 'docker-compose.yml').read_text())
        for name in ('matrix', 'telegram', 'whatsapp', 'signal', 'slack', 'line', 'instagram', 'facebook', 'twitter',
                     'linkedin', 'gmessages', 'dots'):
            with self.subTest(service=name):
                service = compose['services'][name]
                self.assertEqual(service['environment']['TMPDIR'], '/data/tmp')
                self.assertIn('mkdir -p /data/tmp', service['command'][0])
                self.assertTrue(any(v.endswith(':/data') for v in service['volumes']))


class PartUploadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        engine = Mock()
        engine.status.return_value = {'state': 'locked'}
        self.inbox = UnifiedInbox(self.tmp.name, engine)
        self.addCleanup(self.inbox.stop.set)
        self.inbox.owner = '@owner:test'
        self.state = features(**{'m.file': {'max_size': 2 * 1024 ** 3}, 'm.video': {'max_size': 2 * 1024 ** 3}})
        self.inbox.mx = Mock(side_effect=lambda path, *a, **k: self.state if path.endswith('/state') else {'event_id': '$e'})
        self.uploaded = []

        def matrix_upload(data, filename, mime):
            # what reaches the homeserver: a stream from disk, never bytes in memory
            self.assertIsInstance(data, FileBody)
            with data.path.open('rb') as f:
                self.uploaded.append((filename, mime, data.size, hashlib.sha256(f.read()).hexdigest()))
            return {'content_uri': 'mxc://test/big'}
        self.inbox.matrix_upload = matrix_upload
        self.pid = self.inbox.store.identity('telegram', '!tg', 'Telegram friend')['person_id']

    def part(self, sid, offset, total, data, kind='file', name='big.bin'):
        query = {'kind': [kind], 'name': [name], 'part': [sid], 'offset': [str(offset)], 'total': [str(total)]}
        return self.inbox.dispatch('PUT', '/api/unified/people/%s/upload' % self.pid, {}, query, data)

    def test_a_file_over_25_mb_goes_up_in_parts_and_streams_to_the_homeserver(self):
        data = os.urandom(3 * 1024 * 1024 + 17)
        sid = 'a' * 32
        with patch('unified.UPLOAD_PART', 1024 * 1024):
            got = []
            for offset in range(0, len(data), 1024 * 1024):
                got.append(self.part(sid, offset, len(data), data[offset:offset + 1024 * 1024]))
        self.assertEqual(got[0], {'received': 1024 * 1024, 'total': len(data)})
        result = got[-1]
        self.assertEqual((result['size'], result['name'], result['mime']), (len(data), 'big.bin', 'application/octet-stream'))
        self.assertEqual(self.uploaded, [('attachment', 'application/octet-stream', len(data), hashlib.sha256(data).hexdigest())])
        # the spool is gone once the homeserver has the file; the upload sends like any other
        self.assertEqual(list((self.inbox.root / 'upload-spool').iterdir()), [])
        self.assertEqual(self.inbox.uploads[result['upload_id']]['size'], len(data))

    def test_a_big_video_is_a_video(self):
        data = MP4 + os.urandom(2048)
        result = self.part('b' * 32, 0, len(data), data, kind='video', name='Bitcoin Bold Case.mp4')
        self.assertEqual((result['mime'], self.uploaded[0][0]), ('video/mp4', 'video.mp4'))
        self.assertEqual(self.inbox.uploads[result['upload_id']]['filename'], 'Bitcoin Bold Case.mp4')

    def test_a_part_out_of_place_says_where_to_go_on(self):
        sid = 'c' * 32
        self.part(sid, 0, 10, b'12345')
        with self.assertRaises(EngineError) as err:
            self.part(sid, 7, 10, b'890')
        self.assertEqual((err.exception.code, err.exception.status, err.exception.offset), ('upload_offset', 409, 5))
        # the same part sent twice (a lost answer) is not appended twice
        with self.assertRaises(EngineError) as err:
            self.part(sid, 0, 10, b'12345')
        self.assertEqual(err.exception.offset, 5)
        self.assertEqual(self.part(sid, 5, 10, b'67890')['size'], 10)
        self.assertEqual(self.uploaded[0][3], hashlib.sha256(b'1234567890').hexdigest())

    def test_over_the_networks_limit_is_refused_before_any_byte_naming_the_limit(self):
        self.state = features(**{'m.file': {'max_size': 100 * 1024 ** 2}})
        with self.assertRaises(EngineError) as err:
            self.part('d' * 32, 0, 150 * 1024 ** 2, b'x')
        self.assertEqual((err.exception.code, err.exception.status), ('too_large', 413))
        self.assertEqual(err.exception.message, 'Telegram takes files up to 100 MB. This one is 150 MB.')
        self.assertFalse((Path(self.tmp.name) / 'upload-spool' / ('d' * 32)).exists())
        limit = self.inbox.dispatch('GET', '/api/unified/people/%s/upload-limit' % self.pid, {}, {'kind': ['video']})
        self.assertEqual((limit['max'], limit['max_words'], limit['label'], limit['kind']), (100 * 1024 ** 2, '100 MB', 'Telegram', 'video'))

    def test_a_box_short_on_space_says_so(self):
        with patch('unified.disk_free', return_value=600 * 1024 ** 2):
            with self.assertRaises(EngineError) as err:
                self.part('e' * 32, 0, 200 * 1024 ** 2, b'x')
        self.assertEqual((err.exception.code, err.exception.status), ('disk_full', 507))
        self.assertTrue(err.exception.message.startswith('Not enough space on your Wizard to send this file'))

    def test_one_request_still_carries_at_most_25_mb(self):
        with self.assertRaises(EngineError) as err:
            self.inbox.upload(self.pid, 'file', b'x' * (unified.UPLOAD_MAX + 1), 'a.bin')
        self.assertEqual(err.exception.status, 413)
        with self.assertRaises(EngineError):
            self.part('f' * 32, 0, 10, b'x', kind='image')


class StreamingUploadToHomeserverTests(unittest.TestCase):
    def test_the_owner_sender_streams_a_file_body(self):
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def do_POST(self):
                n, h = int(self.headers['Content-Length']), hashlib.sha256()
                while n:
                    chunk = self.rfile.read(min(n, 65536)); h.update(chunk); n -= len(chunk)
                seen.append((self.path, self.headers['Content-Type'], h.hexdigest()))
                out = b'{"content_uri": "mxc://t/x"}'
                self.send_response(200); self.send_header('Content-Length', str(len(out))); self.end_headers(); self.wfile.write(out)
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        base = 'http://127.0.0.1:%d' % server.server_port
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'spool'
            data = os.urandom(5 * 1024 * 1024)
            path.write_bytes(data)
            result = LocalOwnerSender(base)(network='matrix', base=base, path='/_matrix/media/v3/upload?filename=attachment',
                                            method='POST', body=FileBody(path), content_type='application/zip', timeout=600)
        self.assertEqual(result['content_uri'], 'mxc://t/x')
        self.assertEqual(seen, [('/_matrix/media/v3/upload?filename=attachment', 'application/zip', hashlib.sha256(data).hexdigest())])


class StreamedDownloadTests(unittest.TestCase):
    """A big received file is answered while it downloads; readers wait for the bytes they need."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        engine = Mock()
        engine.status.return_value = {'state': 'locked'}
        self.inbox = UnifiedInbox(self.tmp.name, engine)
        self.addCleanup(self.inbox.stop.set)
        self.inbox.matrix_token = lambda: 'tok'
        self.data = MP4 + os.urandom(3 * 1024 * 1024)
        self.gate = threading.Event()
        data, gate = self.data, self.gate

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def do_GET(self):
                self.send_response(200)
                self.send_header('Content-Type', 'application/octet-stream')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data[:1024 * 1024]); self.wfile.flush()
                gate.wait(10)  # the rest comes later, like a slow homeserver read
                self.wfile.write(data[1024 * 1024:])
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        self.addCleanup(self.gate.set)
        self.inbox.matrix = 'http://127.0.0.1:%d' % server.server_port

    def test_served_from_the_part_file_then_cached(self):
        with patch('unified.MEDIA_STREAM_MIN', 1024):
            started = time.monotonic()
            blob = self.inbox.media_blob('mxc://test/big', 'video/mp4', 'big.mp4', stream=True)
            self.assertLess(time.monotonic() - started, 5)  # answered before the homeserver sent it all
            growing = blob.growing
            self.assertIsNotNone(growing)
            self.assertEqual((growing.total, blob.mime), (len(self.data), 'video/mp4'))
            self.assertTrue(growing.wait_for(64, 5))
            with growing.open() as f:
                self.assertEqual(f.read(64), self.data[:64])
            self.gate.set()
            self.assertTrue(growing.wait_for(len(self.data), 10))
            for _ in range(50):
                if growing.done and growing.final.exists():
                    break
                time.sleep(0.1)
            self.assertEqual(growing.final.read_bytes(), self.data)
            again = self.inbox.media_blob('mxc://test/big', 'video/mp4', 'big.mp4', stream=True)
            self.assertIsNone(again.growing)
            self.assertEqual(again.path, growing.final)

    def test_box_side_readers_wait_for_the_whole_file(self):
        self.gate.set()
        with patch('unified.MEDIA_STREAM_MIN', 1024):
            blob = self.inbox.media_blob('mxc://test/big2', 'video/mp4', 'big.mp4')
        self.assertIsNone(blob.growing)
        self.assertEqual(blob.path.read_bytes(), self.data)


if __name__ == '__main__':
    unittest.main()
