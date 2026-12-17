"""Issue 879: Edit and Delete for everyone on my own messages in Wizard-to-Wizard (Marmot) chats.

Both go to the engine (Messages.Edit / Messages.Delete); the inbox row changes the way the mirror will list it, so the
next mirror read changes nothing. The mirror also carries the other side's later edits and deletes into rows it
already stored. Bridged (Matrix) chats keep their own edit/redact path.
"""
import tempfile
import time
import unittest
from unittest.mock import Mock

from unified import UnifiedInbox, marmot_target

OWNER, PEER = '11' * 32, 'a1' * 32
GROUP = 'cd' * 32
MINE, THEIRS, PHOTO = '01' * 32, '02' * 32, '03' * 32


class Engine:
    """The engine's materialized timeline: edit -> new text + edited, delete -> tombstone (engine.timeline_row)."""
    def __init__(self):
        now = time.time()
        self.calls = []
        self.rows = {
            MINE: {'message_id': MINE, 'group_id': GROUP, 'author': OWNER, 'direction': 'sent', 'text': 'Lunch at noon?', 'created_at': now - 90},
            THEIRS: {'message_id': THEIRS, 'group_id': GROUP, 'author': PEER, 'direction': 'received', 'text': 'Typo here', 'created_at': now - 60},
            PHOTO: {'message_id': PHOTO, 'group_id': GROUP, 'author': OWNER, 'direction': 'sent', 'text': '', 'created_at': now - 30,
                    'attachments': [{'mime': 'image/png', 'filename': 'a.png', 'sha256': 'e' * 64}, {'mime': 'image/png', 'filename': 'b.png', 'sha256': 'f' * 64}]},
        }
    def status(self): return {'state': 'ready'}
    def identity(self): return {'identity': {'account_id': OWNER, 'npub': 'npub1owner', 'display_name': 'Owner'}}
    def dms(self): return {'dms': [{'group_id': GROUP, 'name': '', 'members': [{'member_id': PEER, 'display_name': 'Ana Wizard'}, {'member_id': OWNER}]}]}
    def messages(self, group, limit=100, **k): return {'messages': [dict(r) for r in self.rows.values()]}
    def edit(self, group, payload):
        self.calls.append(('edit', group, dict(payload)))
        self.rows[payload['message_id']].update(text=payload['text'], edited=True)
        return {'published': True}
    def delete(self, group, payload):
        self.calls.append(('delete', group, dict(payload)))
        self.rows[payload['message_id']].update(text='', deleted=True, attachments=[])
        return {'published': True}


class WizardEdit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.engine = Engine()
        self.inbox = UnifiedInbox(tmp.name, self.engine)
        self.inbox.mx = Mock(side_effect=AssertionError('no Matrix call for a Wizard chat'))
        self.inbox.marmot()

    def row(self, mid):
        return self.inbox.row('messenger:' + mid)

    def test_target_is_the_engine_message_id(self):
        self.assertEqual(marmot_target('messenger:' + PHOTO + '#photo:01'), PHOTO)

    def test_edit_goes_to_the_engine_and_the_mirror_changes_nothing(self):
        out = self.inbox.edit('messenger:' + MINE, {'text': 'Lunch at 1?'})
        self.assertEqual(self.engine.calls, [('edit', GROUP, {'message_id': MINE, 'text': 'Lunch at 1?'})])
        self.assertEqual((out['message']['original'], out['message']['edited']), ('Lunch at 1?', 1))
        seq = self.row(MINE)['seq']
        self.inbox.marmot()
        self.assertEqual(self.row(MINE)['seq'], seq)

    def test_delete_for_everyone_goes_to_the_engine_once_for_a_whole_photo_message(self):
        out = self.inbox.delete('messenger:' + PHOTO + '#photo:01', {'everyone': True})
        self.assertEqual(self.engine.calls, [('delete', GROUP, {'message_id': PHOTO})])
        self.assertTrue(all(r['deleted'] for r in out['messages']))
        self.assertTrue(self.row(PHOTO)['deleted'])
        seq = self.row(PHOTO)['seq']
        self.inbox.marmot()  # the mirror's tombstone neither brings it back nor bumps it
        self.assertEqual((self.row(PHOTO)['deleted'], self.row(PHOTO)['seq']), (1, seq))

    def test_delete_for_me_stays_on_this_box(self):
        self.inbox.delete('messenger:' + MINE, {})
        self.assertEqual(self.engine.calls, [])
        self.assertTrue(self.row(MINE)['deleted'])

    def test_incoming_and_photos_are_not_editable(self):
        for mid, payload in ((THEIRS, {'text': 'x'}), (PHOTO, {'text': 'x'})):
            with self.assertRaises(Exception) as caught:
                self.inbox.edit('messenger:' + mid, payload)
            self.assertEqual(getattr(caught.exception, 'code', None), 'not_editable')
        with self.assertRaises(Exception) as caught:
            self.inbox.delete('messenger:' + THEIRS, {'everyone': True})
        self.assertEqual(getattr(caught.exception, 'code', None), 'not_deletable')
        self.assertEqual(self.engine.calls, [])

    def test_the_other_sides_edit_and_delete_reach_this_box(self):
        self.engine.rows[THEIRS].update(text='Typo fixed', edited=True)
        self.inbox.marmot()
        self.assertEqual((self.row(THEIRS)['original'], self.row(THEIRS)['edited']), ('Typo fixed', 1))
        seq = self.row(THEIRS)['seq']
        self.inbox.marmot()
        self.assertEqual(self.row(THEIRS)['seq'], seq)
        self.engine.rows[THEIRS].update(text='', deleted=True)
        self.inbox.marmot()
        self.assertTrue(self.row(THEIRS)['deleted'])
        self.assertEqual(self.row(THEIRS)['original'], '')

    def test_bridged_edit_keeps_its_matrix_path(self):
        self.inbox.mx = Mock(return_value={'event_id': '$e'})
        self.inbox.room = lambda address: 'rooms/' + address
        alice = self.inbox.store.identity('telegram', '!alice', 'Alice')
        self.inbox.store.add_message('$a', alice, '@me', True, 'hi', int(time.time() * 1000))
        self.inbox.edit('$a', {'text': 'hello'})
        self.assertIn('m.replace', str(self.inbox.mx.call_args))
        self.assertEqual(self.engine.calls, [])


if __name__ == '__main__':
    unittest.main()
