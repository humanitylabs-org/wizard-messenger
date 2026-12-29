"""Issue 967: Disconnect removes a network's chats from Messages and from the box's store, for every network.

Synapse's admin API is a stand-in holding rooms and files; the store, drafts and media cache are Messenger's own. The
bridge's start script runs in a real shell with a stand-in bridge.
"""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, unquote, urlsplit

import disconnect
from connector_inbox import ConnectorInbox
from connector_setup import EXTRA_NETWORKS, setup_connectors
from connectors import MATRIX_NETWORKS
from drafts import Drafts
from engine import EngineError
from unified_setup import setup

SERVER = 'messenger.internal'
REPO = Path(__file__).resolve().parents[1]


class FakeSynapse:
    """rooms: {id: (creator, [media ids])}; files: {media id: (uploader, created_ts)}."""
    def __init__(self):
        self.rooms, self.files, self.down = {}, {}, False

    def __call__(self, base, path, method='GET', body=None, token='', timeout=15):
        assert token == 'admin-token'
        if self.down:
            raise EngineError('upstream_unavailable', 'away', 503)
        url = urlsplit(path)
        parts = [unquote(p) for p in url.path.removeprefix('/_synapse/admin/').split('/')]
        start = int(parse_qs(url.query).get('from', ['0'])[0])
        if parts == ['v1', 'rooms']:  # one room a page: paging must be followed
            rows = [{'room_id': r, 'creator': c} for r, (c, _) in self.rooms.items()]
            return {'rooms': rows[start:start + 1], **({'next_batch': start + 1} if start + 1 < len(rows) else {})}
        if parts[:2] == ['v1', 'room']:
            return {'local': ['mxc://%s/%s' % (SERVER, m) for m in self.rooms[parts[2]][1]], 'remote': []}
        if parts[:2] == ['v2', 'rooms'] and method == 'DELETE':
            assert body['purge'] is True
            self.rooms.pop(parts[2])
            return {'delete_id': 'd1'}
        if parts[:3] == ['v2', 'rooms', 'delete_status']:
            return {'status': 'complete'}
        if parts[:3] == ['v1', 'statistics', 'users']:
            return {'users': [{'user_id': u} for u in sorted({u for u, _ in self.files.values()})]}
        if parts[:2] == ['v1', 'users']:
            return {'media': [{'media_id': m, 'created_ts': at} for m, (u, at) in self.files.items() if u == parts[2]]}
        if parts[:2] == ['v1', 'media'] and method == 'DELETE':
            if self.files.pop(parts[3], None) is None:
                raise EngineError('upstream_rejected', 'Upstream rejected the request (M_NOT_FOUND)', 502)
            return {'total': 1}
        raise AssertionError((method, path))


class DisconnectTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR'))
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        with patch.dict(os.environ, {'TELEGRAM_API_ID': '1', 'TELEGRAM_API_HASH': '0' * 32}):
            setup(self.root)
        setup_connectors(self.root, EXTRA_NETWORKS)
        self.synapse = FakeSynapse()
        for p in (patch.object(disconnect, 'http', self.synapse), patch.object(disconnect, 'BRIDGE_WAIT', 0),
                  patch.object(disconnect, 'RETRY', 0.05), patch.object(disconnect, 'STOPPING', 0.01)):
            p.start()
            self.addCleanup(p.stop)
        self.inbox = self.open()
        self.drafts = Drafts(self.root)
        self.inbox.drafts_forget = self.drafts.forget_people

    def open(self):
        engine = Mock()
        engine.status.return_value = {'state': 'dormant'}
        inbox = ConnectorInbox(self.root, engine, sender=Mock(return_value={}))
        self.addCleanup(inbox.store._conn.close)
        self.addCleanup(lambda: (inbox.close(), self.worker_done(inbox)))
        inbox.admin_token = lambda: 'admin-token'
        return inbox

    def chat(self, network, media=''):
        """One chat with a message, a picture, the contact's profile picture and the cached copies of both."""
        room, ghost = '!%s:%s' % (network, SERVER), '@%s_77:%s' % (network, SERVER)
        picture = media or network + 'pic'
        self.synapse.rooms[room] = ('@%sbot:%s' % (network, SERVER), [picture])
        self.synapse.files.setdefault(picture, (ghost, 5))
        self.synapse.files[network + 'face'] = (ghost, 5)
        store = self.inbox.store
        identity = store.identity(network, room, 'Ana')
        store.add_message('$t' + network, identity, 'Ana', False, 'hello', 1)
        store.add_message('$p' + network, identity, 'Ana', False, '', 2, msgtype='m.image',
                          media={'mxc': 'mxc://%s/%s' % (SERVER, picture), 'mime': 'image/png'})
        store.put('history_gap:' + room, 'x')
        with store.db() as db:
            db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', (room, '{}'))
        cache = self.inbox.root / 'media-cache'
        cache.mkdir(exist_ok=True)
        for name in disconnect.cache_names('mxc://%s/%s' % (SERVER, picture)):
            (cache / name).write_text('x')
            (cache / (name + '.type')).write_text('image/png')
        return room, identity

    def rows(self, sql):
        with self.inbox.store.db() as db:
            return [tuple(r) for r in db.execute(sql).fetchall()]

    @staticmethod
    def worker_done(inbox):
        worker = inbox.disconnector.worker
        if worker is not None:
            worker.join(10)

    def finish(self, inbox=None):
        inbox = inbox or self.inbox
        self.worker_done(inbox)
        self.assertEqual(inbox.disconnector.jobs, {})

    def bridge_restarted(self, network):
        marker = self.root / network / 'disconnected'
        self.assertTrue(marker.is_file())
        marker.unlink()

    def disconnect(self, network):
        """Disconnect, and the bridge is back at once."""
        self.inbox.connectors.dispatch('POST', [network, 'disconnect'], {})
        self.bridge_restarted(network)

    def test_every_network_leaves_nothing_and_touches_no_other(self):
        for network in MATRIX_NETWORKS:
            self.chat(network)
        left = set(MATRIX_NETWORKS)
        for network in sorted(MATRIX_NETWORKS):
            with self.subTest(network):
                self.inbox.connectors.dispatch('POST', [network, 'disconnect'], {})
                left.discard(network)
                self.assertEqual({n for n, in self.rows('SELECT network FROM identity')}, left)  # at once
                self.assertEqual(set(self.synapse.files), {n + x for n in left | {network} for x in ('pic', 'face')})
                self.bridge_restarted(network)
                self.finish()
                self.assertEqual({r[1:-len(SERVER) - 1] for r in self.synapse.rooms}, left)
                self.assertEqual(set(self.synapse.files), {n + x for n in left for x in ('pic', 'face')})
        for table in ('person', 'message', 'room_meta', 'normalized_message'):
            self.assertEqual(self.rows('SELECT * FROM ' + table), [], table)
        self.assertEqual(self.rows("SELECT * FROM kv WHERE key LIKE 'history_gap:%'"), [])
        self.assertEqual(list((self.inbox.root / 'media-cache').iterdir()), [])

    def test_rooms_left_at_an_earlier_disconnect_go_too(self):
        self.synapse.rooms = {'!old:x': ('@telegrambot:' + SERVER, []), '!space:x': ('@telegrambot:' + SERVER, []),
                              '!call:x': ('@wizard-calls:' + SERVER, []), '!odd:x': ('@telegrambotany:' + SERVER, [])}
        self.disconnect('telegram')
        self.finish()
        self.assertEqual(set(self.synapse.rooms), {'!call:x', '!odd:x'})

    def test_a_picture_forwarded_to_another_network_stays(self):
        self.chat('whatsapp', media='shared')
        self.chat('signal', media='shared')
        self.disconnect('whatsapp')
        self.finish()
        self.assertEqual(set(self.synapse.files), {'shared', 'signalface'})
        self.assertTrue(any((self.inbox.root / 'media-cache').iterdir()))

    def test_drafts_of_the_chat_go_with_it(self):
        ids = {}
        for network in ('whatsapp', 'signal'):
            _, identity = self.chat(network)
            made = self.drafts.dispatch('POST', [], {'person_id': identity['person_id'], 'identity_id': identity['id'], 'text': 'x'},
                                        self.inbox, owner=True)
            ids[network] = made['draft']['id']
        self.disconnect('whatsapp')
        self.assertEqual(list(self.drafts.rows), [ids['signal']])

    def test_merged_person_keeps_the_other_network(self):
        _, gone = self.chat('whatsapp')
        _, kept = self.chat('signal')
        with self.inbox.store.db() as db:
            db.execute('UPDATE identity SET person_id=? WHERE id=?', (kept['person_id'], gone['id']))
            db.execute('UPDATE person SET preferred_identity=? WHERE id=?', (gone['id'], kept['person_id']))
        self.disconnect('whatsapp')
        self.finish()
        self.assertEqual(self.rows('SELECT id,preferred_identity FROM person WHERE id=%r' % kept['person_id']), [(kept['person_id'], None)])

    def test_restart_in_the_middle_carries_on(self):
        self.chat('line')
        self.synapse.down = True
        self.disconnect('line')
        self.inbox.stop.set()
        self.worker_done(self.inbox)
        self.assertEqual(len(self.synapse.rooms), 1)
        self.synapse.down = False
        again = self.open()
        again.disconnector.start()
        self.finish(again)
        self.assertEqual((self.synapse.rooms, self.synapse.files), ({}, {}))

    def test_sign_in_waits_for_the_bridge_and_new_files_stay(self):
        self.synapse.down = True
        self.inbox.connectors.dispatch('POST', ['slack', 'disconnect'], {})
        start = lambda: self.inbox.connectors.dispatch('POST', ['slack', 'start'], {'flow': 'token'})
        with self.assertRaises(EngineError) as refused:
            start()
        self.assertEqual(refused.exception.code, 'still_disconnecting')
        self.synapse.rooms['!late:x'] = ('@slackbot:' + SERVER, [])  # made by the old bridge while it was stopping
        self.synapse.files['late'] = ('@slack_1:' + SERVER, int(time.time() * 1000))
        self.bridge_restarted('slack')
        with self.assertRaises(EngineError):
            start()  # the old rooms are not listed yet
        self.assertTrue(self.inbox.disconnector.covers('slack', '!any:x'))
        self.assertFalse(self.inbox.disconnector.covers('signal', '!any:x'))
        self.synapse.files['new'] = ('@slack_1:' + SERVER, int(time.time() * 1000) + 60000)
        self.synapse.down = False
        self.finish()
        self.assertEqual(set(self.synapse.files), {'new'})  # uploaded after Disconnect: the next sign-in's
        self.assertEqual(self.synapse.rooms, {})
        self.inbox.disconnector.ready_for_sign_in('slack')

    def test_a_refused_sign_out_removes_nothing(self):
        self.chat('whatsapp')
        self.inbox.sender.side_effect = EngineError('owner_transport_failed', 'no', 502)
        with self.assertRaises(EngineError):
            self.inbox.connectors.dispatch('POST', ['whatsapp', 'disconnect'], {})
        self.assertEqual(self.inbox.disconnector.jobs, {})
        self.assertEqual(len(self.rows('SELECT id FROM message')), 2)
        self.assertFalse((self.root / 'whatsapp' / 'disconnected').exists())

    def test_pre_move_backup_goes_only_once_moved(self):
        backup = self.root / 'matrix' / 'homeserver.db.pre-postgres'
        for state, stays in (('failed', True), ('moved', False)):
            backup.write_text('x')
            (self.root / 'matrix' / 'postgres-move.json').write_text(json.dumps({'state': state}))
            self.disconnect('signal')
            self.finish()
            self.assertEqual(backup.exists(), stays, state)

    def test_sticker_lists_of_the_network_go(self):
        with self.inbox._sticker_lock:
            self.inbox.sticker_held().update(tg={'/p': {'at': 1, 'raw': {}}}, line={'at': 1, 'packs': []})
        self.inbox.forget_stickers('signal')
        self.assertEqual(len(self.inbox.sticker_held()['tg']), 1)
        self.inbox.forget_stickers('telegram')
        self.assertEqual(self.inbox.sticker_held()['tg'], {})
        self.inbox.forget_stickers('line')
        self.assertNotIn('line', json.loads(self.inbox.sticker_store().read_text()))


