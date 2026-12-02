"""Issue 540: an account the network refuses is not "connected", even while its bridge says CONNECTED."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bridge_health
from bridge_health import BridgeHealth, refusal, BRIDGE_ERROR_LOG
from unified_setup import setup
from connector_setup import setup_connectors
from connector_inbox import ConnectorInbox

T0 = 1_796_000_000.0  # a fixed "now"


def iso(t):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(t, timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f') + '123Z'  # zerolog's nanoseconds


def frame_error(t, thread):
    """mautrix-meta v0.2610.0's own line (dgw persistentstream receiveFrame + igconnector getAndResyncThread)."""
    return json.dumps({'level': 'error', 'stream_id': 7, 'time': iso(t), 'message': 'Failed to handle frame',
                       'error': 'failed to get thread info for %s: 1357031: The content you requested cannot be displayed right now' % thread})


OTHER = json.dumps({'level': 'error', 'error': 'request error: dial tcp: lookup matrix: no such host', 'time': iso(T0), 'message': 'Request failed'})


class Clock:
    def __init__(self, t): self.t = t
    def __call__(self): return self.t


class BridgeHealthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR'))
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.log = self.root / 'instagram' / BRIDGE_ERROR_LOG
        self.log.parent.mkdir(parents=True)
        self.clock = Clock(T0)
        self.newest = {}
        self.health = BridgeHealth(self.root, lambda n: self.newest.get(n, 0), clock=self.clock)

    def write(self, *lines):
        with open(self.log, 'a') as f:
            f.write(''.join(l + '\n' for l in lines))

    def refuse(self, n, start=T0 - 600, threads=4):
        self.write(*(frame_error(start + i * 30, '3401%04d' % (i % threads)) for i in range(n)))

    def test_real_line_is_a_refusal_and_others_are_not(self):
        at, target = refusal('instagram', frame_error(T0, '340282366841710301'), 0)
        self.assertAlmostEqual(at, T0, places=3)
        self.assertEqual(target, '340282366841710301')
        self.assertIsNone(refusal('instagram', OTHER, 0))
        self.assertIsNone(refusal('instagram', 'not json', 0))
        self.assertIsNone(refusal('signal', frame_error(T0, '1'), 0), 'only networks with known refusal codes')
        self.assertIsNone(refusal('instagram', json.dumps({'level': 'warn', 'error': '1357031: x'}), 0))

    def test_no_file_or_a_few_errors_keep_it_connected(self):
        self.assertIsNone(self.health.refused('instagram'))
        self.refuse(4)
        self.write(OTHER, OTHER, OTHER)
        self.assertIsNone(self.health.refused('instagram'))

    def test_repeated_refusals_on_several_chats_mark_it_refused_with_the_reason(self):
        self.refuse(12)
        r = self.health.refused('instagram')
        self.assertEqual(r['reason'], 'Instagram is refusing this account. Open Instagram to unlock it, then reconnect.')
        self.assertEqual(r['since'], int(T0 - 600))
        self.assertEqual(r['count'], 8)
        self.assertEqual(self.health.refused('instagram')['count'], 8, 'a line is read once')
        self.refuse(2, start=T0 - 10)
        self.assertEqual(self.health.refused('instagram')['count'], 10)

    def test_one_chat_alone_is_not_the_account(self):
        self.refuse(12, threads=1)
        self.assertIsNone(self.health.refused('instagram'))

    def test_spread_out_errors_do_not_add_up(self):
        self.write(*(frame_error(T0 - 5 * 3600 + i * 3600, '3401%d' % i) for i in range(5)))  # one an hour
        self.assertIsNone(self.health.refused('instagram'))

    def test_a_new_incoming_message_means_it_works_again(self):
        self.refuse(12)
        self.newest['instagram'] = int((T0 - 700) * 1000)  # older than the refusals: still refused
        self.assertIsNotNone(self.health.refused('instagram'))
        self.newest['instagram'] = int((T0 + 5) * 1000)
        self.assertIsNone(self.health.refused('instagram'))
        self.assertIsNone(self.health.refused('instagram'))
        self.refuse(6, start=T0 + 60)  # and it can break again
        self.clock.t = T0 + 400
        self.assertIsNotNone(self.health.refused('instagram'))

    def test_signing_in_again_clears_it_and_older_lines_never_return(self):
        self.refuse(12)
        self.assertIsNotNone(self.health.refused('instagram'))
        self.clock.t = T0 + 5
        self.health.signed_in('instagram')
        self.assertIsNone(self.health.refused('instagram'))
        fresh = BridgeHealth(self.root, clock=self.clock)  # a restarted Messenger rereads the file
        self.assertIsNotNone(fresh.refused('instagram'))

    def test_quiet_for_hours_clears_it(self):
        self.refuse(12)
        self.clock.t = T0 + bridge_health.QUIET + 60
        self.assertIsNone(self.health.refused('instagram'))

    def test_restart_rereads_the_newest_part_and_rotation_starts_over(self):
        self.write('x' * 300 + OTHER)  # a long first line, cut by the tail read
        self.refuse(12)
        with patch.object(bridge_health, 'TAIL', self.log.stat().st_size - 100):
            self.assertIsNotNone(BridgeHealth(self.root, clock=self.clock).refused('instagram'))
        self.assertIsNotNone(self.health.refused('instagram'))
        os.rename(self.log, str(self.log) + '.1')  # the bridge's rotation: a new file, new lines
        self.write(frame_error(T0 + 1, '1'))
        self.assertEqual(self.health.refused('instagram')['count'], 9)

    def test_half_written_line_waits_for_its_end(self):
        line = frame_error(T0, '9')
        self.refuse(4)
        with open(self.log, 'a') as f: f.write(line[:40])
        self.assertIsNone(self.health.refused('instagram'))
        with open(self.log, 'a') as f: f.write(line[40:] + '\n')
        self.assertIsNotNone(self.health.refused('instagram'))


class ConnectorStatusTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR'))
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        with patch.dict(os.environ, {'TELEGRAM_API_ID': '', 'TELEGRAM_API_HASH': ''}):
            setup(self.root)
        setup_connectors(self.root, ('instagram',))

    def test_every_bridge_also_writes_its_errors_where_messenger_reads_them(self):
        for name in ('instagram', 'facebook', 'whatsapp', 'signal', 'line', 'slack'):
            logging = json.loads((self.root / name / 'config.yaml').read_text())['logging']
            # Issue 562: the capped file keeps warnings too (disconnects, failed reconnects); the container log stays errors.
            self.assertEqual(logging['min_level'], 'warn')
            self.assertIn({'type': 'stdout', 'format': 'json', 'min_level': 'error'}, logging['writers'])
            writer = next(w for w in logging['writers'] if w['type'] == 'file')
            self.assertEqual(writer['filename'], '/data/' + BRIDGE_ERROR_LOG)  # the bridge's /data is <data>/<name>
            self.assertEqual((writer['format'], writer['max_size'], writer['max_backups']), ('json', 1, 1))

    def test_connected_bridge_with_a_refused_account_needs_reconnecting(self):
        inbox = ConnectorInbox(self.root, Mock(), sender=Mock())
        self.addCleanup(inbox.close)
        whoami = {'logins': [{'id': '1784', 'name': 'miguel', 'state': {'state_event': 'CONNECTED'}}], 'login_flows': [{'id': 'instagram'}]}
        inbox.connectors.reader = Mock(return_value=whoami)
        self.assertEqual(inbox.connectors.status('instagram')['state'], 'connected')
        log = self.root / 'instagram' / BRIDGE_ERROR_LOG
        log.parent.mkdir()
        import time
        now = time.time()
        log.write_text(''.join(frame_error(now - 300 + i * 20, str(1000 + i % 3)) + '\n' for i in range(10)))
        status = inbox.dispatch('GET', '/api/unified/connectors', {})['providers']
        ig = next(p for p in status if p['network'] == 'instagram')
        self.assertEqual(ig['state'], 'degraded')
        self.assertEqual(ig['message'], 'Instagram is refusing this account. Open Instagram to unlock it, then reconnect.')
        self.assertFalse(ig['capabilities']['account_connected'])
        self.assertEqual(ig['logins'][0]['state'], 'CONNECTED')
        # A message from Instagram after the refusals: it works again.
        ident = inbox.store.identity('instagram', '!ig', 'Ana')
        inbox.store.add_message('$new', ident, '@instagram_1:messenger.internal', False, 'hi', int((now + 1) * 1000))
        self.assertEqual(inbox.connectors.status('instagram')['state'], 'connected')

    def test_warning_lines_in_the_file_are_not_refusals(self):
        inbox = ConnectorInbox(self.root, Mock(), sender=Mock())
        self.addCleanup(inbox.close)
        inbox.connectors.reader = Mock(return_value={'logins': [{'id': '1', 'state': {'state_event': 'CONNECTED'}}], 'login_flows': []})
        log = self.root / 'instagram' / BRIDGE_ERROR_LOG
        log.parent.mkdir()
        import time
        now = time.time()
        lines = [frame_error(now - 300 + i * 20, str(1000 + i)).replace('"level": "error"', '"level": "warn"') for i in range(10)]
        self.assertTrue(all('"warn"' in l for l in lines))
        log.write_text('\n'.join(lines) + '\n')
        self.assertEqual(inbox.connectors.status('instagram')['state'], 'connected')

    def test_a_finished_sign_in_clears_it(self):
        inbox = ConnectorInbox(self.root, Mock(), sender=Mock())
        self.addCleanup(inbox.close)
        inbox.connectors.reader = Mock(return_value={'logins': [{'id': '1', 'state': {'state_event': 'CONNECTED'}}], 'login_flows': []})
        log = self.root / 'instagram' / BRIDGE_ERROR_LOG
        log.parent.mkdir()
        import time
        now = time.time() - 5
        log.write_text(''.join(frame_error(now - 300 + i * 20, str(i)) + '\n' for i in range(10)))
        self.assertEqual(inbox.connectors.status('instagram')['state'], 'degraded')
        inbox.connectors.remember('instagram', {'type': 'complete'})
        self.assertEqual(inbox.connectors.status('instagram')['state'], 'connected')


if __name__ == '__main__':
    unittest.main()
