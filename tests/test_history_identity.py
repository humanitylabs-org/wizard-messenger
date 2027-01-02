"""Offline contracts for bridged-room discovery, own-message identity, contact names
and history backfill settings. Synthetic fixtures only; never live-account evidence."""
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import EngineError
from unified_setup import setup
from connector_setup import setup_connectors, EXTRA_NETWORKS
from connectors import room_network, ghost_mxid, own_ghost, ghost_network, MATRIX_NETWORKS
from connector_inbox import ConnectorInbox, META_VERSION
from unified import PeopleStore, weak_label

SERVER = 'messenger.internal'


def bridge(protocol, network, **content):
    return {'type': 'm.bridge', 'state_key': 'x', 'sender': '@%sbot:%s' % (network, SERVER),
            'content': dict({'protocol': {'id': protocol}}, **content)}


def member(user, name=None, membership='join'):
    content = {'membership': membership}
    if name:
        content['displayname'] = name
    return {'type': 'm.room.member', 'state_key': user, 'content': content}


class RoomNetworkTests(unittest.TestCase):
    def test_real_bridgev2_protocol_ids_map_to_networks(self):
        # BeeperBridgeType values from the pinned upstream sources.
        cases = {'instagramgo': 'instagram', 'github.com/highesttt/matrix-line-messenger': 'line',
                 'slackgo': 'slack', 'whatsapp': 'whatsapp', 'telegram': 'telegram', 'signal': 'signal'}
        for protocol, network in cases.items():
            self.assertEqual(room_network([bridge(protocol, network)]), network)

    def test_refuses_wrong_bot_unknown_ambiguous_and_display_names(self):
        self.assertIsNone(room_network([bridge('instagramgo', 'whatsapp')]))  # sender mismatch
        self.assertIsNone(room_network([{'type': 'm.bridge', 'sender': '@evil:%s' % SERVER, 'content': {'protocol': {'id': 'line'}}}]))
        self.assertIsNone(room_network([bridge('facebookgo', 'instagram')]))
        self.assertIsNone(room_network([bridge('instagramgo', 'instagram'), bridge('telegram', 'telegram')]))
        self.assertIsNone(room_network([bridge('whatsapp', 'whatsapp'), {'type': 'm.bridge', 'sender': '@x:%s' % SERVER, 'content': {}}]))
        self.assertIsNone(room_network([{'type': 'm.room.name', 'content': {'name': 'Instagram'}}]))
        self.assertIsNone(room_network([bridge({'id': 'x'}, 'line')]))

    def test_ghost_escaping_matches_mautrix_encode_user_localpart(self):
        self.assertEqual(ghost_mxid('telegram', 42), '@telegram_42:' + SERVER)
        self.assertEqual(ghost_mxid('line', 'U1aB_c'), '@line__u1a_b__c:' + SERVER)
        self.assertEqual(ghost_mxid('whatsapp', 'a@b é'), '@whatsapp_a=40b=20=c3=a9:' + SERVER)
        self.assertEqual(own_ghost('slack', 'T01-U02'), '@slack_t01-u02:' + SERVER)
        self.assertIsNone(own_ghost('kakaotalk', '1'))
        self.assertIsNone(own_ghost('line', ''))
        self.assertIsNone(own_ghost('line', None))
        self.assertIsNone(own_ghost('line', True))
        self.assertEqual(ghost_network('@line__uabc:' + SERVER), 'line')
        self.assertIsNone(ghost_network('@linebot:' + SERVER))
        self.assertIsNone(ghost_network('@line_x:evil.example'))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR'))
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        with patch.dict(os.environ, {'TELEGRAM_API_ID': '', 'TELEGRAM_API_HASH': ''}):
            setup(self.root)

    def inbox(self):
        engine = Mock()
        engine.status.return_value = {'state': 'dormant'}
        inbox = ConnectorInbox(self.root, engine)
        self.addCleanup(inbox.close)
        self.addCleanup(inbox.store._conn.close)
        inbox.store.put('matrix_token', 'synthetic-read-token')
        inbox.history_sync = True
        return inbox


