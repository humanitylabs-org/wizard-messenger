"""Issue 763: WhatsApp chats take the name the owner saved for the contact (address book) first, then the contact's own
WhatsApp name, then the number; in the chat list, the thread, merged people and the agent tools. Existing chats are
renamed once after the update, never a name the owner set by hand."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import agent_tools
import connector_inbox
from connector_inbox import ConnectorInbox
from connector_setup import setup_connectors
from engine import EngineError
from unified_setup import setup

SERVER = 'messenger.internal'
MGMT = '!mgmt-wa:' + SERVER
ANA_ROOM, BO_ROOM, CY_ROOM, LINE_ROOM = ('!%s:%s' % (n, SERVER) for n in ('ana', 'bo', 'cy', 'line'))
ANA, BO, CY = ('@whatsapp_lid-%d:%s' % (n, SERVER) for n in (101, 102, 103))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR'))
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        with patch.dict(os.environ, {'TELEGRAM_API_ID': '', 'TELEGRAM_API_HASH': ''}):
            setup(self.root)


class TemplateTests(Base):
    def test_bridge_names_contacts_by_the_saved_name_first(self):
        setup_connectors(self.root, ['whatsapp'])
        conf = json.loads((self.root / 'whatsapp' / 'config.yaml').read_text())
        self.assertEqual(conf['network']['displayname_template'],
                         '{{or .FullName .BusinessName .PushName .Phone .RedactedPhone "Unknown user"}}')


class SavedNameTests(Base):
    def setUp(self):
        super().setUp()
        engine = Mock()
        engine.status.return_value = {'state': 'dormant'}
        self.sent = []
        self.inbox = inbox = ConnectorInbox(self.root, engine, sender=Mock())
        self.addCleanup(inbox.close)
        self.addCleanup(inbox.store._conn.close)
        inbox.store.put('matrix_token', 'synthetic-read-token')
        inbox.mx = lambda path, method='GET', body=None, **k: self.sent.append((path, method, body)) or {'event_id': '$x'}
        inbox.management_rooms['whatsapp'] = MGMT
        self.store = store = inbox.store
        # What boxes have today: a number, a push name and, merged into one person, a LINE name.
        self.ana = store.identity('whatsapp', ANA_ROOM, '+1 555 0101')
        self.bo = store.identity('whatsapp', BO_ROOM, 'bo self-chosen')
        self.cy = store.identity('whatsapp', CY_ROOM, '+1 555 0103')
        line = store.identity('line', LINE_ROOM, '✨Cy✨ 🌙')
        store.merge(line['person_id'], self.cy['person_id'])
        self.cy_person = line['person_id']
        with store.db() as db:
            for room, ghost in ((ANA_ROOM, ANA), (BO_ROOM, BO), (CY_ROOM, CY)):
                db.execute('INSERT INTO room_meta VALUES (?,?)', (room, json.dumps(
                    {'network': 'whatsapp', 'v': 3, 'kind': 'person', 'space': False, 'joined': ['@owner:' + SERVER, ghost],
                     'names': {ghost: 'x'}})))
        self.contacts = [
            {'id': 'lid-101', 'name': 'Ana Lopez', 'mxid': ANA, 'dm_room_mxid': ANA_ROOM, 'identifiers': ['tel:+15550101']},
            {'id': 'lid-102', 'name': 'Bo Saved', 'mxid': BO},  # no portal in the answer: found by its one member
            {'id': 'lid-103', 'name': 'Cy Saved', 'mxid': CY, 'dm_room_mxid': CY_ROOM},
            {'id': 'lid-104', 'name': 'Dee', 'mxid': '@whatsapp_lid-104:' + SERVER, 'dm_room_mxid': '!other:' + SERVER},
        ]
        self.requests = []

        def request(network, path, *a, **k):
            self.requests.append((network, path))
            if network != 'whatsapp':
                raise EngineError('not_configured', 'off', 409)
            return {'contacts': self.contacts}
        inbox.connectors.request = request
        inbox.connectors.config = lambda network: ('http://whatsapp:29318', 'secret')

    def row(self, identity_id):
        with self.store.db() as db:
            return dict(db.execute('SELECT person_id,label FROM identity WHERE id=?', (identity_id,)).fetchone())

    def title(self, identity):
        return self.store.person(self.row(identity['id'])['person_id'])['display_name']

    def test_bridge_is_asked_once_to_rename_its_contacts(self):
        self.inbox.resync_names(1000)
        self.inbox.resync_names(2000)
        sends = [s for s in self.sent if '/send/m.room.message/wizard-names-' in s[0]]
        self.assertEqual(len(sends), 1, self.sent)
        self.assertIn('%21mgmt-wa%3Amessenger.internal', sends[0][0])
        self.assertEqual(sends[0][2], {'msgtype': 'm.text', 'body': 'sync contacts'})
        self.assertEqual(json.loads(self.store.get('name_rule:whatsapp')), {'rule': '763', 'at': 1000})

    def test_a_picture_retry_that_just_asked_counts(self):
        self.inbox.contacts_synced = {'whatsapp': 1000}
        self.inbox.resync_names(1010)
        self.assertEqual(self.sent, [])
        self.assertEqual(json.loads(self.store.get('name_rule:whatsapp'))['rule'], '763')

    def test_failed_send_is_tried_again(self):
        self.inbox.mx = Mock(side_effect=OSError('down'))
        self.inbox.resync_names(1000)
        self.assertFalse(self.store.get('name_rule:whatsapp'))
        self.inbox.mx = Mock(return_value={'event_id': '$x'})
        self.inbox.resync_names(1100)
        self.assertEqual(self.inbox.mx.call_count, 1)

    def test_saved_names_title_chats_and_people_after_the_rename(self):
        self.inbox.resync_names(1000)
        self.inbox.apply_saved_names(1000 + connector_inbox.SAVED_NAMES_AFTER - 1)
        self.assertEqual(self.requests, [])  # the bridge has not renamed its contacts yet
        self.inbox.apply_saved_names(1000 + connector_inbox.SAVED_NAMES_AFTER)
        self.assertEqual([self.title(i) for i in (self.ana, self.bo, self.cy)], ['Ana Lopez', 'Bo Saved', 'Cy Saved'])
        self.assertEqual([self.row(i['id'])['label'] for i in (self.ana, self.bo, self.cy)], ['Ana Lopez', 'Bo Saved', 'Cy Saved'])
        # The merged person takes the WhatsApp saved name, not the LINE name; its LINE chat keeps its own label.
        person = self.store.person(self.cy_person)
        self.assertEqual(person['display_name'], 'Cy Saved')
        self.assertEqual(sorted(i['label'] for i in person['identities']), ['Cy Saved', '✨Cy✨ 🌙'])

    def test_a_name_the_owner_set_is_never_touched(self):
        with self.store.db() as db:
            db.execute("UPDATE person SET display_name='Mum', name_locked=1 WHERE id=?", (self.ana['person_id'],))
        self.store.put('name_rule:whatsapp', json.dumps({'rule': '763', 'at': 0}))
        self.inbox.apply_saved_names(10 ** 6)
        self.assertEqual(self.title(self.ana), 'Mum')
        self.assertEqual(self.title(self.bo), 'Bo Saved')

    def test_numbers_and_the_owners_own_name_are_not_saved_names(self):
        self.store.remember_own_names('whatsapp', ['Miguel'])
        self.contacts[0]['name'] = '+1 555 0101'
        self.contacts[1]['name'] = 'Miguel'
        self.store.put('name_rule:whatsapp', json.dumps({'rule': '763', 'at': 0}))
        self.inbox.apply_saved_names(10 ** 6)
        self.assertEqual([self.title(i) for i in (self.ana, self.bo)], ['+1 555 0101', 'bo self-chosen'])

    def test_agent_tools_list_the_saved_name(self):
        self.store.put('name_rule:whatsapp', json.dumps({'rule': '763', 'at': 0}))
        self.inbox.apply_saved_names(10 ** 6)
        people = self.store.people(kind='person', chats=False)
        person = next(p for p in people if p['id'] == self.cy_person)
        self.assertEqual(agent_tools._chat(person)['title'], 'Cy Saved')


if __name__ == '__main__':
    unittest.main()
