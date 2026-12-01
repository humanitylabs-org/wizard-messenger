"""Issue 525 (switch telegram-originals): an old Telegram "Too large file" line opens as the real file.

The bridge side (plumbing/telegram-bridge/originals.patch) is a real HTTP server here that answers the way the patched
bridge does: GET /_matrix/provision/v3/wizard/original?room_id=&event_id=&user_id= streams the file with its type,
length and name, or a Matrix error (M_NOT_FOUND / M_FORBIDDEN). The box side is the real UnifiedInbox and, for the
end-to-end download, the real ViewServer.
"""
import hashlib
import http.client
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import telegram_originals
from engine import EngineError
from unified import UnifiedInbox

LINE = 'Too large file Bitcoin Bold Case — X long cut (noir gold).mp4 (177.09 MiB)'
VIDEO = b'\x00\x00\x00\x20ftypisom\x00\x00\x02\x00isomiso2avc1mp41' + os.urandom(3 * 1024 * 1024 + 17)
TOKEN = 'p' * 32


class FakeBridge:
    """The patched Telegram bridge's original route, recorded."""

    def __init__(self):
        self.calls, self.answer = [], ('file', VIDEO)
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                url = urlsplit(self.path)
                outer.calls.append((url.path, parse_qs(url.query), self.headers.get('Authorization')))
                kind, value = outer.answer
                if url.path != '/_matrix/provision/v3/wizard/original':
                    self.send_response(404); self.send_header('Content-Length', '18'); self.end_headers()
                    self.wfile.write(b'404 page not found'); return
                if kind == 'error':
                    body = json.dumps({'errcode': value[1], 'error': 'secret text ' + value[1]}).encode()
                    self.send_response(value[0]); self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body); return
                self.send_response(200)
                self.send_header('Content-Type', 'video/mp4')
                self.send_header('Content-Length', str(len(value)))
                self.end_headers()
                for i in range(0, len(value), 65536):
                    self.wfile.write(value[i:i + 65536])

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = 'http://127.0.0.1:%d' % self.server.server_port

    def close(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        engine = Mock()
        engine.status.return_value = {'state': 'locked'}
        self.inbox = UnifiedInbox(self.tmp.name, engine)
        self.bridge = FakeBridge()
        self.addCleanup(self.bridge.close)
        self.inbox.bridge = self.bridge.url
        Path(self.inbox.root, 'secrets.json').write_text(json.dumps({'provisioning': TOKEN}))
        self.inbox.telegram_configured = lambda: True
        self.inbox.matrix_token = lambda: 'x'
        self.tg = self.inbox.store.identity('telegram', '!tg:messenger.internal', 'Alice')
        self.inbox.rooms['!tg:messenger.internal'] = {'telegram': True, 'kind': 'person', 'label': 'Alice',
                                                      'names': {'@telegram_1:messenger.internal': 'Alice'}}
        self.wa = self.inbox.store.identity('whatsapp', '!wa:messenger.internal', 'Bob')
        self.inbox.rooms['!wa:messenger.internal'] = {'kind': 'person', 'label': 'Bob', 'names': {'@whatsapp_1:messenger.internal': 'Bob'}}

    def line(self, identity, eid, body, sender='@telegram_1:messenger.internal', msgtype='m.notice'):
        self.inbox.ingest(identity, self.inbox.rooms[identity['address']],
                          {'event_id': eid, 'type': 'm.room.message', 'sender': sender, 'origin_server_ts': 1000,
                           'content': {'msgtype': msgtype, 'body': body}})

    def row(self, identity, eid):
        return next(m for m in self.inbox.timeline(identity['person_id'])['messages'] if m['id'] == eid)

    def on(self, value=True):
        self.inbox.switches.set('telegram-originals', value)


class Lines(unittest.TestCase):
    def test_the_bridge_line_gives_name_and_size(self):
        self.assertEqual(telegram_originals.too_large_file(LINE),
                         ('Bitcoin Bold Case — X long cut (noir gold).mp4', int(177.09 * 1024 * 1024)))
        self.assertEqual(telegram_originals.too_large_file('Too large file  (60.00 MiB)'), ('File', 60 * 1024 * 1024))
        for other in ('Too large file', 'too large file a.mp4 (1.00 MiB)', 'Too large file a.mp4 (1 MiB)', 'Look: ' + LINE,
                      'Failed to transfer media. Check Telegram app.', None, 7, LINE + ' x' * 400):
            self.assertIsNone(telegram_originals.too_large_file(other), other)


class Timeline(Base):
    def test_switch_off_leaves_the_line_as_text(self):
        self.line(self.tg, '$big', LINE)
        row = self.row(self.tg, '$big')
        self.assertEqual((row['msgtype'], row['original'], row['media']), ('m.text', LINE, None))
        with self.assertRaises(EngineError) as err:
            self.inbox.dispatch('GET', '/api/unified/media/$big', {}, {})
        self.assertEqual((err.exception.status, err.exception.message), (404, 'No media on that message'))
        self.assertEqual(self.bridge.calls, [])

    def test_switch_on_shows_a_telegram_line_as_the_file(self):
        self.on()
        self.line(self.tg, '$big', LINE)
        row = self.row(self.tg, '$big')
        self.assertEqual(row['msgtype'], 'm.file')
        self.assertEqual(row['original'], '')
        self.assertEqual(row['media'], {'filename': 'Bitcoin Bold Case — X long cut (noir gold).mp4',
                                        'size': int(177.09 * 1024 * 1024), 'original': True})
        # The live feed carries the same row.
        fed = self.inbox.updates(0, 0)['messages'][self.tg['person_id']]
        self.assertEqual([m['msgtype'] for m in fed if m['id'] == '$big'], ['m.file'])
        # Off again: back to the text line.
        self.on(False)
        self.assertEqual(self.row(self.tg, '$big')['msgtype'], 'm.text')

    def test_the_chat_list_line_matches_the_chat(self):
        self.line(self.tg, '$big', LINE)
        last = lambda: next(p for p in self.inbox.store.people() if p['id'] == self.tg['person_id'])['last']
        self.assertEqual((last()['text'], last().get('msgtype')), (LINE, None))
        self.on()
        self.assertEqual((last()['text'], last()['msgtype']), ('Bitcoin Bold Case — X long cut (noir gold).mp4', 'm.file'))
        self.line(self.wa, '$wa', LINE, sender='@whatsapp_1:messenger.internal')
        wa = next(p for p in self.inbox.store.people() if p['id'] == self.wa['person_id'])['last']
        self.assertEqual((wa['text'], wa.get('msgtype')), (LINE, None))

    def test_other_lines_and_networks_stay_as_they_are(self):
        self.on()
        self.line(self.tg, '$say', 'I said: ' + LINE, msgtype='m.text')
        self.line(self.wa, '$wa', LINE, sender='@whatsapp_1:messenger.internal')
        self.assertEqual(self.row(self.tg, '$say')['msgtype'], 'm.text')
        self.assertEqual(self.row(self.wa, '$wa')['msgtype'], 'm.text')
        with self.assertRaises(EngineError):
            self.inbox.dispatch('GET', '/api/unified/media/$wa', {}, {})
        self.assertEqual(self.bridge.calls, [])


class Download(Base):
    def read(self, stream):
        try:
            return b''.join(stream.chunks())
        finally:
            stream.close()

    def test_streams_the_real_file_from_the_bridge(self):
        self.on()
        self.line(self.tg, '$big', LINE)
        stream = self.inbox.dispatch('GET', '/api/unified/media/$big', {}, {})
        self.assertIsInstance(stream, telegram_originals.Stream)
        self.assertEqual((stream.mime, stream.filename, stream.length), ('video/mp4', 'Bitcoin Bold Case — X long cut (noir gold).mp4', len(VIDEO)))
        self.assertEqual(hashlib.sha256(self.read(stream)).hexdigest(), hashlib.sha256(VIDEO).hexdigest())
        path, query, auth = self.bridge.calls[0]
        self.assertEqual(path, '/_matrix/provision/v3/wizard/original')
        self.assertEqual(query, {'room_id': ['!tg:messenger.internal'], 'event_id': ['$big'], 'user_id': ['@owner:messenger.internal']})
        self.assertEqual(auth, 'Bearer ' + TOKEN)
        # Nothing is kept on the box.
        self.assertFalse((Path(self.inbox.root) / 'media-cache').exists() and any((Path(self.inbox.root) / 'media-cache').iterdir()))

    def test_thumbnails_never_reach_telegram(self):
        self.on()
        self.line(self.tg, '$big', LINE)
        for kind in ('thumb', 'view'):
            with self.assertRaises(EngineError):
                self.inbox.dispatch('GET', '/api/unified/media/$big', {}, {'kind': [kind]})
        self.assertEqual(self.bridge.calls, [])

    def test_plain_words_when_telegram_no_longer_has_it(self):
        self.on()
        self.line(self.tg, '$big', LINE)
        for answer, status, message in (((404, 'M_NOT_FOUND'), 404, 'Telegram no longer has this file'),
                                        ((403, 'M_FORBIDDEN'), 409, 'Telegram is not connected. Connect it again to open this file.'),
                                        ((500, 'M_UNKNOWN'), 503, 'Telegram did not answer. Try again.')):
            self.bridge.answer = ('error', answer)
            with self.assertRaises(EngineError) as err:
                self.inbox.dispatch('GET', '/api/unified/media/$big', {}, {})
            self.assertEqual((err.exception.status, err.exception.message), (status, message))
            self.assertNotIn('secret', err.exception.message)
        # Every refusal gave its slot back.
        self.bridge.answer = ('file', b'%PDF-1.7 hello')
        for _ in range(telegram_originals.STREAMS + 1):
            self.assertEqual(self.read(self.inbox.media('$big', 'full')), b'%PDF-1.7 hello')

    def test_an_older_bridge_without_the_route_says_update(self):
        self.on()
        self.line(self.tg, '$big', LINE)
        self.inbox.bridge = self.bridge.url + '/nothing-here'
        with self.assertRaises(EngineError) as err:
            self.inbox.media('$big', 'full')
        self.assertEqual(err.exception.code, 'original_unsupported')

    def test_at_most_three_at_once(self):
        self.on()
        self.line(self.tg, '$big', LINE)
        open_ = [self.inbox.media('$big', 'full') for _ in range(telegram_originals.STREAMS)]
        with self.assertRaises(EngineError) as err:
            self.inbox.media('$big', 'full')
        self.assertEqual(err.exception.status, 429)
        open_.pop().close()
        self.read(self.inbox.media('$big', 'full'))
        for s in open_:
            s.close()

    def test_a_declared_type_never_decides_alone(self):
        self.on()
        self.line(self.tg, '$doc', 'Too large file page.html (80.00 MiB)')
        self.bridge.answer = ('file', b'<html><script>alert(1)</script>' * 10)
        stream = self.inbox.media('$doc', 'full')
        self.assertEqual(stream.mime, 'application/octet-stream')
        self.read(stream)


class EndToEnd(Base):
    """GET /api/unified/media/<id> through the real ViewServer, the way the phone downloads it."""

    def test_the_phone_downloads_the_whole_file_with_its_name(self):
        from test_web import FakeEngine, ORIGIN, TOKEN as VIEW_TOKEN
        from web import ViewServer
        self.on()
        self.line(self.tg, '$big', LINE)
        server = ViewServer(('127.0.0.1', 0), FakeEngine(), VIEW_TOKEN, [ORIGIN])
        server.unified = self.inbox
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join()))
        cookie = 'wizard_messenger_session=' + server.auth.create()[0]
        conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=10)
        conn.request('GET', '/api/unified/media/%24big', headers={'Cookie': cookie, 'Connection': 'close'})
        response = conn.getresponse()
        body = response.read()
        conn.close()
        self.assertEqual(response.status, 200)
        self.assertEqual(int(response.getheader('Content-Length')), len(VIDEO))
        self.assertEqual(hashlib.sha256(body).hexdigest(), hashlib.sha256(VIDEO).hexdigest())
        self.assertEqual(response.getheader('Content-Type'), 'video/mp4')
        self.assertTrue(response.getheader('Content-Disposition').startswith('attachment; filename="Bitcoin_Bold_Case'))
        self.assertIn("filename*=UTF-8''Bitcoin%20Bold%20Case%20%E2%80%94", response.getheader('Content-Disposition'))
        self.assertEqual(response.getheader('Cache-Control'), 'private, no-store')
        self.assertIn('sandbox', response.getheader('Content-Security-Policy'))
        # Not found reaches the phone as the box's usual error answer, in plain words.
        self.bridge.answer = ('error', (404, 'M_NOT_FOUND'))
        conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=10)
        conn.request('GET', '/api/unified/media/%24big', headers={'Cookie': cookie, 'Connection': 'close'})
        response = conn.getresponse()
        answer = json.loads(response.read())
        conn.close()
        self.assertEqual((response.status, answer['error']['message']), (404, 'Telegram no longer has this file'))


if __name__ == '__main__':
    unittest.main()
