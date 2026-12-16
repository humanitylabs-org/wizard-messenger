"""Issue 845: a merged chat replies on the most secure live network both sides use (Wizard, Signal, WhatsApp,
Telegram, then the rest); the owner's own pick wins; a chat on one network is unchanged."""
import json
import tempfile
import time
import unittest

import test_web as fx
import reply_network
from unified import UnifiedInbox

DAY = 86400000


class Engine(fx.FakeEngine):
    def __init__(self):
        super().__init__()
        self.ready = True


class ReplyNetworkTests(unittest.TestCase):
    def setUp(self):
        self.engine = Engine()
        self.inbox = UnifiedInbox(tempfile.mkdtemp(), self.engine)
        self.store = self.inbox.store
        self.now = int(time.time() * 1000)
        self.n = 0

    def chat(self, network, name, ago, receiver=None):
        self.n += 1
        room = '!%s-%s-%d' % (name, network, self.n)
        ident = self.store.identity(network, room, name)
        if receiver:
            meta = {'network': network, 'kind': 'person', 'label': name, 'receiver': receiver, 'portal': 'p-' + room}
            with self.store.db() as db:
                db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', (room, json.dumps(meta)))
        self.store.add_message('m%d' % self.n, ident, '@x:messenger.internal', False, 'hi', self.now - ago)
        return ident

    def person(self, *idents):
        for ident in idents[1:]:
            self.store.attach_identity(ident['id'], idents[0]['person_id'])
        return self.store.person(idents[0]['person_id'])

    def picked(self, person):
        chosen = reply_network.default(self.inbox, person)
        return next(i['network'] for i in person['identities'] if i['id'] == chosen)

    def test_most_secure_wins_over_most_recent(self):
        p = self.person(self.chat('messenger', 'mia', 2 * DAY), self.chat('telegram', 'mia', 1000), self.chat('whatsapp', 'mia', DAY))
        self.assertEqual(p['identities'][0]['network'], 'telegram')  # today's order: last used first
        self.assertEqual(self.picked(p), 'messenger')
        self.assertEqual(self.picked(self.person(self.chat('telegram', 'tom', 1000), self.chat('whatsapp', 'tom', DAY))), 'whatsapp')
        self.assertEqual(self.picked(self.person(self.chat('whatsapp', 'sam', 1000), self.chat('signal', 'sam', DAY))), 'signal')
        self.assertEqual(self.picked(self.person(self.chat('instagram', 'pia', 1000), self.chat('telegram', 'pia', DAY))), 'telegram')
        # The rest keep their own order (newest first).
        self.assertEqual(self.picked(self.person(self.chat('instagram', 'ivy', 1000), self.chat('linkedin', 'ivy', DAY))), 'instagram')

    def test_quiet_or_signed_out_drops_below_live(self):
        p = self.person(self.chat('messenger', 'olga', 91 * DAY), self.chat('telegram', 'olga', 1000), self.chat('whatsapp', 'olga', DAY))
        self.assertEqual(self.picked(p), 'whatsapp')
        self.store.put('signed_out_logins', json.dumps({'signal': ['old']}))
        p = self.person(self.chat('signal', 'ned', 1000, receiver='old'), self.chat('telegram', 'ned', DAY))
        self.assertEqual(self.picked(p), 'telegram')
        # Every chat dead: still the most secure one, never nothing.
        p = self.person(self.chat('whatsapp', 'zed', 100 * DAY), self.chat('signal', 'zed', 100 * DAY))
        self.assertEqual(self.picked(p), 'signal')

    def test_wizard_without_an_account_is_not_live(self):
        p = self.person(self.chat('messenger', 'kai', 1000), self.chat('whatsapp', 'kai', DAY))
        self.engine.ready = False
        self.assertEqual(self.picked(p), 'whatsapp')

    def test_owner_pick_wins_and_single_network_unchanged(self):
        p = self.person(self.chat('telegram', 'ana', 1000), self.chat('whatsapp', 'ana', DAY))
        tg = next(i['id'] for i in p['identities'] if i['network'] == 'telegram')
        self.store.update(p['id'], {'preferred_identity': tg})
        p = self.store.person(p['id'])
        self.assertEqual(reply_network.reply_identity(self.inbox, p), tg)
        self.assertEqual(self.inbox.channel(p['id'])[1]['id'], tg)
        self.store.update(p['id'], {'preferred_identity': None})
        self.assertEqual(self.inbox.channel(p['id'])[1]['network'], 'whatsapp')
        one = self.person(self.chat('telegram', 'una', 1000))
        self.assertIsNone(reply_network.default(self.inbox, one))
        self.assertEqual(reply_network.reply_identity(self.inbox, one), one['identities'][0]['id'])

    def test_opened_chat_carries_the_default(self):
        p = self.person(self.chat('telegram', 'bo', 1000), self.chat('whatsapp', 'bo', DAY))
        shown = self.inbox.timeline(p['id'])['person']
        self.assertEqual(next(i['network'] for i in shown['identities'] if i['id'] == shown['default_identity']), 'whatsapp')


if __name__ == '__main__':
    unittest.main()
