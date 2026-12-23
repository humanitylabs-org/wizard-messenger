"""Issue 946: Telegram (and Signal) send formatting only in formatted_body; the box turns it into style ranges over the
plain words, for the bubble alone. Synthetic chats only: nothing leaves the process."""
import json
import tempfile
import unittest
from unittest.mock import Mock

from unified import UnifiedInbox, format_spans, with_format

PEER = '@telegram_946:messenger.internal'


def html(body, formatted, **extra):
    return dict({'msgtype': 'm.text', 'body': body, 'format': 'org.matrix.custom.html', 'formatted_body': formatted}, **extra)


ISSUE = html('This is italic, bold, gone, secret and run me now',
             'This is <em>italic</em>, <strong>bold</strong>, <del>gone</del>, <span data-mx-spoiler>secret</span> and <code>run me</code> now')


class Spans(unittest.TestCase):
    def test_the_issue_message(self):
        self.assertEqual(format_spans(ISSUE, ISSUE['body']),
                         [(8, 14, 'i', ''), (16, 20, 'b', ''), (22, 26, 's', ''), (28, 34, 'spoiler', ''), (39, 45, 'code', '')])

    def test_every_tag_in_the_allowlist_and_nothing_else(self):
        c = html('a b c d\nq\nx<1 link tag', '<u>a</u> <ins>b</ins> <s>c</s> <i>d</i><br/><blockquote>q</blockquote><br/>'
                 '<pre><code class="language-py">x&lt;1</code></pre> <a href="https://x.org/">link</a> <font color="red">tag</font>')
        self.assertEqual(format_spans(c, c['body']), [(0, 1, 'u', ''), (2, 3, 'u', ''), (4, 5, 's', ''), (6, 7, 'i', ''),
                                                      (8, 9, 'quote', ''), (10, 13, 'pre', ''), (14, 18, 'link', 'https://x.org/')])
        unsafe = html('click', '<a href="javascript:alert(1)">click</a>')
        self.assertEqual(format_spans(unsafe, 'click'), [], 'no style for an unsafe link, and no plain-text link either')

    def test_nothing_unless_the_words_are_the_plain_body(self):
        # WhatsApp keeps its markers in the body: the view's own marker rendering handles it.
        self.assertEqual(format_spans(html('*bold* x', '<strong>bold</strong> x'), '*bold* x'), [])
        self.assertEqual(format_spans(html('a b', '<em>a</em>'), 'a b'), [])
        self.assertEqual(format_spans(html('hi', 'hi'), 'hi'), [], 'no formatting at all')
        self.assertEqual(format_spans({'msgtype': 'm.text', 'body': 'hi', 'formatted_body': '<em>hi</em>'}, 'hi'), [], 'no HTML format declared')
        self.assertEqual(format_spans(html('hi', '<em>hi'), 'hi'), [(0, 2, 'i', '')], 'an unclosed tag runs to the end')

    def test_mentions_reply_fallbacks_emotes_and_emoji(self):
        # The pill's words may differ from the plain body (the bridge writes the display name).
        c = html('Hi John look', 'Hi <a href="https://matrix.to/#/@telegram_1:x">Johnny D</a> <em>look</em>')
        self.assertEqual(format_spans(c, c['body']), [(8, 12, 'i', '')])
        c = html('Hi Bob (WA) look', 'Hi <a href="https://matrix.to/#/@x:y">Bob (WA)</a> <em>look</em>')
        self.assertEqual(format_spans(c, c['body']), [(12, 16, 'i', '')], 'a pill spelled as in the body is taken whole')
        self.assertEqual(format_spans(html('x', '<mx-reply><blockquote>old</blockquote></mx-reply><em>x</em>'), 'x'), [(0, 1, 'i', '')])
        self.assertEqual(format_spans(html('wave', '<em>wave</em>', msgtype='m.emote'), '* wave'), [(2, 6, 'i', '')])
        c = html('\U0001F600 hi', '<img data-mx-emoticon src="mxc://x/y" alt="\U0001F600"/> <b>hi</b>')
        self.assertEqual(format_spans(c, c['body']), [(2, 4, 'b', '')])

    def test_offsets_follow_swapped_mention_names_in_utf16(self):
        c = html('\U0001F600 Hi Bob (WA), look', '\U0001F600 <strong>Hi <a href="https://matrix.to/#/@x:y">Bob (WA)</a></strong>, <em>look</em>')
        media = with_format(c, '\U0001F600 Hi @Robert, look', {'mentions': [1]})
        self.assertEqual(media, {'mentions': [1], 'format': [{'kind': 'b', 'start': 3, 'end': 13}, {'kind': 'i', 'start': 15, 'end': 19}]})

    def test_an_edit_without_formatting_clears_it_and_keeps_the_rest(self):
        self.assertEqual(with_format(html('a', 'a'), 'a', {'format': [{'kind': 'i'}], 'mxc': 'mxc://x'}), {'mxc': 'mxc://x'})
        self.assertIsNone(with_format(html('a', 'a'), 'a', {'format': []}))
        self.assertIsNone(with_format(html('a', 'a'), 'a', None))