class BridgeStartTests(unittest.TestCase):
    def test_every_bridge_starts_through_it(self):
        lines = [l for l in (REPO / 'runtipi' / 'docker-compose.yml').read_text().splitlines()
                 if re.search(r'exec /usr/bin/\S+ -c /data/config.yaml', l)]
        self.assertEqual(len(lines), len(MATRIX_NETWORKS))
        for line in lines:
            self.assertIn('done; [ ! -f /data/bridge_start.sh ] || . /data/bridge_start.sh; mkdir -p /data/tmp', line)

    def test_disconnected_stops_the_bridge_and_the_next_start_is_empty(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as folder:
            data = Path(folder)
            script = data / 'bridge_start.sh'
            script.write_text((REPO / 'plumbing' / 'bridge_start.sh').read_text().replace('/data/', folder + '/'))
            keep = ('config.yaml', 'configured', 'application.json')
            for name in keep + ('slack.db', 'slack.db-wal', 'wizard-errors.log'):
                (data / name).write_text('x')
            run = lambda: subprocess.Popen(['sh', '-c', '. %s; exec sleep 60' % script], start_new_session=True)
            bridge = run()
            time.sleep(0.5)
            self.assertIsNone(bridge.poll())
            self.assertTrue((data / 'slack.db').exists())  # an ordinary start keeps everything
            (data / 'disconnected').touch()
            self.assertEqual(bridge.wait(8), -15)
            bridge = run()
            time.sleep(0.5)
            os.killpg(bridge.pid, 9)
            bridge.wait(5)
            self.assertEqual(sorted(p.name for p in data.iterdir()), sorted(keep + ('bridge_start.sh',)))


if __name__ == '__main__':
    unittest.main()