class DiscoveryAndHistoryTests(Base):
    def test_cached_none_meta_is_reevaluated_and_history_imported_silently(self):
        inbox = self.inbox()
        inbox.store.push_enabled = True
        inbox.learn_me = lambda: None
        room = '!ig:' + SERVER
        peer = '@instagram_17:' + SERVER
        with inbox.store.db() as db:  # what the previous release cached for LINE/Instagram rooms
            db.execute('INSERT INTO room_meta VALUES (?,?)', (room, json.dumps({'network': None, 'telegram': False})))
        inbox.store.put('sync_token', 'previous')
        now = int(time.time() * 1000)
        old = now - 40 * 86400 * 1000
        history = [{'type': 'm.room.message', 'event_id': '$h%d' % i, 'sender': peer, 'origin_server_ts': old + i,
                    'content': {'msgtype': 'm.text', 'body': 'old %d' % i}} for i in range(3)]
        recent = {'type': 'm.room.message', 'event_id': '$recent', 'sender': peer, 'origin_server_ts': now - 3600 * 1000,
                  'content': {'msgtype': 'm.text', 'body': 'recent'}}

        def matrix(path, *a, **k):
            if path.startswith('/sync?'):
                return {'next_batch': 'next', 'rooms': {'join': {room: {'timeline': {'events': []}}}}}
            if path.endswith('/state'):
                return [bridge('instagramgo', 'instagram', **{'com.beeper.room_type.v2': 'dm'}),
                        {'type': 'm.room.name', 'content': {'name': 'Pat'}}, member(inbox.owner, 'owner'), member(peer, 'Pat')]
            if '/messages?' in path:
                return {'chunk': list(reversed(history + [recent])), 'end': None}
            raise AssertionError(path)
        with patch.object(inbox, 'mx', side_effect=matrix):
            self.assertEqual(inbox.sync()['state'], 'ready')
        chats = inbox.store.people()
        self.assertEqual([(c['display_name'], c['identities'][0]['network']) for c in chats], [('Pat', 'instagram')])
        self.assertEqual(len(inbox.store.messages(chats[0]['id'])), 4)
        with inbox.store.db() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM push_intent').fetchone()[0], 0)
        # 40-day-old history is read; the recent line (inside unread_hours) stays unread.
        self.assertEqual(chats[0]['unread'], 1)
        self.assertEqual(inbox.store.get('history_imported:' + room), '1')

    def test_quiet_dropped_rooms_are_rescanned_once_after_upgrade(self):
        inbox = self.inbox()
        inbox.learn_me = lambda: None
        inbox.store.put('sync_token', 'previous')
        line_room, other = '!line:' + SERVER, '!plain:' + SERVER
        peer = '@line_upeer:' + SERVER
        with inbox.store.db() as db:
            for room in (line_room, other):
                db.execute('INSERT INTO room_meta VALUES (?,?)', (room, json.dumps({'network': None, 'telegram': False})))
        calls = []

        def matrix(path, *a, **k):
            calls.append(path.split('?')[0])
            if path.startswith('/sync?'):
                return {'next_batch': 'n', 'rooms': {}}
            if path == '/joined_rooms':
                return {'joined_rooms': [line_room, other]}
            if path.endswith('/state'):
                if 'line' in path:
                    return [bridge('github.com/highesttt/matrix-line-messenger', 'line', **{'com.beeper.room_type.v2': 'dm'}), member(peer, 'Noi')]
                return [{'type': 'm.room.create', 'content': {}}]
            if '/messages?' in path:
                return {'chunk': [{'type': 'm.room.message', 'event_id': '$l', 'sender': peer, 'origin_server_ts': 1, 'content': {'msgtype': 'm.text', 'body': 'old'}}]}
            raise AssertionError(path)
        with patch.object(inbox, 'mx', side_effect=matrix):
            inbox.sync()
            inbox.sync()
        self.assertEqual([(p['display_name'], p['identities'][0]['network'], p['unread']) for p in inbox.store.people()], [('Noi', 'line', 0)])
        self.assertEqual(calls.count('/joined_rooms'), 1)

    def test_only_recent_lines_notify_backfilled_history_never_does(self):
        # A brand-new chat's genuinely new first message still notifies.
        inbox = self.inbox()
        inbox.store.push_enabled = True
        inbox.learn_me = lambda: None
        inbox.store.put('sync_token', 'previous')
        inbox.store.put('peer_reads_caught_up', '1')
        room, peer = '!wa:' + SERVER, '@whatsapp_1:' + SERVER
        now = int(time.time() * 1000)
        batches = [[{'type': 'm.room.message', 'event_id': '$b', 'sender': peer, 'origin_server_ts': now, 'content': {'msgtype': 'm.text', 'body': 'x'}}],
                   [{'type': 'm.room.message', 'event_id': '$live', 'sender': peer, 'origin_server_ts': now, 'content': {'msgtype': 'm.text', 'body': 'y'}},
                    {'type': 'm.room.message', 'event_id': '$late-backfill', 'sender': peer, 'origin_server_ts': now - 86400 * 1000, 'content': {'msgtype': 'm.text', 'body': 'z'}}]]

        def matrix(path, *a, **k):
            if path.startswith('/sync?'):
                return {'next_batch': 'n', 'rooms': {'join': {room: {'timeline': {'events': batches.pop(0)}}}}}
            if path.endswith('/state'):
                return [bridge('whatsapp', 'whatsapp', **{'com.beeper.room_type.v2': 'dm'}), member(peer, 'Sam')]
            if '/messages?' in path:
                return {'chunk': []}
            raise AssertionError(path)
        with patch.object(inbox, 'mx', side_effect=matrix):
            inbox.sync(); inbox.sync()
        with inbox.store.db() as db:
            self.assertEqual(sorted(r[0] for r in db.execute('SELECT message FROM push_intent')), ['matrix:$b', 'matrix:$live'])


class OwnIdentityTests(Base):
    def test_learn_me_covers_every_connected_network_and_reclaims_rows(self):
        setup_connectors(self.root, ('whatsapp', 'line', 'instagram'))
        inbox = self.inbox()
        line_ghost = ghost_mxid('line', 'Uabc_D')
        wa_ghost = ghost_mxid('whatsapp', '15550001')
        for net, ghost in (('line', line_ghost), ('whatsapp', wa_ghost)):
            room = '!%s:%s' % (net, SERVER)
            meta = {'network': net, 'v': 2, 'kind': 'person', 'label': 'James', 'names': {ghost: 'Me Myself', '@%s_peer:%s' % (net, SERVER): 'James'}}
            with inbox.store.db() as db:
                db.execute('INSERT INTO room_meta VALUES (?,?)', (room, json.dumps(meta)))
            identity = inbox.store.identity(net, room, 'James')
            inbox.ingest(identity, meta, {'type': 'm.room.message', 'event_id': '$mine-' + net, 'sender': ghost, 'origin_server_ts': 5, 'content': {'msgtype': 'm.text', 'body': 'from my phone'}})
            inbox.ingest(identity, meta, {'type': 'm.room.message', 'event_id': '$theirs-' + net, 'sender': '@%s_peer:%s' % (net, SERVER), 'origin_server_ts': 4, 'content': {'msgtype': 'm.text', 'body': 'hi'}})
        logins = {'line': [{'id': 'Uabc_D', 'name': 'Me Myself', 'profile': {}}],
                  'whatsapp': [{'id': '15550001', 'name': '+1 555', 'profile': {'name': 'Me Myself'}}],
                  'instagram': [], 'telegram': []}

        def request(network, path, *a, **k):
            self.assertEqual(path, '/whoami')
            if network not in logins:
                raise EngineError('connector_not_configured', 'x', 409)
            return {'logins': logins[network]}
        with patch.object(inbox.connectors, 'request', side_effect=request), patch.object(inbox.connectors, 'config', return_value=('u', 't' * 20)):
            inbox.learn_me()
        self.assertTrue({line_ghost, wa_ghost} <= inbox.mine)
        self.assertIn('Me Myself', inbox.store.own_names())
        for net in ('line', 'whatsapp'):
            person = inbox.store.identity(net, '!%s:%s' % (net, SERVER), 'James')['person_id']
            rows = {m['id']: m for m in inbox.store.messages(person)}
            self.assertTrue(rows['$mine-' + net]['outgoing'])
            self.assertEqual(rows['$mine-' + net]['sender'], 'You')
            self.assertFalse(rows['$theirs-' + net]['outgoing'])
        # Claims never cross networks: a LINE ghost name in a WhatsApp room is untouched.
        self.assertEqual(inbox.store.claim_own(line_ghost), 0)

    def test_learn_me_survives_bridge_errors_and_is_read_only(self):
        setup_connectors(self.root, ('whatsapp',))
        inbox = self.inbox()
        writer = Mock(side_effect=AssertionError('no writes'))
        inbox.connectors.writer = writer
        with patch.object(inbox.connectors, 'reader', side_effect=EngineError('bridge_down', 'x', 502)):
            inbox.learn_me()
        writer.assert_not_called()


class ContactNameTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = PeopleStore(Path(self.tmp.name) / 'people.db')
        self.addCleanup(self.store._conn.close)

    def test_weak_labels(self):
        for label in ('+66 81 234 5678', '6681234567', 'WhatsApp conversation', '', None, '@whatsapp_1:x', 'u' + 'a' * 32, 'Me'):
            self.assertTrue(weak_label(label, {'Me'}), label)
        for label in ('James', 'Family 🏠', 'Dr. Kim'):
            self.assertFalse(weak_label(label, {'Me'}), label)

    def test_synced_name_replaces_phone_label_but_never_downgrades(self):
        first = self.store.identity('whatsapp', '!r', '+1 555 0100')
        again = self.store.identity('whatsapp', '!r', 'James')
        self.assertEqual(again['label'], 'James')
        self.assertEqual(self.store.person(first['person_id'])['display_name'], 'James')
        self.store.identity('whatsapp', '!r', '+1 555 0100')
        self.store.identity('whatsapp', '!r', 'WhatsApp conversation')
        self.assertEqual(self.store.person(first['person_id'])['display_name'], 'James')
        self.store.identity('whatsapp', '!r', 'James Kim')  # a genuine contact rename follows
        self.assertEqual(self.store.person(first['person_id'])['display_name'], 'James Kim')

    def test_owner_rename_is_never_overwritten(self):
        identity = self.store.identity('whatsapp', '!r', '+1 555 0100')
        self.store.update(identity['person_id'], {'display_name': 'Jim (work)'})
        self.store.identity('whatsapp', '!r', 'James')
        self.assertEqual(self.store.person(identity['person_id'])['display_name'], 'Jim (work)')
        self.assertEqual(self.store.identity('whatsapp', '!r', 'x')['label'], 'x')

    def test_owner_own_name_is_never_a_dm_title(self):
        self.store.remember_own_names('whatsapp', ['Me Myself'])
        identity = self.store.identity('whatsapp', '!r', 'Me Myself')
        self.store.identity('whatsapp', '!r', 'Me Myself')
        self.store.identity('whatsapp', '!r', 'WhatsApp conversation')  # neutral beats "me"
        self.assertEqual(self.store.person(identity['person_id'])['display_name'], 'WhatsApp conversation')
        self.store.identity('whatsapp', '!r', 'James')
        self.assertEqual(self.store.person(identity['person_id'])['display_name'], 'James')

    def test_migration_locks_existing_manual_renames(self):
        path = Path(self.tmp.name) / 'old.db'
        store = PeopleStore(path)
        a = store.identity('telegram', '!a', 'Alice')
        b = store.identity('telegram', '!b', '+1 555')
        with store.db() as db:
            db.execute("UPDATE person SET display_name='Ally' WHERE id=?", (a['person_id'],))
        store._conn.close()
        raw = sqlite3.connect(path)
        raw.execute('ALTER TABLE person DROP COLUMN name_locked')
        raw.commit(); raw.close()
        store = PeopleStore(path)
        self.addCleanup(store._conn.close)
        store.identity('telegram', '!a', 'Alice Smith')
        store.identity('telegram', '!b', 'Bob')
        self.assertEqual(store.person(a['person_id'])['display_name'], 'Ally')
        self.assertEqual(store.person(b['person_id'])['display_name'], 'Bob')


class DmLabelTests(Base):
    def test_private_dm_named_after_owner_is_retitled(self):
        inbox = self.inbox()
        inbox.store.remember_own_names('whatsapp', ['Me Myself'])
        inbox.engine.status.return_value = {'state': 'ready'}
        inbox.engine.identity.return_value = {'identity': {'account_id': 'a' * 64, 'npub': 'npub-own', 'display_name': 'owner'}}
        dm = {'group_id': 'g1', 'name': 'Me Myself', 'members': [{'account_id': 'a' * 64}, {'npub': 'npub-peer'}]}
        inbox.engine.dms.return_value = {'dms': [dm]}
        inbox.engine.messages.return_value = {'messages': []}
        stored = inbox.store.identity('messenger', 'g1', 'Me Myself')  # what older releases stored
        inbox.marmot()
        person = inbox.store.person(stored['person_id'])
        self.assertEqual(person['display_name'], 'Messages contact')
        dm['members'][1]['display_name'] = 'James'
        inbox.marmot()
        self.assertEqual(inbox.store.person(person['id'])['display_name'], 'James')

    def test_dm_without_room_name_uses_peer_never_owner_or_own_ghost(self):
        inbox = self.inbox()
        own = ghost_mxid('line', 'Uown')
        inbox.mine.add(own)
        inbox.store.remember_own_names('line', ['Me Myself'])
        state = [bridge('github.com/highesttt/matrix-line-messenger', 'line', **{'com.beeper.room_type.v2': 'dm'}),
                 {'type': 'm.room.name', 'content': {'name': 'Me Myself'}},
                 member(inbox.owner, 'owner'), member(own, 'Me Myself'), member('@line_upeer:' + SERVER, 'James')]
        with patch.object(inbox, 'mx', return_value=state):
            meta = inbox.room_meta('!dm', {})
        self.assertEqual((meta['network'], meta['kind'], meta['label']), ('line', 'person', 'James'))
        state[1] = {'type': 'm.room.name', 'content': {'name': '+66 81 234 5678'}}
        with patch.object(inbox, 'mx', return_value=state):
            self.assertEqual(inbox.room_meta('!dm2', {})['label'], 'James')

    def test_personal_filtering_space_is_not_a_chat(self):
        inbox = self.inbox()
        state = [bridge('instagramgo', 'instagram', **{'com.beeper.room_type.v2': 'personal_filtering_space'})]
        with patch.object(inbox, 'mx', return_value=state):
            self.assertTrue(inbox.room_meta('!space', {})['space'])


