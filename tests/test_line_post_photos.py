"""Photos in LINE posts (issue 728).

A LINE post a contact shares into a chat (not an album update) used to arrive as a text-only notice. The patched LINE
bridge (plumbing/line-own-read-sync.patch, post_previews.go) now sends the post's photos as images: the first carries
the post text as its caption (body != filename) and, from two photos on, each carries org.wizard.line.album
{id: post-<LINE message id>, index, count}. These tests feed that exact shape to the inbox: one album, text kept.
"""
import json
import pathlib
import tempfile
import unittest
from unittest.mock import Mock

from unified import UnifiedInbox

MARKER = 'org.wizard.line.album'
ROOT = pathlib.Path(__file__).resolve().parents[1]


class LinePostPhotoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.inbox = UnifiedInbox(self.tmp.name, Mock())
        self.inbox.mx = Mock(return_value={'event_id': '$receipt'})
        self.identity = self.inbox.store.identity('line', '!line:test', 'Agent')
        self.inbox.owner = '@owner:test'

    def part(self, key, index, count, caption=None):
        name = 'post-image-%d.jpg' % (index + 1)
        content = {'msgtype': 'm.image', 'body': caption or name, 'filename': name,
                   'url': 'mxc://line/' + key.strip('$'), 'info': {'mimetype': 'image/jpeg', 'size': 4}}
        if count > 1:
            content[MARKER] = {'id': 'post-644239773993271552', 'index': index, 'count': count}
        return {'type': 'm.room.message', 'event_id': key, 'sender': '@line_agent:test',
                'origin_server_ts': 1765300000000 + index, 'content': content}

    def test_post_photos_show_as_one_album_with_the_post_text(self):
        caption = 'LINE post\n\n3BR condo, 45 sqm\nNear BTS'
        for key, index in [('$p2', 1), ('$p1', 0), ('$p3', 2)]:
            self.inbox.ingest(self.identity, {}, self.part(key, index, 3, caption if index == 0 else None))
        rows = self.inbox.album_rows('$p3')
        self.assertEqual([r['id'] for r in rows], ['$p1', '$p2', '$p3'])
        self.assertEqual({r['album'] for r in rows}, {'line:post-644239773993271552'})
        self.assertEqual(rows[0]['original'], caption)
        self.assertEqual([r['original'] for r in rows[1:]], ['', ''])

    def test_single_post_photo_keeps_its_caption_and_stays_alone(self):
        self.inbox.ingest(self.identity, {}, self.part('$one', 0, 1, 'LINE note\n\nUnit B'))
        row = self.inbox.row('$one')
        self.assertFalse(row['album'])
        self.assertEqual((row['msgtype'], row['original']), ('m.image', 'LINE note\n\nUnit B'))

    def test_bridge_patch_and_pin_carry_the_post_photos(self):
        patch = (ROOT / 'plumbing/line-own-read-sync.patch').read_text()
        self.assertIn('pkg/connector/handlers/post_previews.go', patch)
        self.assertIn('"post-" + data.ID', patch)
        line = json.loads((ROOT / 'plumbing/connectors-provenance.json').read_text())['line']
        self.assertIn('issue 728', line['patches'][0]['purpose'])


if __name__ == '__main__':
    unittest.main()
