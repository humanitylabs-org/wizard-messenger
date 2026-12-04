"""wizard-app-manager issue 1215: an app update keeps Messenger down for seconds, so its restart must be quick."""
from pathlib import Path
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[1]
# Long-running services whose first process would not handle the stop signal itself: Messenger (dbus-run-session),
# the translation worker (python3) and the bridges (a shell loop waiting for `configured`, then exec).
NEEDS_INIT = {'messenger', 'translation', 'telegram', 'whatsapp', 'signal', 'slack', 'line', 'instagram', 'facebook',
              'twitter', 'linkedin', 'gmessages', 'dots'}


class RestartRecipeTests(unittest.TestCase):
    def setUp(self):
        self.services = yaml.safe_load((ROOT / 'runtipi/docker-compose.yml').read_text())['services']

    def test_services_that_ignore_the_stop_signal_run_under_dockers_init(self):
        self.assertEqual({n for n, s in self.services.items() if s.get('init') is True}, NEEDS_INIT)

    def test_a_shell_loop_with_no_trap_runs_under_init(self):
        for name, service in self.services.items():
            text = ' '.join(map(str, service.get('command') or []))
            if 'sleep' in text and 'trap' not in text:
                self.assertIs(service.get('init'), True, name)

    def test_messenger_opens_without_waiting_for_synapse(self):
        needs = self.services['messenger']['depends_on']
        self.assertEqual(needs['matrix'], {'condition': 'service_started'})
        self.assertEqual(needs['unified-init'], {'condition': 'service_completed_successfully'})
        self.assertEqual(needs['connector-init'], {'condition': 'service_completed_successfully'})
        # The bridges still need a running homeserver before they register.
        self.assertEqual(self.services['whatsapp']['depends_on']['matrix'], {'condition': 'service_healthy'})


if __name__ == '__main__':
    unittest.main()
