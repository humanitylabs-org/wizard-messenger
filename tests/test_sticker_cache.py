"""Issue 917: the sticker library is kept on the box (stickers-cache.json), answered at once also after a restart,
refreshed in the background and downloaded ahead (lists, every installed pack, every preview)."""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import EngineError
from unified import UnifiedInbox

STICKER = {'id': '-77', 'emoji': '😺', 'mime': 'image/webp', 'w': 512, 'h': 512, 'thumb': 'mxc://messenger.internal/t1'}
CAT = {'id': '5', 'emoji': '😂', 'mime': 'image/webp', 'thumb': 'mxc://messenger.internal/c5'}
LINE_URL = 'https://store.line.me/stickershop/product/'


class StickerCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name) / 'unified'; root.mkdir()
        (root / 'configuration.json').write_text(json.dumps({'telegram_configured': True}))
        self.calls, self.line_calls, self.previews = [], [], []
        self.packs = [{'short_name': 'Cats', 'title': 'Cats', 'count': 1}]
        self.inbox = self.make()

    def make(self):
        inbox = UnifiedInbox(self.tmp.name, Mock())

        def provision(path, method='GET', body=None, query=None, timeout=65):
            self.calls.append(path)
            if path == '/wizard/stickers':
                return {'recent': [STICKER], 'favorites': [], 'packs': self.packs}
            if path == '/wizard/stickers/Cats':
                return {'title': 'Cats', 'stickers': [CAT]}
            if path == '/wizard/stickers/Dogs':
                return {'title': 'Dogs', 'stickers': []}
            raise AssertionError(path)
        inbox.provision = provision

        def line_request(network, path, method='GET', body=None, txn_id='', query=None, timeout=15):
            self.line_calls.append(path)
            if path == '/image_pack/list':
                return [{'display_name': 'Sally', 'usage': ['sticker'], 'fi.mau.bridged_pack': {'network': 'line', 'url': LINE_URL + '789'}}]
            if path == '/image_pack/import':
                return {'pack': {'display_name': 'Sally'}, 'images': {'a': {'url': 'mxc://messenger.internal/l1', 'info': {
                    'mimetype': 'image/png', 'fi.mau.bridged_sticker': {'network': 'line', 'id': '52', 'pack_url': LINE_URL + '789'}}}}}
            raise AssertionError(path)
        inbox.connectors = Mock(request=line_request)
        inbox.media_blob = lambda mxc, mime, name, **k: self.previews.append((mxc, k.get('thumb', False))) or 'blob'
        later = []
        inbox.sticker_later = lambda key, job: later.append(key)
        inbox.later = later
        return inbox

    def get(self, inbox, path):
        return inbox.dispatch('GET', '/api/unified/' + path, {}, {})

    def test_list_and_pack_are_answered_from_the_box_copy_also_after_a_restart(self):
        first = self.get(self.inbox, 'picker/stickers')
        pack = self.get(self.inbox, 'picker/stickers/Cats')
        self.assertEqual(self.calls, ['/wizard/stickers', '/wizard/stickers/Cats'])
        self.assertEqual(self.get(self.inbox, 'picker/stickers'), first)
        self.assertEqual(len(self.calls), 2, 'a second open never asks Telegram while the owner waits')
        again = self.make()
        self.assertEqual(self.get(again, 'picker/stickers'), first)
        self.assertEqual(self.get(again, 'picker/stickers/Cats'), pack)
        self.assertEqual((len(self.calls), again.later), (2, []), 'after a restart the stored copy is answered at once')

    def test_a_stale_copy_is_answered_and_refreshed_in_the_background(self):
        self.get(self.inbox, 'picker/stickers')
        self.inbox.sticker_held()['tg']['/wizard/stickers']['at'] = time.time() - UnifiedInbox.STICKER_FRESH_SECONDS - 1
        self.assertEqual(self.get(self.inbox, 'picker/stickers')['recent'][0]['id'], 'sticker-n77')
        self.assertEqual((len(self.calls), self.inbox.later), (1, ['/wizard/stickers']))

    def test_without_telegram_the_copy_is_not_shown(self):
        self.get(self.inbox, 'picker/stickers')
        (Path(self.tmp.name) / 'unified' / 'configuration.json').write_text(json.dumps({'telegram_configured': False}))
        del self.inbox.provision  # the real one refuses without Telegram
        with self.assertRaises(EngineError) as raised:
            self.get(self.inbox, 'picker/stickers')
        self.assertEqual(raised.exception.code, 'telegram_needed')

    def test_a_preview_or_send_after_a_restart_finds_its_pick(self):
        self.get(self.inbox, 'picker/stickers/Cats')
        self.get(self.inbox, 'picker/line-stickers/789')
        again = self.make()
        self.assertEqual(self.get(again, 'picker/media/sticker-5'), 'blob')
        self.assertEqual(self.get(again, 'picker/media/line-52'), 'blob')
        self.assertEqual(self.previews, [('mxc://messenger.internal/c5', False), ('mxc://messenger.internal/l1', True)])
        with self.assertRaises(EngineError):
            self.get(again, 'picker/media/sticker-404')

    def test_an_unknown_pick_rebuilds_the_picks_once_per_copy(self):
        self.get(self.inbox, 'picker/stickers/Cats')
        again = self.make()
        calls = []
        restore = again.picks_restore
        again.picks_restore = lambda: (calls.append(1), restore())
        for _ in range(3):
            with self.assertRaises(EngineError):
                self.get(again, 'picker/media/sticker-404')
        self.assertEqual(self.get(again, 'picker/media/sticker-5'), 'blob')
        self.assertEqual(len(calls), 1, 'a bogus id asked again never rebuilds the picks again')
        again.sticker_fetch('/wizard/stickers')
        with self.assertRaises(EngineError):
            self.get(again, 'picker/media/sticker-404')
        self.assertEqual(len(calls), 2, 'a changed copy is restored again')

    def test_an_odd_bridge_answer_keeps_the_copy(self):
        self.get(self.inbox, 'picker/stickers/Cats')
        self.inbox.provision = lambda *a, **k: ['not', 'a', 'dict']
        with self.assertRaises(EngineError):
            self.inbox.sticker_fetch('/wizard/stickers')
        self.inbox.provision = lambda *a, **k: {'recent': []}
        self.inbox.sticker_fetch('/wizard/stickers')
        self.assertIn('/wizard/stickers/Cats', self.inbox.sticker_held()['tg'], 'no packs list: no pack is dropped')

    def test_a_pack_removed_on_telegram_is_dropped_from_the_copy(self):
        self.get(self.inbox, 'picker/stickers/Cats')
        self.packs = [{'short_name': 'Dogs', 'title': 'Dogs', 'count': 0}]
        self.inbox.sticker_fetch('/wizard/stickers')
        self.assertEqual(sorted(self.inbox.sticker_held()['tg']), ['/wizard/stickers'])

    def test_the_line_list_is_kept_across_a_restart_and_refreshed_in_the_background(self):
        self.assertEqual(self.get(self.inbox, 'picker/line-stickers'), {'packs': [{'id': '789', 'title': 'Sally'}]})
        again = self.make()
        self.assertEqual(self.get(again, 'picker/line-stickers'), {'packs': [{'id': '789', 'title': 'Sally'}]})
        self.assertEqual(self.line_calls, ['/image_pack/list'])
        again._line_list = (0, again._line_list[1])
        self.get(again, 'picker/line-stickers')
        self.assertEqual((self.line_calls, again.later), (['/image_pack/list'], ['line-list']))

    def test_warm_up_keeps_every_pack_and_downloads_every_preview(self):
        self.inbox.sticker_warm()
        self.assertEqual(self.calls, ['/wizard/stickers', '/wizard/stickers/Cats'])
        self.assertEqual(self.line_calls, ['/image_pack/list', '/image_pack/import'])
        self.assertEqual(sorted(self.previews), [('mxc://messenger.internal/c5', False), ('mxc://messenger.internal/l1', True),
                                                 ('mxc://messenger.internal/t1', False)])
        # The next round asks only for the list: the pack is fresh and its count is unchanged.
        self.inbox.sticker_warm()
        self.assertEqual(self.calls[2:], ['/wizard/stickers'])
        self.assertEqual(self.line_calls[2:], ['/image_pack/list'])
        # A pack whose count changed on Telegram is fetched again.
        self.packs = [{'short_name': 'Cats', 'title': 'Cats', 'count': 2}]
        self.inbox.sticker_warm()
        self.assertEqual(self.calls[3:], ['/wizard/stickers', '/wizard/stickers/Cats'])

    def test_too_many_picks_drop_gif_results_before_stickers(self):
        self.get(self.inbox, 'picker/stickers/Cats')
        self.inbox.PICKS_MAX = 3
        self.inbox.picker_items([{'id': str(n)} for n in range(4)], 'gif')
        self.inbox.picker_items([{'id': '9'}], 'gif')
        picks = self.inbox.picks
        self.assertIn('sticker-5', picks, 'a kept pack stays pickable while GIF results make room')
        self.assertEqual(sorted(picks), ['gif-9', 'sticker-5'])

    def test_warm_up_without_telegram_or_line_does_nothing(self):
        (Path(self.tmp.name) / 'unified' / 'configuration.json').write_text(json.dumps({'telegram_configured': False}))
        self.inbox.connectors = Mock(request=Mock(side_effect=EngineError('connector_not_configured', 'LINE is disabled', 409)))
        self.inbox.sticker_warm()
        self.assertEqual((self.calls, self.previews), ([], []))

    def test_background_refresh_runs_once_per_key(self):
        inbox = UnifiedInbox(self.tmp.name, Mock())
        gate, ran = __import__('threading').Event(), []
        inbox.sticker_later('k', lambda: (ran.append(1), gate.wait(2)))
        inbox.sticker_later('k', lambda: ran.append(2))
        gate.set()
        for _ in range(100):
            if not inbox._sticker_busy:
                break
            time.sleep(0.01)
        self.assertEqual(ran, [1])
        self.assertEqual(inbox._sticker_busy, set())


if __name__ == '__main__':
    unittest.main()