class Inbox(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        engine = Mock()
        engine.status.return_value = {'state': 'locked'}
        self.inbox = UnifiedInbox(self.tmp.name, engine)
        self.inbox.matrix_token = lambda: 'x'
        self.ident = self.inbox.store.identity('telegram', '!tg', 'Miguel')
        self.meta = self.inbox.rooms['!tg'] = {'network': 'telegram', 'kind': 'person', 'label': 'Miguel', 'names': {PEER: 'Miguel'}}
        self.n = 0

    def event(self, content, eid=None):
        self.n += 1
        self.inbox.ingest(self.ident, self.meta, {'event_id': eid or '$m%d' % self.n, 'type': 'm.room.message', 'sender': PEER,
                                                  'origin_server_ts': 1000 * self.n, 'content': content})

    def rows(self):
        return {r['id']: r for r in self.inbox.store.messages(self.ident['person_id'])}

    def test_the_view_gets_the_ranges_and_plain_words(self):
        self.event(ISSUE, '$issue')
        row = self.rows()['$issue']
        self.assertEqual(row['original'], ISSUE['body'], 'the stored words stay plain (list, notifications, search, copy, quotes)')
        self.assertEqual([f['kind'] for f in row['format']], ['i', 'b', 's', 'spoiler', 'code'])
        self.assertIsNone(row['media'], 'a formatted text message is still a text message')
        people = self.inbox.store.people()
        self.assertEqual(next(p for p in people if p['id'] == self.ident['person_id'])['last']['text'], ISSUE['body'])

    def test_edits_keep_or_change_the_formatting(self):
        self.event(html('Plan for tonight', 'Plan for <em>tonight</em>'), '$plan')
        self.assertEqual(self.rows()['$plan']['format'], [{'kind': 'i', 'start': 9, 'end': 16}])
        edit = dict(html('* Plan for today', '* Plan for <em>today</em>'), **{
            'm.new_content': html('Plan for today', 'Plan for <strong>today</strong>'), 'm.relates_to': {'rel_type': 'm.replace', 'event_id': '$plan'}})
        self.event(edit)
        row = self.rows()['$plan']
        self.assertEqual((row['original'], row['edited'], row['format']), ('Plan for today', True, [{'kind': 'b', 'start': 9, 'end': 14}]))
        edit = {'msgtype': 'm.text', 'body': '* Plan for today', 'm.new_content': {'msgtype': 'm.text', 'body': 'Plan for today'},
                'm.relates_to': {'rel_type': 'm.replace', 'event_id': '$plan'}}
        self.event(edit)
        self.assertNotIn('format', self.rows()['$plan'], 'an edit that drops the formatting drops it')
        with self.inbox.store.db() as db:
            self.assertIsNone(db.execute('SELECT media FROM message WHERE id=?', ('$plan',)).fetchone()[0])

    def test_a_caption_edit_keeps_the_photo(self):
        photo = {'msgtype': 'm.image', 'body': 'nice day', 'filename': 'a.jpg', 'url': 'mxc://x/photo', 'info': {'mimetype': 'image/jpeg'},
                 'format': 'org.matrix.custom.html', 'formatted_body': '<em>nice</em> day'}
        self.event(photo, '$photo')
        self.assertEqual(self.rows()['$photo']['format'], [{'kind': 'i', 'start': 0, 'end': 4}])
        edit = {'msgtype': 'm.text', 'body': '* nice day!', 'm.relates_to': {'rel_type': 'm.replace', 'event_id': '$photo'},
                'm.new_content': html('nice day!', 'nice <u>day!</u>')}
        self.event(edit)
        row = self.rows()['$photo']
        with self.inbox.store.db() as db:
            media = json.loads(db.execute('SELECT media FROM message WHERE id=?', ('$photo',)).fetchone()[0])
        self.assertEqual((row['original'], row['format'], media['mxc']), ('nice day!', [{'kind': 'u', 'start': 5, 'end': 9}], 'mxc://x/photo'))

    def test_whatsapp_markers_are_left_to_the_view(self):
        self.event(html('An *important* note', 'An <strong>important</strong> note'), '$wa')
        self.assertNotIn('format', self.rows()['$wa'])


if __name__ == '__main__':
    unittest.main()
