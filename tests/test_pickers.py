"""Composer pickers (Emoji / GIFs / Stickers): server side. The Telegram bridge's picker routes and Matrix are mocked."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import EngineError
from unified import Blob, UnifiedInbox, message_parts, pick_form
from switches import SwitchStore
from connectors import Connectors

STICKER = {'id': '-77', 'kind': 'sticker', 'emoji': '😺', 'mime': 'image/webp', 'w': 512, 'h': 512, 'thumb': 'mxc://messenger.internal/t1', 'thumb_mime': 'image/webp'}
GIF = {'id': '42', 'kind': 'gif', 'mime': 'video/mp4', 'w': 320, 'h': 180, 'duration': 2000, 'thumb': 'mxc://messenger.internal/t2'}


class PickerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.inbox = UnifiedInbox(self.tmp.name, Mock())
        self.tg = self.inbox.store.identity('telegram', '!tg', 'Zoe')
        self.wa = self.inbox.store.identity('whatsapp', '!wa', 'Bram')
        self.calls, self.sent = [], []

        def provision(path, method='GET', body=None, query=None, timeout=65):
            self.calls.append((path, query))
            if path == '/wizard/stickers':
                return {'recent': [STICKER, {'id': 'x;rm', 'thumb': 'javascript:1'}], 'favorites': [], 'packs': [{'short_name': 'Cats', 'title': 'Cats', 'count': 3}, {'short_name': '../x'}]}
            if path == '/wizard/gifs':
                return {'items': [GIF], 'next_offset': ''}
            if path == '/wizard/prepare/sticker/-77':
                return {'url': 'mxc://messenger.internal/full1', 'emoji': '😺', 'info': {'mimetype': 'image/webp', 'w': 256, 'h': 256, 'secret': 'x',
                        'fi.mau.bridged_sticker': {'network': 'telegram', 'id': '-77', 'pack_url': 'https://t.me/addstickers/Cats'}}}
            if path == '/wizard/prepare/gif/42':
                return {'url': 'mxc://messenger.internal/full2', 'info': {'mimetype': 'video/mp4', 'w': 320, 'h': 180, 'fi.mau.gif': True}}
            raise AssertionError(path)
        self.inbox.provision = provision

        self.features = {}  # room -> com.beeper.room_features content (issue 855)

        def mx(path, method='GET', body=None, timeout=15):
            if method == 'GET' and path.endswith('/state'):
                room = path.split('/')[2].replace('%21', '!')
                return [{'type': 'com.beeper.room_features', 'state_key': '', 'content': self.features[room]}] if room in self.features else []
            self.sent.append((path, method, body)); return {'event_id': '$e%d' % len(self.sent)}
        self.inbox.mx = mx

    def get(self, path):
        return self.inbox.dispatch('GET', '/api/unified/' + path, {}, {})

    def send(self, identity, payload):
        return self.inbox.dispatch('POST', '/api/unified/people/%s/send' % identity['person_id'], payload, {})

    def test_lists_hide_mxc_and_reject_bad_items(self):
        r = self.get('picker/stickers')
        self.assertEqual(r['recent'], [{'id': 'sticker-n77', 'emoji': '😺', 'thumb': True, 'mime': 'image/webp', 'w': 512, 'h': 512}])
        self.assertEqual([p['id'] for p in r['packs']], ['Cats'])
        self.assertNotIn('mxc://', repr(r))
        g = self.inbox.dispatch('GET', '/api/unified/picker/gifs', {}, {'q': ['  cats  ']})
        self.assertEqual(g['items'][0]['id'], 'gif-42')
        self.assertEqual(self.calls[-1], ('/wizard/gifs', {'q': 'cats'}))
        with self.assertRaises(EngineError):
            self.get('picker/stickers/..%2Fx')

    def test_sticker_sends_m_sticker_with_bridged_reference(self):
        self.get('picker/stickers')
        r = self.send(self.tg, {'pick': 'sticker-n77', 'client_id': 'wclient0001'})
        path, method, body = self.sent[-1]
        self.assertTrue(path.endswith('/send/m.sticker/wclient0001'))
        self.assertEqual(body['url'], 'mxc://messenger.internal/full1')
        self.assertEqual(body['info']['fi.mau.bridged_sticker']['pack_url'], 'https://t.me/addstickers/Cats')
        self.assertNotIn('secret', body['info'])
        self.assertEqual(r['message']['msgtype'], 'm.sticker')
        again = self.send(self.tg, {'pick': 'sticker-n77', 'client_id': 'wclient0001'})
        self.assertEqual((len(self.sent), again['event_id']), (1, r['event_id']), 'same client id never sends twice')

    def test_gif_sends_looping_video_flagged_gif(self):
        self.get('picker/gifs')
        r = self.send(self.tg, {'pick': 'gif-42', 'client_id': 'wclient0002', 'reply_to': None})
        path, _, body = self.sent[-1]
        self.assertIn('/send/m.room.message/', path)
        self.assertEqual((body['msgtype'], body['info']['fi.mau.gif'], body['url']), ('m.video', True, 'mxc://messenger.internal/full2'))
        self.assertTrue(r['message']['media']['gif'])

    def test_picks_are_telegram_only_and_must_be_fresh(self):
        self.get('picker/gifs')
        with self.assertRaises(EngineError) as e:
            self.send(self.wa, {'pick': 'gif-42', 'client_id': 'wclient0003'})
        self.assertEqual(e.exception.code, 'pick_unsupported')
        with self.assertRaises(EngineError) as e:
            self.send(self.tg, {'pick': 'gif-999', 'client_id': 'wclient0004'})
        self.assertEqual(e.exception.code, 'pick_expired')
        self.assertEqual(self.sent, [])

    def test_video_sticker_renders_as_looping_sticker(self):
        kind, _, media, _ = message_parts({'type': 'm.sticker', 'content': {'url': 'mxc://a/b', 'body': '😺', 'info': {'mimetype': 'video/webm', 'w': 512, 'h': 512}}})
        self.assertEqual((kind, media['sticker']), ('m.video', True))

    def test_picker_reads_carry_query_but_writes_never_do(self):
        manager = Connectors.__new__(Connectors)
        manager.owner, seen = '@owner:messenger.internal', []
        manager.config = lambda network: ('http://bridge', 'x' * 20)
        manager.reader = lambda base, path, method, body, token, timeout: seen.append((path, timeout)) or {}
        manager.writer = lambda **kw: seen.append((kw['path'], None)) or {}
        manager.request('telegram', '/wizard/gifs', query={'q': 'cat'}, timeout=55)
        manager.request('telegram', '/logout/all', 'POST', {}, query={'q': 'cat'})
        self.assertEqual(seen[0], ('/_matrix/provision/v3/wizard/gifs?q=cat&user_id=%40owner%3Amessenger.internal', 55))
        self.assertNotIn('q=cat', seen[1][0])


    # ---------- Issue 855 (switch gifs-everywhere): Telegram GIFs and stickers in every chat ----------
    def everywhere(self):
        self.inbox.switches = SwitchStore(); self.inbox.switches.set('gifs-everywhere', True)
        self.get('picker/stickers'); self.get('picker/gifs')

    def test_switch_on_sends_a_gif_to_whatsapp_as_a_looping_gif_without_the_telegram_reference(self):
        self.everywhere()
        r = self.send(self.wa, {'pick': 'gif-42', 'client_id': 'wclient0010'})
        path, _, body = self.sent[-1]
        self.assertIn('!wa', path.replace('%21', '!')); self.assertIn('/send/m.room.message/wclient0010', path)
        self.assertEqual((body['msgtype'], body['url'], body['filename']), ('m.video', 'mxc://messenger.internal/full2', 'gif.mp4'))
        self.assertTrue(body['info']['fi.mau.gif'] and body['info']['fi.mau.loop'] and body['info']['fi.mau.no_audio'])
        self.assertTrue(r['message']['media']['gif'])

    def test_switch_on_sends_a_sticker_to_whatsapp_as_a_real_sticker(self):
        self.everywhere()
        r = self.send(self.wa, {'pick': 'sticker-n77', 'client_id': 'wclient0011'})
        path, _, body = self.sent[-1]
        self.assertTrue(path.endswith('/send/m.sticker/wclient0011'))
        self.assertEqual(body['url'], 'mxc://messenger.internal/full1')
        self.assertNotIn('fi.mau.bridged_sticker', body['info'])
        self.assertNotIn('secret', body['info'])
        self.assertEqual(r['message']['msgtype'], 'm.sticker')

    def test_a_chat_that_takes_no_stickers_gets_the_picture(self):
        self.everywhere()
        self.features['!wa'] = {'file': {'m.image': {'mime_types': {'image/webp': 1, 'image/jpeg': 2}}, 'fi.mau.gif': {'mime_types': {'video/mp4': 2}}}}
        self.send(self.wa, {'pick': 'sticker-n77', 'client_id': 'wclient0012'})
        path, _, body = self.sent[-1]
        self.assertIn('/send/m.room.message/', path)
        self.assertEqual((body['msgtype'], body['filename']), ('m.image', 'sticker.webp'))

    def test_a_chat_that_takes_none_says_so_and_sends_nothing(self):
        self.everywhere()
        self.features['!wa'] = {'file': {'m.file': {'mime_types': {'*/*': 2}}}}
        with self.assertRaises(EngineError) as e:
            self.send(self.wa, {'pick': 'gif-42', 'client_id': 'wclient0013'})
        self.assertEqual(e.exception.code, 'pick_unsupported'); self.assertIn('GIF', e.exception.message)
        self.assertEqual(self.sent, [])

    def test_telegram_chats_are_unchanged_with_the_switch_on(self):
        self.everywhere()
        self.send(self.tg, {'pick': 'sticker-n77', 'client_id': 'wclient0014'})
        self.assertEqual(self.sent[-1][2]['info']['fi.mau.bridged_sticker']['network'], 'telegram')

    def test_pick_form_follows_the_rooms_file_features(self):
        sticker_ok = {'m.sticker': {'mime_types': {'image/webp': 2, 'image/png': 2}}, 'm.image': {'mime_types': {'image/*': 1}}}
        self.assertEqual(pick_form(sticker_ok, 'signal', 'sticker', 'image/webp'), ('sticker', False))
        self.assertEqual(pick_form(sticker_ok, 'signal', 'sticker', 'video/webm', 'image/webp'), ('sticker', True), 'a video sticker goes as its still')
        self.assertEqual(pick_form({'m.video': {'mime_types': {'video/mp4': 2}}}, 'slack', 'gif', 'video/mp4'), ('video', False))
        self.assertEqual(pick_form({'m.image': {'mime_types': {'image/gif': 2}}}, 'slack', 'gif', 'image/gif'), ('image', False))
        self.assertIsNone(pick_form({'m.sticker': {'mime_types': {'image/webp': -2}}}, 'x', 'sticker', 'image/webp'))
        # A bridge that publishes nothing: stickers where mautrix takes them, a picture elsewhere, the still for webm.
        self.assertEqual(pick_form(None, 'whatsapp', 'sticker', 'image/webp'), ('sticker', False))
        self.assertEqual(pick_form(None, 'instagram', 'sticker', 'image/webp'), ('image', False))
        self.assertEqual(pick_form(None, 'whatsapp', 'sticker', 'video/webm', 'image/jpeg'), ('sticker', True))
        self.assertEqual(pick_form(None, 'linkedin', 'gif', 'video/mp4'), ('gif', False))

    def test_wizard_chat_sends_the_file_named_as_a_gif_or_sticker(self):
        self.everywhere()
        wiz = self.inbox.store.identity('messenger', 'ab' * 32, 'Ann')
        src = Path(self.tmp.name) / 'cached'; src.write_bytes(b'RIFF0000WEBPVP8 ' + b'x' * 64)
        self.inbox.media_blob = lambda mxc, mime, name, **kw: Blob(src, mime, name)
        seen = []
        def send_media(group, payload):
            seen.append([Path(x).name for x in payload['paths']] + [Path(x).read_bytes() == src.read_bytes() for x in payload['paths']])
            return {'message_ids': ['cd' * 32], 'published': True, 'attachments': [{'sha256': 'ef' * 32}]}
        self.inbox.engine.send_media = send_media
        r = self.send(wiz, {'pick': 'sticker-n77', 'client_id': 'wclient0015'})
        self.assertEqual(seen, [['sticker.webp', True]])
        self.assertEqual((r['message']['msgtype'], r['message']['media'].get('sticker')), ('m.sticker', True))
        self.assertFalse(list((Path(self.tmp.name)).rglob('pick-*')), 'the copy for the engine is removed')

    def test_a_received_wizard_gif_is_a_gif(self):
        wiz = self.inbox.store.identity('messenger', 'ab' * 32, 'Ann')
        event = self.inbox.store_marmot('12' * 32, wiz, 'cd' * 32, False, '', 1, [{'sha256': 'ef' * 32, 'mime': 'video/mp4', 'filename': 'gif.mp4', 'video': True}])
        row = self.inbox.row(event)
        self.assertEqual((row['msgtype'], row['media'].get('gif')), ('m.video', True))

    def test_no_telegram_says_how_to_get_gifs_only_with_the_switch_on(self):
        def gone(*a, **k):
            raise EngineError('upstream_rejected', 'Upstream rejected the request (M_FORBIDDEN)', 502)
        self.inbox.provision = gone
        with self.assertRaises(EngineError) as e:
            self.get('picker/gifs')
        self.assertEqual(e.exception.code, 'upstream_rejected')
        self.inbox.switches = SwitchStore(); self.inbox.switches.set('gifs-everywhere', True)
        with self.assertRaises(EngineError) as e:
            self.get('picker/gifs')
        self.assertEqual(e.exception.code, 'telegram_needed'); self.assertIn('Connect Telegram', e.exception.message)


if __name__ == '__main__':
    unittest.main()
