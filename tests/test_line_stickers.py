"""Issue 907: the owner's own LINE sticker packs in the Stickers tab (switch line-stickers). The LINE bridge's stock
provisioning routes (image_pack/list, image_pack/import) and Matrix are stood in."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import EngineError
from unified import Blob, UnifiedInbox

PACK = 'https://store.line.me/stickershop/product/11537'
LISTED = [
    {'display_name': 'Brown & Cony', 'usage': ['sticker'], 'fi.mau.bridged_pack': {'network': 'line', 'url': PACK}},
    {'display_name': 'Moving Sally', 'usage': ['sticker'], 'fi.mau.bridged_pack': {'network': 'line', 'url': 'https://store.line.me/stickershop/product/789'}},
    {'display_name': 'Emoji', 'usage': ['emoticon'], 'fi.mau.bridged_pack': {'network': 'line', 'url': 'https://store.line.me/emojishop/product/5ac1bfd5040ab15980c9b435'}},
    {'display_name': 'Odd', 'usage': ['sticker'], 'fi.mau.bridged_pack': {'network': 'line', 'url': 'https://evil.example/stickershop/product/1'}},
    'junk',
]


def image(sid, pack=PACK, url=None):
    return {'url': url or 'mxc://messenger.internal/l%s' % sid, 'body': 'Brown & Cony',
            'info': {'mimetype': 'image/png', 'w': 370, 'h': 320, 'size': 9000, 'fi.mau.is_animated': True,
                     'fi.mau.bridged_sticker': {'network': 'line', 'id': sid, 'pack_url': pack}}}


IMPORTED = {'pack': {'display_name': 'Brown & Cony'}, 'images': {
    'line_52002735': image('52002735'), 'line_52002734': image('52002734'),
    'line_bad': image('52002736', url='https://x/y'), 'line_other': image('9', pack='https://store.line.me/stickershop/product/1')}}


class LineStickerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.inbox = UnifiedInbox(self.tmp.name, Mock())
        self.on = {'line-stickers'}
        self.inbox.switches = Mock(is_on=lambda sid: sid in self.on)
        self.line = self.inbox.store.identity('line', '!line', 'Aiko')
        self.tg = self.inbox.store.identity('telegram', '!tg', 'Zoe')
        self.calls, self.sent = [], []

        def request(network, path, method='GET', body=None, txn_id='', query=None, timeout=15):
            self.calls.append((network, path, query))
            if path == '/image_pack/list':
                return LISTED
            if path == '/image_pack/import':
                return IMPORTED
            raise AssertionError(path)
        self.inbox.connectors = Mock(request=request)

        def mx(path, method='GET', body=None, timeout=15):
            if method == 'GET' and path.endswith('/state'):
                return []
            self.sent.append((path, method, body)); return {'event_id': '$e%d' % len(self.sent)}
        self.inbox.mx = mx

    def get(self, path):
        return self.inbox.dispatch('GET', '/api/unified/' + path, {}, {})

    def send(self, identity, payload):
        return self.inbox.dispatch('POST', '/api/unified/people/%s/send' % identity['person_id'], payload, {})

    def test_lists_only_the_owners_line_sticker_packs(self):
        self.assertEqual(self.get('picker/line-stickers'), {'packs': [{'id': '11537', 'title': 'Brown & Cony'}, {'id': '789', 'title': 'Moving Sally'}]})
        self.get('picker/line-stickers')
        self.assertEqual(len(self.calls), 1, 'the list is kept for a while, not asked of LINE on every open')

    def test_switch_off_or_no_line_gives_no_packs_and_never_an_error(self):
        self.on.clear()
        self.assertEqual(self.get('picker/line-stickers'), {'packs': []})
        self.assertEqual(self.calls, [], 'with the switch off LINE is never asked')
        with self.assertRaises(EngineError) as e:
            self.get('picker/line-stickers/11537')
        self.assertEqual(e.exception.code, 'not_found')
        self.on.add('line-stickers')

        def signed_out(*a, **k):
            raise EngineError('connector_not_configured', 'LINE is disabled', 409)
        self.inbox.connectors = Mock(request=signed_out)
        self.assertEqual(self.get('picker/line-stickers'), {'packs': []})
        del self.inbox.connectors
        self.assertEqual(self.get('picker/line-stickers'), {'packs': []}, 'a box without connectors has no LINE section')

    def test_a_pack_lists_its_stickers_in_order_and_loads_from_line_once(self):
        r = self.get('picker/line-stickers/11537')
        self.assertEqual(r['title'], 'Brown & Cony')
        self.assertEqual([s['id'] for s in r['stickers']], ['line-52002734', 'line-52002735'])
        self.assertEqual(r['stickers'][0], {'id': 'line-52002734', 'emoji': '', 'thumb': True, 'mime': 'image/png', 'w': 370, 'h': 320})
        self.assertNotIn('mxc://', json.dumps(r))
        self.assertEqual(self.calls, [('line', '/image_pack/import', {'pack_url': PACK})])
        # A restart keeps the pack: LINE's files are not loaded into the homeserver again.
        again = UnifiedInbox(self.tmp.name, Mock()); again.switches = self.inbox.switches
        again.connectors = Mock(request=Mock(side_effect=AssertionError('asked LINE again')))
        self.assertEqual(again.dispatch('GET', '/api/unified/picker/line-stickers/11537', {}, {})['stickers'], r['stickers'])
        with self.assertRaises(EngineError):
            self.get('picker/line-stickers/..%2Fx')

    def test_a_pack_line_does_not_send_says_try_again(self):
        def refused(*a, **k):
            raise EngineError('upstream_rejected', 'not owned', 502)
        self.inbox.connectors = Mock(request=refused)
        with self.assertRaises(EngineError) as e:
            self.get('picker/line-stickers/11537')
        self.assertEqual((e.exception.code, e.exception.message), ('upstream_unavailable', 'LINE did not send that pack. Try again.'))
        self.inbox.connectors = Mock(request=lambda *a, **k: {'images': {}})
        with self.assertRaises(EngineError):
            self.get('picker/line-stickers/11537')
        self.assertFalse((Path(self.tmp.name) / 'unified' / 'line-stickers.json').exists() and
                         '11537' in (Path(self.tmp.name) / 'unified' / 'line-stickers.json').read_text())

    def test_in_a_line_chat_it_goes_as_a_native_line_sticker(self):
        self.get('picker/line-stickers/11537')
        r = self.send(self.line, {'pick': 'line-52002734', 'client_id': 'wclient0907'})
        path, _, body = self.sent[-1]
        self.assertTrue(path.endswith('/send/m.sticker/wclient0907'))
        self.assertEqual(body['url'], 'mxc://messenger.internal/l52002734')
        self.assertEqual(body['info']['fi.mau.bridged_sticker'], {'network': 'line', 'id': '52002734', 'pack_url': PACK})
        self.assertEqual(r['message']['msgtype'], 'm.sticker')
        self.assertEqual(len(self.calls), 1, 'sending needs no second call to LINE')

    def test_in_a_telegram_chat_it_goes_as_a_sticker_without_the_line_reference(self):
        self.get('picker/line-stickers/11537')
        self.send(self.tg, {'pick': 'line-52002735', 'client_id': 'wclient0908'})
        path, _, body = self.sent[-1]
        self.assertTrue(path.endswith('/send/m.sticker/wclient0908'))
        self.assertEqual((body['url'], body['info']['mimetype']), ('mxc://messenger.internal/l52002735', 'image/png'))
        self.assertNotIn('fi.mau.bridged_sticker', body['info'])

    def test_preview_is_the_homeservers_still_thumbnail(self):
        self.get('picker/line-stickers/11537')
        seen = []
        self.inbox.media_blob = lambda mxc, mime, name, **kw: seen.append((mxc, mime, kw)) or Blob(Path(self.tmp.name), mime, name)
        self.get('picker/media/line-52002734')
        self.assertEqual(seen, [('mxc://messenger.internal/l52002734', 'image/png', {'thumb': True})])


if __name__ == '__main__':
    unittest.main()