class SignalDmLabelTests(Base):
    """Issue 401: a Signal one-to-one chat is titled by the other person (profile name, else number)."""
    PEER = '@signal_0f0e:' + SERVER

    def state(self, *extra, kind='dm'):
        return [bridge('signal', 'signal', **{'com.beeper.room_type.v2': kind}), member('@owner:' + SERVER, 'owner')] + list(extra)

    def test_both_naming_paths_use_the_peer_when_the_room_has_no_name(self):
        from unified import UnifiedInbox
        inbox = self.inbox()
        state = self.state(member(self.PEER, 'Alice'))
        state[1] = member(inbox.owner, 'owner')
        for path, run in (('connector', lambda r: inbox.room_meta(r, {})), ('unified', lambda r: UnifiedInbox.room_meta(inbox, r, {}))):
            with patch.object(inbox, 'mx', return_value=state):
                self.assertEqual(run('!a-' + path)['label'], 'Alice', path)

    def test_no_profile_name_falls_back_to_the_number_never_the_owner(self):
        inbox = self.inbox()
        inbox.store.remember_own_names('signal', ['Me Myself'])
        cases = [
            ([{'type': 'm.room.name', 'content': {'name': '+44 7700 900123'}}, member(self.PEER, '+44 7700 900123')], '+44 7700 900123'),
            ([{'type': 'm.room.name', 'content': {'name': 'Me Myself'}}, member(self.PEER, '+44 7700 900123')], '+44 7700 900123'),
            ([{'type': 'm.room.name', 'content': {'name': '+44 7700 900123'}}, member(self.PEER, 'Alice')], 'Alice'),
            ([{'type': 'm.room.name', 'content': {'name': 'Me Myself'}}], 'Signal conversation'),
            ([member(self.PEER)], 'Signal conversation'),
        ]
        for i, (extra, want) in enumerate(cases):
            state = self.state(*extra)
            state[1] = member(inbox.owner, 'owner')
            with patch.object(inbox, 'mx', return_value=state):
                self.assertEqual(inbox.room_meta('!n%d' % i, {})['label'], want, extra)

    def test_number_replaces_the_stand_in_but_never_a_real_name(self):
        store = self.inbox().store
        first = store.identity('signal', '!r', 'Signal conversation')
        self.assertEqual(store.identity('signal', '!r', '+44 7700 900123')['label'], '+44 7700 900123')
        self.assertEqual(store.person(first['person_id'])['display_name'], '+44 7700 900123')
        store.identity('signal', '!r', 'Signal conversation')  # never back down
        self.assertEqual(store.person(first['person_id'])['display_name'], '+44 7700 900123')
        store.identity('signal', '!r', 'Alice')
        store.identity('signal', '!r', '+44 7700 900123')
        self.assertEqual(store.person(first['person_id'])['display_name'], 'Alice')

    def test_group_without_a_name_keeps_the_stand_in(self):
        inbox = self.inbox()
        state = self.state(member('@signal_d:' + SERVER, '+1 555 0100'), member('@signal_e:' + SERVER, 'E'), kind='group')
        state[1] = member(inbox.owner, 'owner')
        with patch.object(inbox, 'mx', return_value=state):
            self.assertEqual(inbox.room_meta('!g', {})['label'], 'Signal conversation')

    def test_chats_stuck_on_the_stand_in_are_retitled_after_the_update(self):
        inbox = self.inbox()
        inbox.learn_me = lambda: None
        stuck, named, group = '!stuck:' + SERVER, '!named:' + SERVER, '!grp:' + SERVER
        old = {'network': 'signal', 'telegram': False, 'v': META_VERSION, 'kind': 'person', 'label': 'Signal conversation', 'names': {}}
        with inbox.store.db() as db:  # what an older release left behind
            db.execute('INSERT INTO room_meta VALUES (?,?)', (stuck, json.dumps(old)))
            db.execute('INSERT INTO room_meta VALUES (?,?)', (group, json.dumps(dict(old, kind='group'))))
        a = inbox.store.identity('signal', stuck, 'Signal conversation')
        b = inbox.store.identity('signal', named, 'Bob')
        g = inbox.store.identity('signal', group, 'Signal conversation', 'group')
        inbox.store.put('sync_token', 'previous')
        for marker in ('meta_members_v%d' % META_VERSION, 'meta_rescan_v%d' % META_VERSION, 'meta_status_channel_v1'):
            inbox.store.put(marker, '1')
        reads = []

        def matrix(path, *args, **kw):
            if path.startswith('/sync?'):
                return {'next_batch': 'next', 'rooms': {'join': {}}}  # no new message in any of them
            if path.endswith('/state'):
                reads.append(path)
                if 'stuck' in path:
                    return self.state(member(inbox.owner, 'owner'), member(self.PEER, '+44 7700 900123'))
                return self.state(member(inbox.owner, 'owner'), kind='group')
            raise AssertionError(path)
        with patch.object(inbox, 'mx', side_effect=matrix):
            inbox.sync()
            inbox.sync()  # once only
        self.assertEqual(inbox.store.person(a['person_id'])['display_name'], '+44 7700 900123')
        self.assertEqual(inbox.store.person(b['person_id'])['display_name'], 'Bob')
        self.assertEqual(inbox.store.person(g['person_id'])['display_name'], 'Signal conversation')
        # only the stuck one-to-one chat and the group an older release cached without a room type are re-read,
        # and not again on the next sync (the group is a real group now that its type is known)
        self.assertEqual(len(reads), 2)

    def test_weaker_sources_name_a_chat_the_room_does_not(self):
        inbox = self.inbox()
        inbox.store.remember_own_names('signal', ['Me Myself'])
        topic = {'type': 'm.room.topic', 'content': {'topic': 'Signal private chat with +44 7700 900222'}}
        ghost = '@signal_7c1e2f0a-3b4d-4e5f-8a9b-0c1d2e3f4a5b:' + SERVER
        cases = [
            ([member(self.PEER, 'Ann', 'invite')], 'Ann'),  # the ghost's join never landed
            ([member(self.PEER), topic], '+44 7700 900222'),  # no name anywhere but the bridge's topic
            ([{'type': 'm.room.name', 'content': {'name': 'Unknown user'}}, member(self.PEER, 'Unknown user'), topic], '+44 7700 900222'),
            ([member(ghost, ghost[1:].split(':')[0]), topic], '+44 7700 900222'),  # Synapse's localpart default
            ([member(self.PEER, 'Ann', 'invite'), member('@signal_b:' + SERVER, 'Bea')], 'Bea'),  # joined wins
            ([{'type': 'm.room.name', 'content': {'name': 'Signal Conversation'}}], 'Signal conversation'),
            ([member(self.PEER, 'Me Myself', 'leave')], 'Signal conversation'),
        ]
        for i, (extra, want) in enumerate(cases):
            state = self.state(*extra)
            state[1] = member(inbox.owner, 'owner')
            with patch.object(inbox, 'mx', return_value=state):
                self.assertEqual(inbox.room_meta('!w%d' % i, {})['label'], want, extra)

    def stuck_box(self, state, contacts=None):
        inbox = self.inbox()
        inbox.learn_me = lambda: None
        room = '!s:' + SERVER
        a = inbox.store.identity('signal', room, 'Signal conversation')
        inbox.store.put('sync_token', 'previous')
        for marker in ('meta_members_v4', 'meta_rescan_v4', 'meta_status_channel_v1', 'dm_labels_v1'):
            inbox.store.put(marker, '1')  # a box that already ran the first repair (16.113)

        def matrix(path, *args, **kw):
            if path.startswith('/sync?'):
                return {'next_batch': 'next', 'rooms': {'join': {}}}
            if path.endswith('/state'):
                return self.state(member(inbox.owner, 'owner'), *state)
            raise AssertionError(path)

        def bridge_api(network, path, *args, **kw):
            if contacts is None:
                raise EngineError('bridge_down', 'down', 503)
            self.assertEqual((network, path), ('signal', '/contacts'))
            return {'contacts': contacts}
        return inbox, a, matrix, bridge_api

    def test_bridge_contact_names_a_chat_with_nothing_in_the_room(self):
        contacts = [{'id': 'x', 'name': 'Unknown user', 'identifiers': ['tel:+44 7700 900333', 'signal:cara.42'],
                     'mxid': self.PEER, 'dm_room_mxid': '!s:' + SERVER}]
        inbox, a, matrix, bridge_api = self.stuck_box([member(self.PEER, 'Unknown user')], contacts)
        with patch.object(inbox, 'mx', side_effect=matrix), patch.object(inbox.connectors, 'request', side_effect=bridge_api):
            inbox.sync()
        self.assertEqual(inbox.store.person(a['person_id'])['display_name'], 'cara.42')  # username, before the number

    def test_bridge_contact_found_by_the_ghost_when_it_has_no_room(self):
        contacts = [{'id': 'x', 'name': '', 'identifiers': ['tel:+44 7700 900333'], 'mxid': self.PEER}]
        inbox, a, matrix, bridge_api = self.stuck_box([member(self.PEER)], contacts)
        with patch.object(inbox, 'mx', side_effect=matrix), patch.object(inbox.connectors, 'request', side_effect=bridge_api):
            inbox.sync()
        self.assertEqual(inbox.store.person(a['person_id'])['display_name'], '+44 7700 900333')  # matched by the ghost

    def test_a_chat_still_stuck_is_reported_without_names_and_retried(self):
        import contextlib, io
        inbox, a, matrix, bridge_api = self.stuck_box([member(self.PEER, 'Ann Secret', 'leave'), member('@signal_q:' + SERVER)])
        inbox.store.remember_own_names('signal', ['Ann Secret'])
        out = io.StringIO()
        with patch.object(inbox, 'mx', side_effect=matrix), patch.object(inbox.connectors, 'request', side_effect=bridge_api), \
                contextlib.redirect_stdout(out):
            inbox.sync()
            inbox.sync()  # within DM_REPAIR_EVERY: no second pass, no second line
        lines = [l for l in out.getvalue().splitlines() if 'dm-label stuck' in l]
        self.assertEqual(len(lines), 1, out.getvalue())
        self.assertIn('network=signal', lines[0])
        for part in ('room_name=absent', 'peers=[absent]', 'others=[leave:own]', 'topic=absent', 'contact=unavailable'):
            self.assertIn(part, lines[0])
        self.assertNotIn('Ann', lines[0])
        self.assertNotIn('!s', lines[0])
        # later the bridge names the contact: the next pass (after DM_REPAIR_EVERY) retitles it, no message needed
        inbox.dm_labels_checked -= 16 * 60
        named = lambda path, *a, **k: [bridge('signal', 'signal', **{'com.beeper.room_type.v2': 'dm'}), member(inbox.owner, 'owner'),
                                       member('@signal_q:' + SERVER, '+1 555 010 2222')] if path.endswith('/state') else matrix(path)
        with patch.object(inbox, 'mx', side_effect=named), patch.object(inbox.connectors, 'request', side_effect=bridge_api):
            inbox.sync()
        self.assertEqual(inbox.store.person(a['person_id'])['display_name'], '+1 555 010 2222')

    def test_a_dm_filed_as_a_group_and_a_stale_list_title_are_repaired(self):
        inbox, a, matrix, bridge_api = self.stuck_box([member(self.PEER, 'Erin')])
        room = '!s:' + SERVER
        with inbox.store.db() as db:
            db.execute("UPDATE identity SET kind='group' WHERE id=?", (a['id'],))
        b = inbox.store.identity('whatsapp', '!wa:' + SERVER, 'Finn')
        with inbox.store.db() as db:  # an older merge left the list title on the stand-in
            db.execute("UPDATE person SET display_name='WhatsApp conversation' WHERE id=?", (b['person_id'],))
        reads = []
        def matrix2(path, *args, **kw):
            if path.endswith('/state'):
                reads.append(path)
                if 'wa' in path:
                    return [bridge('whatsapp', 'whatsapp', **{'com.beeper.room_type.v2': 'dm'}), member(inbox.owner, 'owner'), member('@whatsapp_1:' + SERVER, 'Finn')]
            return matrix(path, *args, **kw)
        with patch.object(inbox, 'mx', side_effect=matrix2), patch.object(inbox.connectors, 'request', side_effect=bridge_api):
            inbox.sync()
        with inbox.store.db() as db:
            kind = db.execute('SELECT kind FROM identity WHERE address=?', (room,)).fetchone()[0]
        self.assertEqual((kind, inbox.store.person(a['person_id'])['display_name']), ('person', 'Erin'))
        self.assertEqual(inbox.store.person(b['person_id'])['display_name'], 'Finn')
        with inbox.store.db() as db:
            db.execute("UPDATE person SET display_name='Signal conversation', name_locked=1 WHERE id=?", (a['person_id'],))
        self.assertEqual(inbox.store.repair_person_titles(), 0)  # a title the owner set is never touched


