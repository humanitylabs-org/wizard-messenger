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
        # Issue 858: with no pick, a live conversation (Telegram, a second ago) keeps the reply where you last talked.
        self.assertEqual(self.inbox.channel(p['id'])[1]['network'], 'telegram')
        one = self.person(self.chat('telegram', 'una', 1000))
        self.assertIsNone(reply_network.default(self.inbox, one))
        self.assertEqual(reply_network.reply_identity(self.inbox, one), one['identities'][0]['id'])

    def test_opened_chat_carries_the_default(self):
        p = self.person(self.chat('telegram', 'bo', 1000), self.chat('whatsapp', 'bo', DAY))
        shown = self.inbox.timeline(p['id'])['person']
        self.assertEqual(next(i['network'] for i in shown['identities'] if i['id'] == shown['default_identity']), 'whatsapp')

    # Issue 858: while the merged chat is live (newest message under 3 days) the reply goes where you last talked.

    def net(self, p, now=None):
        p = self.store.person(p['id'])
        chosen = reply_network.choose(self.inbox, p, now)[0]
        return next(i['network'] for i in p['identities'] if i['id'] == chosen)

    def mia(self, wa_ago):
        return self.person(self.chat('messenger', 'mia', 5 * DAY), self.chat('telegram', 'mia', 6 * DAY), self.chat('whatsapp', 'mia', wa_ago))

    def test_fresh_message_pulls_the_reply_and_the_answer_keeps_it(self):
        self.assertEqual(reply_network.LIVE_MS, 3 * DAY)
        p = self.mia(10 * 60000)
        self.assertEqual(self.net(p), 'whatsapp')
        self.assertEqual(self.inbox.channel(p['id'])[1]['network'], 'whatsapp')  # a send with nothing picked
        wa = next(i for i in p['identities'] if i['network'] == 'whatsapp')
        self.store.add_message('mine', wa, '@me:messenger.internal', True, 'yo', self.now)
        self.assertEqual(self.net(p), 'whatsapp')
        shown = self.inbox.timeline(p['id'])['person']
        self.assertEqual(next(i['network'] for i in shown['identities'] if i['id'] == shown['reply_identity']), 'whatsapp')
        self.assertEqual(shown['reply_ts'], self.now)

    def test_quiet_chat_falls_back_to_most_secure_or_the_saved_pick(self):
        p = self.mia(4 * DAY)
        self.assertEqual(self.net(p), 'messenger')
        tg = next(i['id'] for i in p['identities'] if i['network'] == 'telegram')
        self.store.update(p['id'], {'preferred_identity': tg})
        self.assertEqual(self.net(p), 'telegram')
        # Just under / over the window.
        self.assertEqual(self.net(self.mia(3 * DAY - 60000)), 'whatsapp')
        self.assertEqual(self.net(self.mia(3 * DAY + 60000)), 'messenger')

    def test_pick_after_the_newest_message_wins_until_a_newer_one(self):
        p = self.person(self.chat('signal', 'sam', 5 * DAY), self.chat('whatsapp', 'sam', 3600000))
        self.assertEqual(self.net(p), 'whatsapp')
        sg = next(i['id'] for i in p['identities'] if i['network'] == 'signal')
        wa = next(i for i in p['identities'] if i['network'] == 'whatsapp')
        self.store.update(p['id'], {'preferred_identity': sg})
        self.assertEqual(self.net(p), 'signal')
        with self.store.db() as db:  # picked half an hour ago, after their message an hour ago
            db.execute('UPDATE person SET preferred_at=? WHERE id=?', (self.now - 1800000, p['id']))
        self.assertEqual(self.net(p), 'signal')
        self.store.add_message('new-wa', wa, '@x:messenger.internal', False, 'back here', self.now - 600000)
        self.assertEqual(self.net(p), 'whatsapp')
        # Picking Signal again (the same pick, a new time) wins again.
        self.store.update(p['id'], {'preferred_identity': sg})
        self.assertEqual(self.net(p), 'signal')
        self.store.update(p['id'], {'preferred_identity': None})
        self.assertEqual(self.store.person(p['id'])['preferred_at'], 0)
        self.assertEqual(self.net(p), 'whatsapp')

    def test_signed_out_newest_network_falls_through(self):
        self.store.put('signed_out_logins', json.dumps({'whatsapp': ['old']}))
        p = self.person(self.chat('telegram', 'ned', 5 * DAY), self.chat('signal', 'ned', 6 * DAY), self.chat('whatsapp', 'ned', 3600000, receiver='old'))
        self.assertEqual(self.net(p), 'signal')
        tg = next(i['id'] for i in p['identities'] if i['network'] == 'telegram')
        self.store.update(p['id'], {'preferred_identity': tg})
        self.assertEqual(self.net(p), 'telegram')

    def test_unmerged_unchanged(self):
        one = self.person(self.chat('telegram', 'una', 1000))
        self.assertEqual(reply_network.choose(self.inbox, one), (one['identities'][0]['id'], 0))


if __name__ == '__main__':
    unittest.main()
