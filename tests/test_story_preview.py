"""Issue 731: Instagram story captions reach the chat list whole. Only disposable synthetic rooms and events."""
import json
import tempfile
import unittest
from unittest.mock import Mock
from unified import UnifiedInbox, preview_text

KAY = '@instagram_1789:messenger.internal'
OWNER = '@owner:messenger.internal'
STORY = 'https://www.instagram.com/stories/kay.with.a.long.username/3771234567890123456'
SHARE = '[%s](%s?utm_source=ig_story_item_share&igsh=MWx1bWl2c2V3Z3Y4bQ==)' % (STORY, STORY)
REPLY = "> Replied to @owner's story\n\n[%s](%s?utm_source=ig_story_item_share)" % (STORY, STORY)


class StoryPreview(unittest.TestCase):
    def test_story_captions_stay_whole_other_text_is_cut_at_140(self):
        self.assertGreater(len(SHARE), 140)
        self.assertEqual(preview_text(SHARE), SHARE)
        self.assertEqual(preview_text(REPLY), REPLY)
        self.assertEqual(preview_text("> Reacted to @owner's story\n\n" + SHARE), "> Reacted to @owner's story\n\n" + SHARE)
        self.assertEqual(preview_text('x' * 300), 'x' * 140)
        self.assertEqual(preview_text('look ' + SHARE), ('look ' + SHARE)[:140])  # only a bare story caption
        self.assertEqual(preview_text(SHARE + ' and more ' + 'y' * 200), (SHARE + ' and more ' + 'y' * 200)[:140])
        self.assertEqual(preview_text('[%s](%s)' % ('https://example.com/' + 'a' * 150, 'https://example.com/')), ('[%s](%s)' % ('https://example.com/' + 'a' * 150, 'https://example.com/'))[:140])
        self.assertEqual(preview_text(''), '')

    def test_list_last_text_of_a_video_story_share(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        engine = Mock(); engine.status.return_value = {'state': 'locked'}
        inbox = UnifiedInbox(tmp.name, engine); store = inbox.store
        self.addCleanup(lambda: store._conn.close() if store._conn else None)
        ident = store.identity('instagram', '!kay', 'Kay')
        meta = {'network': 'instagram', 'kind': 'person', 'label': 'Kay', 'names': {KAY: 'Kay'}}
        with store.db() as db:
            db.execute('INSERT INTO room_meta VALUES (?,?)', ('!kay', json.dumps(meta)))
        inbox.mx = Mock(return_value={'event_id': '$sent'})
        # What mautrix-meta v0.2611.0 sends for a shared video story: the story video, its file name and the XMA caption.
        inbox.ingest(ident, meta, {'event_id': '$share', 'type': 'm.room.message', 'sender': OWNER, 'origin_server_ts': 1000, 'content': {
            'msgtype': 'm.video', 'body': SHARE, 'filename': 'story.mp4', 'url': 'mxc://synthetic.invalid/v',
            'info': {'mimetype': 'video/mp4', 'w': 720, 'h': 1280, 'duration': 5000}}})
        last = store.people('person')[0]['last']
        self.assertEqual((last['text'], last['msgtype'], last['outgoing']), (SHARE, 'm.video', True))


if __name__ == '__main__':
    unittest.main()
