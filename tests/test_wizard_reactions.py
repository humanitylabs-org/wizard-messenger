"""Issue 846: emoji reactions in Wizard-to-Wizard (Marmot) chats.

The Marmot mirror carries each message's reactions (engine.timeline_row) into the inbox, so the other side's
reactions show with their name; reacting goes to the engine. The real engine's React adds and its Unreact takes back
all of mine, so another emoji is sent only after mine is taken back (one per person, as on Telegram/WhatsApp).
"""
import tempfile
import time
import unittest
from unittest.mock import Mock

from unified import EngineError, UnifiedInbox, marmot_reactions

OWNER, PEER = '11' * 32, 'a1' * 32
GROUP, MID = 'cd' * 32, '01' * 32
ID = 'messenger:' + MID


class Engine:
    def __init__(self):
        self.by, self.calls, self.attachments = {}, [], []
    def status(self): return {'state': 'ready'}
    def identity(self): return {'identity': {'account_id': OWNER, 'npub': 'npub1owner', 'display_name': 'Owner'}}
    def dms(self): return {'dms': [{'group_id': GROUP, 'name': '', 'members': [{'member_id': PEER, 'display_name': 'Ana Wizard'}, {'member_id': OWNER}]}]}
    def messages(self, group, limit=100, **k):
        reactions = [{'key': k, 'count': len(v), 'mine': OWNER in v,
                      'reactors': [{'id': i, 'name': i, 'mine': i == OWNER, 'avatar': None} for i in v]} for k, v in self.by.items() if v]
        return {'messages': [{'message_id': MID, 'group_id': GROUP, 'author': PEER, 'direction': 'received', 'text': 'hi',
                              'created_at': time.time() - 60, 'reactions': reactions, 'attachments': self.attachments}]}
    def react(self, group, payload):
        # As the real engine (tester receipt on #846): React adds another, Unreact takes back all of mine.
        self.calls.append(payload)
        if payload.get('remove'):
            for v in self.by.values():
                while OWNER in v: v.remove(OWNER)
        elif OWNER not in self.by.setdefault(payload['emoji'], []):
            self.by[payload['emoji']].append(OWNER)
        return {'published': True}


class WizardReactions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.engine = Engine()
        self.inbox = UnifiedInbox(tmp.name, self.engine)
        self.inbox.mx = Mock(side_effect=AssertionError('no Matrix call for a Wizard chat'))
        self.inbox.marmot()

    def reactions(self, message_id=ID):
        return {r['key']: (r['count'], r['mine'], [u['name'] for u in r['reactors']]) for r in self.inbox.row(message_id)['reactions']}

    def test_peer_reaction_shows_with_name_and_goes_when_taken_back(self):
        self.engine.by = {'❤️': [PEER]}
        self.inbox.marmot()
        self.assertEqual(self.reactions(), {'❤️': (1, False, ['Ana Wizard'])})
        seq = self.inbox.row(ID)['seq']
        self.inbox.marmot()  # a re-read with nothing new changes nothing
        self.assertEqual(self.inbox.row(ID)['seq'], seq)
        self.engine.by = {}
        self.inbox.marmot()
        self.assertEqual(self.reactions(), {})

    def test_react_replace_and_remove_go_to_the_engine(self):
        self.assertEqual(self.inbox.reaction_choices(ID)['reactions'], True)
        self.assertEqual(self.inbox.reaction_choices(ID)['limit'], 1)
        out = self.inbox.react(ID, {'key': '👍'})
        self.assertEqual(self.engine.calls, [{'message_id': MID, 'emoji': '👍'}])
        self.assertEqual({r['key']: r['mine'] for r in out['message']['reactions']}, {'👍': True})
        self.inbox.marmot()  # the engine lists it the same way: no flicker, still mine
        self.assertEqual(self.reactions(), {'👍': (1, True, ['You'])})
        self.inbox.react(ID, {'key': '❤️'})  # another emoji replaces mine
        self.assertEqual(self.engine.calls[-2:], [{'message_id': MID, 'remove': True}, {'message_id': MID, 'emoji': '❤️'}])
        self.inbox.marmot()
        self.assertEqual(self.reactions(), {'❤️': (1, True, ['You'])})
        self.engine.by['❤️'].append(PEER); self.inbox.marmot()
        out = self.inbox.react(ID, {'key': '❤️'})  # the same emoji again takes mine back, the peer's stays
        self.assertEqual(self.engine.calls[-1], {'message_id': MID, 'remove': True})
        self.assertEqual({r['key']: (r['count'], r['mine']) for r in out['message']['reactions']}, {'❤️': (1, False)})
        self.inbox.marmot()
        self.assertEqual(self.reactions(), {'❤️': (1, False, ['Ana Wizard'])})

    def test_photo_message_reacts_on_its_marmot_id(self):
        self.engine.attachments = [{'mime': 'image/png', 'sha256': 'ab' * 32}, {'mime': 'image/png', 'sha256': 'ef' * 32}]
        self.inbox.marmot()
        self.inbox.react(ID + '#photo:01', {'key': '😂'})
        self.assertEqual(self.engine.calls, [{'message_id': MID, 'emoji': '😂'}])
        self.assertEqual(self.reactions(), {'😂': (1, True, ['You'])})

    def test_engine_error_reaches_the_view(self):
        self.engine.react = Mock(side_effect=EngineError('engine_locked', 'Unlock Messages first', 409))
        with self.assertRaises(EngineError):
            self.inbox.react(ID, {'key': '👍'})
        self.assertEqual(self.reactions(), {})

    def test_count_only_reactions_never_invent_people(self):
        rows = marmot_reactions([{'key': '👍', 'count': 3, 'mine': True, 'reactors': [{'id': PEER, 'mine': False}]}, {'key': '', 'count': 1}, 'x'])
        self.assertEqual(rows, [(PEER, '👍', False), ('', '👍', True), ('?0', '👍', False)])
        self.assertEqual(marmot_reactions(None), [])


if __name__ == '__main__':
    unittest.main()
