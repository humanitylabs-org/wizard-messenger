"""Issue 769 (switch file-previews): a PDF sent as a file gets a first-page picture for its bubble, drawn once on the
box (poppler's pdftoppm) and kept in the media cache. With the switch off the thumbnail route answers as before (404).
Drives UnifiedInbox.media with a fake homeserver; the real drawing runs where pdftoppm is installed (the image)."""
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import unified
from engine import EngineError
from switches import SwitchStore
from unified import UnifiedInbox


def pdf(text='Invoice 769'):
    """A real one-page PDF (Pillow writes PDFs)."""
    from PIL import Image, ImageDraw
    img = Image.new('RGB', (600, 800), (255, 255, 255))
    ImageDraw.Draw(img).rectangle((50, 50, 550, 200), fill=(200, 30, 30))
    out = io.BytesIO()
    img.save(out, 'PDF')
    return out.getvalue()


class Response:
    def __init__(self, data, mime):
        self.data, self.headers = data, {'Content-Type': mime, 'Content-Length': str(len(data))}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n):
        chunk, self.data = self.data[:n], self.data[n:]
        return chunk


class Store:
    def __init__(self):
        self.rows = {}

    def message(self, message_id):
        return dict(self.rows[message_id])


class FilePreviews(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.inbox = UnifiedInbox.__new__(UnifiedInbox)
        self.inbox.root = Path(self.tmp.name)
        self.inbox.matrix = 'http://homeserver.invalid'
        self.inbox.matrix_token = lambda: 'token'
        self.inbox.timing = lambda *a: None
        self.inbox.store = Store()
        self.inbox.switches = SwitchStore()
        self.files, self.asked = {}, []

    def tearDown(self):
        self.tmp.cleanup()

    def urlopen(self, req, timeout=60):
        self.asked.append(req.full_url)
        media_id = req.full_url.split('?')[0].rsplit('/', 1)[1]
        if '/thumbnail/' in req.full_url:
            raise AssertionError('a PDF preview never asks the homeserver for a thumbnail')
        return Response(self.files[media_id], 'application/pdf')

    def add(self, message_id, data, **media):
        self.files[message_id] = data
        media = {'mxc': 'mxc://messenger.internal/' + message_id, 'mime': 'application/pdf', 'size': len(data),
                 'filename': 'report.pdf', **media}
        self.inbox.store.rows[message_id] = {'id': message_id, 'msgtype': 'm.file', 'network': 'whatsapp', 'media': json.dumps(media)}

    def thumb(self, message_id):
        with patch('unified.urlopen', self.urlopen):
            return self.inbox.media(message_id, 'thumb')

    def fake_draw(self, calls):
        def draw(source, target, side=unified.PDF_PREVIEW_SIDE):
            from PIL import Image
            calls.append(Path(source).read_bytes()[:5])
            Image.new('RGB', (side * 3 // 4, side), (255, 255, 255)).save(target, 'JPEG')
            return Path(target)
        return draw

    def test_switch_off_keeps_the_paperclip(self):
        self.add('doc', pdf())
        with self.assertRaises(EngineError) as e:
            self.thumb('doc')
        self.assertEqual(e.exception.status, 404)
        self.assertEqual(self.asked, [])

    def test_first_page_is_drawn_once_and_kept(self):
        self.inbox.switches.set('file-previews', True)
        self.add('doc', pdf())
        calls = []
        with patch('unified.pdf_first_page', self.fake_draw(calls)):
            blob = self.thumb('doc')
            again = self.thumb('doc')
        self.assertEqual((blob.mime, blob.filename), ('image/jpeg', 'report.pdf.jpg'))
        self.assertEqual(calls, [b'%PDF-'])  # drawn from the downloaded PDF, once
        self.assertEqual(again.path, blob.path)
        self.assertEqual(len([u for u in self.asked if '/download/' in u]), 1)
        self.assertTrue(Path(str(blob.path) + '.thumb').exists())  # evicted with thumbnails, after full files

    def test_by_file_name_when_the_bridge_sent_no_type(self):
        self.inbox.switches.set('file-previews', True)
        self.add('doc', pdf(), mime='application/octet-stream', filename='Contract.PDF')
        with patch('unified.pdf_first_page', self.fake_draw([])):
            self.assertEqual(self.thumb('doc').mime, 'image/jpeg')

    def test_not_a_pdf_or_too_big_has_no_preview(self):
        self.inbox.switches.set('file-previews', True)
        self.add('zip', b'PK\x03\x04', mime='application/zip', filename='photos.zip')
        self.add('big', b'%PDF-1.7', size=unified.PDF_PREVIEW_MAX + 1)
        for message_id in ('zip', 'big'):
            with self.assertRaises(EngineError) as e:
                self.thumb(message_id)
            self.assertEqual(e.exception.status, 404)
        self.assertEqual(self.asked, [])

    def test_a_pdf_that_cannot_be_drawn_is_not_retried(self):
        self.inbox.switches.set('file-previews', True)
        self.add('doc', b'%PDF-1.7 broken')
        with patch('unified.pdf_first_page', lambda *a, **k: None), patch('unified.shutil.which', lambda name: '/usr/bin/' + name):
            for _ in range(2):
                with self.assertRaises(EngineError) as e:
                    self.thumb('doc')
                self.assertEqual(e.exception.status, 404)
        self.assertEqual(len(self.asked), 1)

    @unittest.skipUnless(shutil.which('pdftoppm'), 'pdftoppm (poppler-utils) is in the image, not on this machine')
    def test_real_first_page(self):
        from PIL import Image
        source, target = Path(self.tmp.name) / 'a.pdf', Path(self.tmp.name) / 'a.jpg'
        source.write_bytes(pdf())
        self.assertEqual(unified.pdf_first_page(source, target), target)
        with Image.open(target) as img:
            self.assertEqual(img.format, 'JPEG')
            self.assertEqual(max(img.size), unified.PDF_PREVIEW_SIDE)
            self.assertGreater(img.getpixel((img.width // 2, img.height * 15 // 100))[0], 150)  # the red band
        source.write_bytes(b'%PDF-1.7 not really')
        self.assertIsNone(unified.pdf_first_page(source, target))


if __name__ == '__main__':
    unittest.main()