class SignalNumberTitleTests(Base):
    """Issue 401 (26 Nov): a chat titled with the contact's number while Signal knows their name."""
    ACI = '7c1e2f0a-3b4d-4e5f-8a9b-0c1d2e3f4a5b'
    PEER = '@signal_' + ACI + ':' + SERVER
    NUMBER = '+44 7700 900555'

    def test_bridge_names_contacts_like_the_signal_app(self):
        # Nickname, then the phone-book name, then the profile name; the number only when there is no name.
        setup_connectors(self.root, ['signal'])
        conf = json.loads((self.root / 'signal' / 'config.yaml').read_text())
        self.assertEqual(conf['network']['displayname_template'],
                         '{{or .Nickname .ContactName .ProfileName .PhoneNumber .Username "Unknown user"}}')

    def box(self, looked_up):
        inbox = self.inbox()
        inbox.learn_me = lambda: None
        room = '!n:' + SERVER
        a = inbox.store.identity('signal', room, self.NUMBER)  # what 16.119 left on the box
        inbox.store.put('sync_token', 'previous')
        for marker in ('meta_members_v4', 'meta_rescan_v4', 'meta_status_channel_v1'):
            inbox.store.put(marker, '1')
        state = [bridge('signal', 'signal', **{'com.beeper.room_type.v2': 'dm'}), member(inbox.owner, 'owner'),
                 member(self.PEER, self.NUMBER), {'type': 'm.room.name', 'content': {'name': self.NUMBER}},
                 {'type': 'm.room.topic', 'content': {'topic': 'Signal private chat with ' + self.NUMBER}}]
        calls = []

        def matrix(path, *args, **kw):
            if path.startswith('/sync?'):
                return {'next_batch': 'next', 'rooms': {'join': {}}}  # no new message
            if path.endswith('/state'):
                return state
            raise AssertionError(path)

        def bridge_api(network, path, *args, **kw):
            calls.append((network, path, kw.get('method', args[0] if args else 'GET')))
            if path == '/contacts':
                return {'contacts': [{'id': self.ACI, 'name': self.NUMBER, 'identifiers': ['tel:' + self.NUMBER],
                                      'mxid': self.PEER, 'dm_room_mxid': room}]}
            if path == '/resolve_identifier/' + self.ACI:
                return {'id': self.ACI, 'name': looked_up, 'identifiers': ['tel:' + self.NUMBER], 'mxid': self.PEER}
            raise AssertionError(path)
        return inbox, a, matrix, bridge_api, calls

    def test_a_number_title_takes_the_name_the_bridge_knows_without_a_message(self):
        inbox, a, matrix, bridge_api, calls = self.box('Dana Phonebook')
        with patch.object(inbox, 'mx', side_effect=matrix), patch.object(inbox.connectors, 'request', side_effect=bridge_api):
            inbox.sync()
        self.assertEqual(inbox.store.person(a['person_id'])['display_name'], 'Dana Phonebook')
        self.assertIn(('signal', '/resolve_identifier/' + self.ACI, 'GET'), calls)  # a read, never a write
        # later the room still says the number (the bridge has not renamed the room yet): the name stays
        inbox.store.identity('signal', '!n:' + SERVER, self.NUMBER)
        self.assertEqual(inbox.store.person(a['person_id'])['display_name'], 'Dana Phonebook')

    def test_a_contact_with_no_name_keeps_the_number_and_is_reported_without_it(self):
        import contextlib, io
        inbox, a, matrix, bridge_api, calls = self.box(self.NUMBER)
        out = io.StringIO()
        with patch.object(inbox, 'mx', side_effect=matrix), patch.object(inbox.connectors, 'request', side_effect=bridge_api), \
                contextlib.redirect_stdout(out):
            inbox.sync()
            inbox.dm_labels_checked -= 16 * 60  # the next 15-minute pass: a number is rechecked at most hourly
            inbox.sync()
        self.assertEqual(inbox.store.person(a['person_id'])['display_name'], self.NUMBER)
        self.assertEqual(sum(1 for c in calls if c[1].startswith('/resolve_identifier/')), 1)
        lines = [l for l in out.getvalue().splitlines() if 'dm-label' in l]
        self.assertEqual(len(lines), 1, out.getvalue())
        self.assertIn('dm-label number network=signal', lines[0])
        for part in ('room_name=number', 'peers=[number]', 'topic=number', 'contact=number', 'lookup=number'):
            self.assertIn(part, lines[0])
        self.assertNotIn('7700', lines[0])
        self.assertNotIn(self.ACI, lines[0])
        # an hour later the contact has a name on Signal: the next check finds it
        inbox.dm_labels_checked -= 16 * 60
        inbox.dm_number_tried = {k: v - 3600 for k, v in inbox.dm_number_tried.items()}
        _, _, _, named, _ = self.box('Dana Later')
        with patch.object(inbox, 'mx', side_effect=matrix), patch.object(inbox.connectors, 'request', side_effect=named):
            inbox.sync()
        self.assertEqual(inbox.store.person(a['person_id'])['display_name'], 'Dana Later')

    def test_list_title_on_a_number_takes_the_chats_name(self):
        store = self.inbox().store
        a = store.identity('signal', '!x', 'Erin')
        with store.db() as db:
            db.execute('UPDATE person SET display_name=? WHERE id=?', (self.NUMBER, a['person_id']))
        self.assertEqual(store.repair_person_titles(), 1)
        self.assertEqual(store.person(a['person_id'])['display_name'], 'Erin')
        g = store.identity('signal', '!g', 'Book club', 'group')
        with store.db() as db:
            db.execute('UPDATE person SET display_name=? WHERE id=?', (self.NUMBER, g['person_id']))
        self.assertEqual(store.repair_person_titles(), 0)  # a group's name never becomes a person's title


