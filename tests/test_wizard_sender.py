"""Issue 839: a Wizard-to-Wizard chat names the other side, never their raw 64-hex public key.

The Marmot mirror stores the engine's `author` (the peer's public key) as a message's sender. Every sender Messenger
hands out (thread rows, reply quotes, the chat list's last line) shows the chat's Wizard profile name, then the saved
contact name, then a short key; other networks and the owner's own lines are untouched.
"""
import tempfile
import time
import unittest

from unified import UnifiedInbox, wizard_sender

PEER, OTHER = 'a1' * 32, 'b2' * 32
GROUP = 'cd' * 32


class Engine:
    def __init__(self, dms, lines): self.dms_, self.lines = dms, lines
    def status(self): return {'state': 'ready'}
    def identity(self): return {'identity': {'account_id': '11' * 32, 'npub': 'npub1owner', 'display_name': 'Owner'}}
    def dms(self): return {'dms': self.dms_}
    def messages(self, group, limit=100, **k): return {'messages': self.lines}


def line(mid, author, text, reply=None, direction='received'):
    return {'message_id': mid * 64, 'group_id': GROUP, 'author': author, 'author_name': '', 'direction': direction, 'text': text,
            'created_at': time.time() - 60, 'attachments': []}


class WizardSenderName(unittest.TestCase):
    def test_helper(self):
        self.assertEqual(wizard_sender('messenger', PEER, 'Ana Wizard', 'Ana'), 'Ana Wizard')
        self.assertEqual(wizard_sender('messenger', PEER, 'Messages contact', 'Ana Smith'), 'Ana Smith')
        self.assertEqual(wizard_sender('messenger', PEER, 'Messages contact', OTHER), 'Wizard a1a1…a1a1')
        self.assertEqual(wizard_sender('messenger', PEER, '', None), 'Wizard a1a1…a1a1')
        self.assertEqual(wizard_sender('whatsapp', PEER, 'Ana'), PEER)  # only Wizard chats
        self.assertEqual(wizard_sender('messenger', 'Ana', 'Ben'), 'Ana')  # a name stays as it is

    def inbox(self, name):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        dm = {'group_id': GROUP, 'name': '', 'members': [{'member_id': PEER, 'display_name': name}, {'member_id': '11' * 32}]}
        engine = Engine([dm], [line('1', PEER, 'Hi from my Wizard'), line('2', OTHER, 'From a new key'), line('3', '11' * 32, 'mine', direction='sent')])
        inbox = UnifiedInbox(tmp.name, engine)
        inbox.marmot()
        identity = inbox.store.identity('messenger', GROUP, name or 'Messages contact')
        return inbox, identity

    def test_thread_and_list_name_the_peer(self):
        inbox, identity = self.inbox('Ana Wizard')
        with inbox.store.db() as db:  # the stored row keeps the key (edits, albums and dedupe match on it)
            self.assertEqual(db.execute("SELECT sender FROM message WHERE id=?", ('messenger:' + '1' * 64,)).fetchone()[0], PEER)
        rows = inbox.store.messages(identity['person_id'])
        self.assertEqual([m['sender'] for m in rows], ['Ana Wizard', 'Ana Wizard', 'You'])
        self.assertEqual(inbox.row('messenger:' + '1' * 64)['sender'], 'Ana Wizard')
        person = next(p for p in inbox.store.people('person') if p['id'] == identity['person_id'])
        self.assertEqual(person['last']['sender'], 'You')
        # A reply quoting the peer's line names them too.
        inbox.store.add_message('messenger:' + '4' * 64, identity, PEER, False, 'Replying', int(time.time() * 1000), reply_to='messenger:' + '1' * 64)
        quoted = inbox.row('messenger:' + '4' * 64)
        self.assertEqual((quoted['sender'], quoted['reply']['sender']), ('Ana Wizard', 'Ana Wizard'))
        person = next(p for p in inbox.store.people('person') if p['id'] == identity['person_id'])
        self.assertEqual(person['last']['sender'], 'Ana Wizard')

    def test_saved_contact_name_then_short_key(self):
        inbox, identity = self.inbox('')
        self.assertEqual(identity['label'], 'Messages contact')
        self.assertEqual(inbox.store.messages(identity['person_id'])[0]['sender'], 'Wizard a1a1…a1a1')
        with inbox.store.db() as db:
            db.execute('UPDATE person SET display_name=?,name_locked=1 WHERE id=?', ('Ana Smith', identity['person_id']))
        self.assertEqual(inbox.store.messages(identity['person_id'])[0]['sender'], 'Ana Smith')


if __name__ == '__main__':
    unittest.main()
