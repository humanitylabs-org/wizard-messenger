"""Issue 544 (switch network-warnings): one Notifications alert when a network starts refusing the owner's account,
one when it works again, never a repeat (also not after a restart), and nothing at all with the switch off."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import account_alerts
import phone_notify
from bridge_health import BRIDGE_ERROR_LOG
from connector_inbox import ConnectorInbox
from connector_setup import setup_connectors
from unified_setup import setup
from test_bridge_health import frame_error


class AccountAlerts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR'))
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        with patch.dict(os.environ, {'TELEGRAM_API_ID': '', 'TELEGRAM_API_HASH': ''}):
            setup(self.root)
        setup_connectors(self.root, ('instagram',))
        self.inbox = self.open()
        self.posted = []

    def open(self):
        inbox = ConnectorInbox(self.root, Mock(), sender=Mock())
        self.addCleanup(inbox.close)
        return inbox

    def refuse(self):
        log = self.root / 'instagram' / BRIDGE_ERROR_LOG
        log.parent.mkdir(exist_ok=True)
        now = time.time()
        with open(log, 'a') as f:
            f.write(''.join(frame_error(now - 300 + i * 20, str(1000 + i % 3)) + '\n' for i in range(10)))
        return now

    def check(self, inbox=None):
        return account_alerts.check(inbox or self.inbox, post=self.posted.append)

    def test_switch_off_posts_nothing(self):
        self.refuse()
        self.assertEqual(self.check(), [])
        self.assertEqual(self.posted, [])
        self.assertEqual(self.inbox.store.get(account_alerts.KV), '')

    def test_one_alert_when_it_starts_and_one_when_it_works_again(self):
        self.inbox.switches.set(account_alerts.SWITCH, True)
        self.assertEqual(self.check(), [])  # works: nothing to say
        now = self.refuse()
        self.check()
        self.assertEqual([(n['title'], n['message'], n['priority']) for n in self.posted], [(
            "Instagram isn't working",
            'Instagram is refusing your account. Open Instagram to unlock it, then reconnect in Messenger.', 'high')])
        self.check(); self.check()
        self.assertEqual(len(self.posted), 1)  # still refused: no repeat
        # A restart (a new inbox on the same data) remembers it was told.
        self.assertEqual(self.check(self.open()), [])
        self.assertEqual(len(self.posted), 1)
        # A message from Instagram after the refusals: it works again, once.
        ident = self.inbox.store.identity('instagram', '!ig', 'Ana')
        self.inbox.store.add_message('$new', ident, '@instagram_1:messenger.internal', False, 'hi', int((now + 1) * 1000))
        self.check(); self.check()
        self.assertEqual([n['title'] for n in self.posted], ["Instagram isn't working", 'Instagram works again'])
        self.assertEqual(self.inbox.store.get(account_alerts.KV), '')

    def test_turning_it_on_during_an_outage_tells_at_once(self):
        self.refuse()
        self.check()
        self.inbox.switches.set(account_alerts.SWITCH, True)
        self.check()
        self.assertEqual(len(self.posted), 1)
        # Off clears what was told, so on again tells the current problem once more.
        self.inbox.switches.set(account_alerts.SWITCH, False)
        self.check()
        self.inbox.switches.set(account_alerts.SWITCH, True)
        self.check()
        self.assertEqual(len(self.posted), 2)

    def test_alert_goes_through_notifications_and_opens_messenger(self):
        sent = []
        notifier = phone_notify.Notifier(self.inbox, send=lambda args: sent.append(args) or True)
        self.inbox.__dict__['phone_notifier'] = notifier
        self.inbox.store.put(phone_notify.KV_BASE, 'https://box.example.ts.net/messenger/')
        self.inbox.switches.set(account_alerts.SWITCH, True)
        self.refuse()
        account_alerts.check(self.inbox)
        notifier.close()
        self.assertEqual(sent, [{'title': "Instagram isn't working", 'priority': 'high', 'app': 'messenger',
                                 'message': 'Instagram is refusing your account. Open Instagram to unlock it, then '
                                            'reconnect in Messenger.',
                                 'link': 'https://box.example.ts.net/messenger/'}])

    def test_the_background_loop_runs_it(self):
        self.inbox.switches.set(account_alerts.SWITCH, True)
        self.refuse()
        with patch.object(account_alerts, 'check', side_effect=lambda u: self.posted.append(u)):
            thread = account_alerts.watch(self.inbox, every=0.05)
            for _ in range(100):
                if self.posted:
                    break
                time.sleep(0.02)
            self.inbox.stop.set()
            thread.join(1)
        self.assertIs(self.posted[0], self.inbox)
        self.assertFalse(thread.is_alive())


if __name__ == '__main__':
    unittest.main()