class SignalNamesakeTests(Base):
    """Issue 401 round 4 (26 Nov): the contact's Signal name is spelled like one of the owner's names. James's box
    logged `dm-label number ... room_name=own channel=own peers=[own] others=[] topic=number contact=name
    lookup=name` and kept the number."""
    OWN_ACI = '11111111-2222-4333-8444-555555555555'
    ACI = '7c1e2f0a-3b4d-4e5f-8a9b-0c1d2e3f4a5b'
    PEER = '@signal_' + ACI + ':' + SERVER
    NUMBER = '+66 81 234 5678'
    NAME = 'Sam Carter'

    def box(self, peer_name=None, looked_up=None, own_known=True, own_names=('Sam Carter',)):
        inbox = self.inbox()
        inbox.learn_me = lambda: None
        if own_known:
            inbox.mine.add(own_ghost('signal', self.OWN_ACI))
        inbox.store.remember_own_names('signal', ['+66 89 999 0000', 'James'])
        inbox.store.remember_own_names('telegram', list(own_names))
        room = '!n:' + SERVER
        a = inbox.store.identity('signal', room, self.NUMBER)  # what 16.127 left on the box
        inbox.store.put('sync_token', 'previous')
        for marker in ('meta_members_v4', 'meta_rescan_v4', 'meta_status_channel_v1'):
            inbox.store.put(marker, '1')
        name = self.NAME if peer_name is None else peer_name
        state = [bridge('signal', 'signal', **{'com.beeper.room_type.v2': 'dm', 'channel': {'displayname': name}}),
                 member(inbox.owner, 'owner'), member(self.PEER, name), {'type': 'm.room.name', 'content': {'name': name}},
                 {'type': 'm.room.topic', 'content': {'topic': 'Signal private chat with ' + self.NUMBER}}]
        looked_up = self.NAME if looked_up is None else looked_up

        def matrix(path, *args, **kw):
            if path.startswith('/sync?'):
                return {'next_batch': 'next', 'rooms': {'join': {}}}  # no new message
            if path.endswith('/state'):
                return state
            raise AssertionError(path)

        def bridge_api(network, path, *args, **kw):
            if path == '/contacts':
                return {'contacts': [{'id': self.ACI, 'name': looked_up, 'identifiers': ['tel:' + self.NUMBER],
                                      'mxid': self.PEER, 'dm_room_mxid': room}]}
            if path == '/resolve_identifier/' + self.ACI:
                return {'id': self.ACI, 'name': looked_up, 'identifiers': ['tel:' + self.NUMBER], 'mxid': self.PEER}
            raise AssertionError(path)
        return inbox, a, matrix, bridge_api, state

    def run_sync(self, inbox, matrix, bridge_api):
        import contextlib, io
        out = io.StringIO()
        with patch.object(inbox, 'mx', side_effect=matrix), patch.object(inbox.connectors, 'request', side_effect=bridge_api), \
                contextlib.redirect_stdout(out):
            inbox.sync()
        return [l for l in out.getvalue().splitlines() if 'dm-label' in l]

    def test_the_contacts_name_wins_when_it_is_spelled_like_an_owner_name(self):
        inbox, a, matrix, bridge_api, state = self.box()
        lines = self.run_sync(inbox, matrix, bridge_api)
        self.assertEqual(inbox.store.person(a['person_id'])['display_name'], self.NAME)
        self.assertEqual(lines, [])  # no longer on a number: nothing to report
        # the next state change or message keeps the name; a number never takes it back
        inbox.rooms.pop('!n:' + SERVER)
        with patch.object(inbox, 'mx', return_value=state):
            self.assertEqual(inbox.room_meta('!n:' + SERVER, {'state': {'events': [state[-1]]}})['label'], self.NAME)
        inbox.store.identity('signal', '!n:' + SERVER, self.NUMBER)
        self.assertEqual(inbox.store.person(a['person_id'])['display_name'], self.NAME)
        self.assertEqual(inbox.store.repair_person_titles(), 0)

    def test_the_lookup_name_beats_the_number_when_the_room_only_has_the_number(self):
        inbox, a, matrix, bridge_api, state = self.box(peer_name=self.NUMBER)
        self.run_sync(inbox, matrix, bridge_api)
        self.assertEqual(inbox.store.person(a['person_id'])['display_name'], self.NAME)
        # a later state read (the room still says the number) keeps the name the lookup found
        inbox.rooms.pop('!n:' + SERVER)
        with patch.object(inbox, 'mx', return_value=state):
            inbox.room_meta('!n:' + SERVER, {'state': {'events': [state[-1]]}})
        inbox.store.identity('signal', '!n:' + SERVER, self.NUMBER)
        self.assertEqual(inbox.store.person(a['person_id'])['display_name'], self.NAME)

    def test_unknown_own_account_keeps_the_owner_name_rule(self):
        # The box does not know the owner's own Signal account yet: the member could be the owner, so no change.
        inbox, a, matrix, bridge_api, _ = self.box(own_known=False)
        lines = self.run_sync(inbox, matrix, bridge_api)
        self.assertEqual(inbox.store.person(a['person_id'])['display_name'], self.NUMBER)
        self.assertEqual(len(lines), 1)
        for part in ('dm-label number', 'room_name=own', 'peers=[own]', 'contact=own', 'lookup=own'):
            self.assertIn(part, lines[0])  # the line now says the name is spelled like an owner name
        self.assertNotIn('Sam', lines[0])
        self.assertNotIn('5678', lines[0])

    def test_the_owners_own_ghost_named_after_the_owner_is_never_the_title(self):
        inbox, a, matrix, bridge_api, state = self.box()
        own = own_ghost('signal', self.OWN_ACI)
        state[2] = member(own, self.NAME)
        def lookup_owner(network, path, *args, **kw):
            if path == '/contacts':
                return {'contacts': [{'id': self.OWN_ACI, 'name': self.NAME, 'mxid': own}]}
            raise AssertionError(path)  # no other member: no lookup
        self.run_sync(inbox, matrix, lookup_owner)
        self.assertEqual(inbox.store.person(a['person_id'])['display_name'], self.NUMBER)

    def test_other_names_and_groups_are_unchanged(self):
        inbox, a, matrix, bridge_api, _ = self.box(own_names=('Someone Else',))
        self.run_sync(inbox, matrix, bridge_api)
        self.assertEqual(inbox.store.person(a['person_id'])['display_name'], self.NAME)

    def test_a_contact_with_no_name_keeps_the_number(self):
        inbox, a, matrix, bridge_api, _ = self.box(looked_up=self.NUMBER, peer_name=self.NUMBER)
        lines = self.run_sync(inbox, matrix, bridge_api)
        self.assertEqual(inbox.store.person(a['person_id'])['display_name'], self.NUMBER)  # no name at all
        self.assertIn('lookup=number', lines[0])

    def test_a_group_without_a_name_is_unchanged(self):
        inbox = self.inbox()
        inbox.mine.add(own_ghost('signal', self.OWN_ACI))
        inbox.store.remember_own_names('telegram', [self.NAME])
        state = [bridge('signal', 'signal', **{'com.beeper.room_type.v2': 'group'}), member(inbox.owner, 'owner'),
                 member(self.PEER, self.NAME), member('@signal_e:' + SERVER, 'E')]
        with patch.object(inbox, 'mx', return_value=state):
            self.assertEqual(inbox.room_meta('!g', {})['label'], 'Signal conversation')


