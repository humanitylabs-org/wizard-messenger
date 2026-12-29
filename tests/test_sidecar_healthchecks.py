"""Issue 583: services that reuse Messenger's image with their own command carry their own health check.

The image's HEALTHCHECK probes Messenger's own port 8765, which only the `messenger` service listens on. A sidecar
that inherits it shows `unhealthy` forever (call-auth and call-tunnel did, on every box with calls off).
"""
from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
RECIPE = yaml.safe_load((ROOT / 'runtipi/docker-compose.yml').read_text())


def reusers():
    for name, service in RECIPE['services'].items():
        if 'MESSENGER_IMAGE' in str(service.get('image', '')) and ('command' in service or 'entrypoint' in service):
            yield name, service


class SidecarHealthcheckTests(unittest.TestCase):
    def test_every_reuse_of_the_messenger_image_sets_its_own_healthcheck(self):
        names = [name for name, _ in reusers()]
        for expected in ('call-auth', 'call-tunnel', 'unified-init', 'connector-init', 'translation'):
            self.assertIn(expected, names)
        for name, service in reusers():
            with self.subTest(service=name):
                check = service.get('healthcheck')
                self.assertIsInstance(check, dict, '%s inherits the image check on :8765' % name)
                self.assertNotIn(':8765', ' '.join(map(str, check.get('test', []))))
                self.assertTrue(check.get('disable') is True or check.get('test'))

    def test_call_sidecars_are_healthy_while_idle_and_probe_their_own_service_when_on(self):
        auth = RECIPE['services']['call-auth']['healthcheck']['test']
        self.assertEqual(auth[0], 'CMD-SHELL')
        self.assertTrue(auth[1].startswith('test ! -f /calls/enabled || '))
        self.assertIn('http://127.0.0.1:8080/healthz', auth[1])  # lk-jwt-service, LIVEKIT_JWT_BIND :8080

        tunnel = RECIPE['services']['call-tunnel']
        test = tunnel['healthcheck']['test']
        self.assertEqual(test[0], 'CMD-SHELL')
        self.assertTrue(test[1].startswith('test ! -f /calls/enabled || test ! -s /calls/tunnel-token || '))
        self.assertIn('http://127.0.0.1:20241/ready', test[1])
        self.assertIn('--metrics 127.0.0.1:20241 run', tunnel['command'][0])

    def test_one_shot_jobs_report_no_health(self):
        for name in ('unified-init', 'connector-init'):
            self.assertEqual(RECIPE['services'][name]['healthcheck'], {'disable': True})

    def test_dots_probes_its_bridge_with_a_tool_its_image_has(self):
        # Issue 971: the only bridge image without curl; a curl probe there is `unhealthy` forever.
        test = RECIPE['services']['dots']['healthcheck']['test']
        self.assertEqual(test, ['CMD-SHELL', 'test ! -f /data/configured || '
                                'wget -q -O /dev/null http://127.0.0.1:29349/_matrix/mau/live'])


if __name__ == '__main__':
    unittest.main()