class BackfillConfigTests(Base):
    def test_templates_enable_forward_backfill_and_keep_secrets_on_rerun(self):
        setup_connectors(self.root, EXTRA_NETWORKS)
        secrets_before = (self.root / 'unified' / 'connector-secrets.json').read_bytes()
        configs = {n: json.loads((self.root / n / 'config.yaml').read_text()) for n in EXTRA_NETWORKS}
        for name, conf in configs.items():
            self.assertTrue(conf['backfill']['enabled'], name)
            self.assertEqual((conf['backfill']['max_initial_messages'], conf['backfill']['max_catchup_messages']), (500, 500))  # issue 451
            self.assertFalse(conf['backfill']['queue']['enabled'])  # needs Beeper batch sending
            self.assertEqual(conf['backfill']['unread_hours_threshold'], 720)
        hs = configs['whatsapp']['network']['history_sync']
        self.assertTrue(hs['request_full_sync'])
        self.assertEqual(hs['max_initial_conversations'], -1)
        self.assertFalse(hs['backwards_on_demand'])
        # An existing install (old generated config, backfill off) is upgraded by the
        # next connector-init run without rotating any credential.
        old = configs['line']
        old['backfill']['enabled'] = False
        (self.root / 'line' / 'config.yaml').write_text(json.dumps(old))
        setup_connectors(self.root, EXTRA_NETWORKS)
        self.assertEqual(secrets_before, (self.root / 'unified' / 'connector-secrets.json').read_bytes())
        again = json.loads((self.root / 'line' / 'config.yaml').read_text())
        self.assertTrue(again['backfill']['enabled'])
        self.assertEqual(again['appservice']['as_token'], old['appservice']['as_token'])
        self.assertEqual(again['provisioning']['shared_secret'], old['provisioning']['shared_secret'])
        self.assertTrue(again['double_puppet']['secrets']['messenger.internal'].startswith('as_token:'))
        template_keys = set(json.loads((Path(__file__).resolve().parents[1] / 'plumbing' / 'line-template.json').read_text())['backfill'])
        self.assertEqual(set(again['backfill']), template_keys)  # no invented keys

    def test_telegram_initial_history_raised(self):
        conf = json.loads((self.root / 'telegram' / 'config.yaml').read_text())
        self.assertEqual((conf['backfill']['enabled'], conf['backfill']['max_initial_messages']), (True, 500))  # issue 451
        self.assertFalse(conf['backfill']['queue']['enabled'])


if __name__ == '__main__':
    unittest.main()


class WhatsAppLidTitleTests(Base):
    """Issue 539: a WhatsApp contact under a privacy ID (LID) titled with a masked number ('+152****7550')."""
    LID = 'lid-229021078028486'
    PEER = '@whatsapp_lid-229021078028486:' + SERVER
    MASKED = '+152****7550'
    NUMBER = '+15206687550'

    def test_a_masked_number_is_a_stand_in_and_numbers_read_like_people_write_them(self):
        from unified import label_rank, label_kind, masked_number, pretty_number, dm_label, number_matches
        for masked in (self.MASKED, '+1∙∙∙∙∙∙∙∙50', '+1 52∙∙∙∙∙∙50', '***7550'):
            self.assertTrue(masked_number(masked), masked)
            self.assertEqual(label_rank(masked), 0, masked)
            self.assertEqual(label_kind(masked), 'masked')
        for other in ('Josh', '+1 520-668-7550', 'R2-D2', '*NSYNC'):
            self.assertFalse(masked_number(other), other)
        self.assertEqual(pretty_number(self.NUMBER), '+1 520-668-7550')
        self.assertEqual(pretty_number('+447700900123'), '+447700900123')
        self.assertEqual(pretty_number('Josh'), 'Josh')
        # the masked number stays only as the last resort, ahead of the generic stand-in
        self.assertEqual(dm_label('person', None, [self.MASKED], set(), 'WhatsApp conversation'), self.MASKED)
        self.assertEqual(dm_label('person', None, [self.NUMBER], set(), 'WhatsApp conversation'), '+1 520-668-7550')
        for q in ('+1 520-668-7550', self.NUMBER, '520-668-7550', '(520) 668-7550', '5206687550', '0015206687550'):
            self.assertTrue(number_matches(q, ['Josh', '+1 520-668-7550']), q)
        self.assertFalse(number_matches('7550', [self.MASKED]))

    def box(self, looked_up, known=True):
        inbox = self.inbox()
        inbox.learn_me = lambda: None
        inbox.mine = {'@whatsapp_447700900999:' + SERVER}
        dm, group = '!josh:' + SERVER, '!grp:' + SERVER
        inbox.store.put('sync_token', 'previous')
        for marker in ('meta_members_v4', 'meta_rescan_v4', 'meta_status_channel_v1'):
            inbox.store.put(marker, '1')
        name = {'v': self.MASKED}
        calls = []

        def state(room):
            if room == group:
                return [bridge('whatsapp', 'whatsapp', **{'com.beeper.room_type.v2': 'group'}), member(inbox.owner, 'owner'),
                        member(self.PEER, name['v']), member('@whatsapp_lid-1:' + SERVER, 'Ann'),
                        {'type': 'm.room.name', 'content': {'name': 'Hiking'}}]
            return [bridge('whatsapp', 'whatsapp', **{'com.beeper.room_type.v2': 'dm'}), member(inbox.owner, 'owner'), member(self.PEER, name['v'])]

        def matrix(path, *args, **kw):
            if path.startswith('/sync?'):
                return {'next_batch': 'next', 'rooms': {'join': {}}}  # no new message anywhere
            if path.endswith('/state'):
                return state(dm if 'josh' in path else group)
            raise AssertionError(path)

        def bridge_api(network, path, *args, **kw):
            calls.append((network, path, kw.get('method', args[0] if args else 'GET')))
            if path == '/contacts':
                return {'contacts': []}  # not a saved contact
            if path == '/resolve_identifier/' + self.LID:
                if not known:  # the bridge's LID map has no number for this contact (yet)
                    return {'id': self.LID, 'name': self.MASKED, 'mxid': self.PEER}
                name['v'] = looked_up  # mautrix-whatsapp renames its contact as it answers
                return {'id': self.LID, 'name': looked_up, 'identifiers': ['tel:' + self.NUMBER], 'mxid': self.PEER}
            raise AssertionError(path)
        # what an older release left on the box: both chats seen with the masked name, messages stored under it
        with patch.object(inbox, 'mx', side_effect=matrix):
            metas = {room: inbox.room_meta(room, {}) for room in (dm, group)}
        ids = {room: inbox.store.identity('whatsapp', room, metas[room]['label'], metas[room]['kind']) for room in (dm, group)}
        for i, room in enumerate((dm, group)):
            inbox.store.add_message('$m%d' % i, ids[room], self.MASKED, False, 'see you on the 25th', 1766620800000 + i)
        return inbox, ids, matrix, bridge_api, calls

    def handler(self, inbox):
        h = Mock()
        h.service.unified = inbox
        return h

    def test_masked_title_takes_the_real_number_without_a_message_and_any_format_finds_it(self):
        import agent_tools
        inbox, ids, matrix, bridge_api, calls = self.box(self.NUMBER)
        dm = ids['!josh:' + SERVER]
        self.assertEqual(inbox.store.person(dm['person_id'])['display_name'], self.MASKED)  # before
        with patch.object(inbox, 'mx', side_effect=matrix), patch.object(inbox.connectors, 'request', side_effect=bridge_api):
            inbox.sync()
        self.assertEqual(inbox.store.person(dm['person_id'])['display_name'], '+1 520-668-7550')
        self.assertIn(('whatsapp', '/resolve_identifier/' + self.LID, 'GET'), calls)  # a read of the bridge's own store
        self.assertFalse([c for c in calls if c[2] != 'GET'])
        for q in ('+1 520-668-7550', self.NUMBER, '520-668-7550', '(520) 668-7550', '5206687550'):
            got = agent_tools.list_chats(self.handler(inbox), None, {'query': q})['chats']
            self.assertEqual([c['title'] for c in got], ['+1 520-668-7550'], q)
            self.assertNotIn('_numbers', got[0])
        # the shared group: the member and the sender of earlier messages lose the masked number too
        group = ids['!grp:' + SERVER]
        rows = inbox.store.messages(group['person_id'], None, 10)
        self.assertEqual([r['sender'] for r in rows], [self.NUMBER])
        self.assertEqual(inbox.store.person(group['person_id'])['display_name'], 'Hiking')

    def test_a_push_name_titles_the_chat_and_the_number_still_finds_it(self):
        import agent_tools
        inbox, ids, matrix, bridge_api, calls = self.box('Josh')
        dm = ids['!josh:' + SERVER]
        with patch.object(inbox, 'mx', side_effect=matrix), patch.object(inbox.connectors, 'request', side_effect=bridge_api):
            inbox.sync()
        self.assertEqual(inbox.store.person(dm['person_id'])['display_name'], 'Josh')
        for q in ('Josh', '+1 520-668-7550', '5206687550', '(520) 668-7550'):
            got = agent_tools.list_chats(self.handler(inbox), None, {'query': q, 'kind': 'person'})['chats']
            self.assertEqual([c['title'] for c in got], ['Josh'], q)
        person = [p for p in inbox.store.people('person') if p['id'] == dm['person_id']][0]
        self.assertEqual(person['accounts'][0]['phone'], '+1 520-668-7550')
        for room in ids.values():
            self.assertEqual([r['sender'] for r in inbox.store.messages(room['person_id'], None, 10)], ['Josh'])

    def test_unknown_number_keeps_the_masked_title_and_asks_again_later_only(self):
        inbox, ids, matrix, bridge_api, calls = self.box(None, known=False)
        dm = ids['!josh:' + SERVER]
        with patch.object(inbox, 'mx', side_effect=matrix), patch.object(inbox.connectors, 'request', side_effect=bridge_api):
            inbox.sync()
            inbox.dm_labels_checked -= 16 * 60
            inbox.sync()
        self.assertEqual(inbox.store.person(dm['person_id'])['display_name'], self.MASKED)
        # once per pass for the chat, once an hour for the contact: never a stream of lookups
        self.assertLessEqual(sum(1 for c in calls if c[1].startswith('/resolve_identifier/')), 3)
