"""Issue 584: the Store recipe pulls only from GHCR and Docker Hub.

dock.mau.dev was unreachable from an owner's network, and the 8 mautrix bridge images pinned there failed the
whole install after 15 s. Those images are now byte-identical GHCR copies (same manifest digest) made by the
mirror job in .github/workflows/bridges.yml from plumbing/mirrored-images.json.
"""
import json
from pathlib import Path
import re
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
OWN = 'ghcr.io/humanitylabs-org/'
DIGEST = re.compile(r'@(sha256:[0-9a-f]{64})$')


def default_image(ref):
    """`${VAR:-default}` -> default (boxes run the default)."""
    m = re.fullmatch(r'\$\{[A-Z_]+:-(.+)\}', ref)
    return m.group(1) if m else ref


def registry(ref):
    first = ref.split('/', 1)[0]
    if '/' not in ref or not ('.' in first or ':' in first or first == 'localhost'):
        return 'docker.io'
    return first


class RecipeRegistryTests(unittest.TestCase):
    def setUp(self):
        self.compose = yaml.safe_load((ROOT / 'runtipi/docker-compose.yml').read_text())
        self.mirrors = json.loads((ROOT / 'plumbing/mirrored-images.json').read_text())
        self.images = {name: default_image(svc['image']) for name, svc in self.compose['services'].items()}

    def test_every_image_is_own_or_on_an_allowed_registry(self):
        allowed = set(self.mirrors['allowed_upstream_registries'])
        self.assertEqual(allowed, {'ghcr.io', 'docker.io'})
        for service, ref in self.images.items():
            with self.subTest(service=service, image=ref):
                self.assertRegex(ref, DIGEST)
                if not ref.startswith(OWN):
                    self.assertIn(registry(ref), allowed)
        self.assertNotIn('dock.mau.dev', (ROOT / 'runtipi/docker-compose.yml').read_text())

    def test_registry_helper(self):
        self.assertEqual(registry('postgres:17-alpine@sha256:' + 'a' * 64), 'docker.io')
        self.assertEqual(registry('livekit/livekit-server:v1@sha256:' + 'a' * 64), 'docker.io')
        self.assertEqual(registry('dock.mau.dev/mautrix/meta@sha256:' + 'a' * 64), 'dock.mau.dev')
        self.assertEqual(registry('ghcr.io/x/y@sha256:' + 'a' * 64), 'ghcr.io')

    def test_mirrors_keep_the_upstream_digest(self):
        entries = self.mirrors['images']
        self.assertEqual(len(entries), 8)
        for m in entries:
            with self.subTest(service=m['service']):
                up, mine = DIGEST.search(m['upstream_image']), DIGEST.search(m['image'])
                self.assertTrue(up and mine)
                self.assertEqual(mine.group(1), up.group(1))
                self.assertTrue(m['image'].startswith(OWN + 'mautrix-'))
                self.assertTrue(m['upstream_image'].startswith('dock.mau.dev/mautrix/'))
                self.assertEqual(m['image'].split('@')[0].rsplit('mautrix-', 1)[1],
                                 m['upstream_image'].split('@')[0].rsplit('/', 1)[1])
                self.assertEqual(self.images[m['service']], m['image'])

    def test_every_third_party_registry_image_has_a_mirror(self):
        mirrored = {m['image'] for m in self.mirrors['images']}
        for service, ref in self.images.items():
            if ref.startswith(OWN + 'mautrix-'):
                self.assertIn(ref, mirrored, service)

    def test_provenance_keeps_the_upstream_reference(self):
        prov = json.loads((ROOT / 'plumbing/connectors-provenance.json').read_text())
        by_upstream = {m['upstream_image']: m['image'] for m in self.mirrors['images']}
        for name in ('whatsapp', 'slack', 'instagram'):
            self.assertEqual(by_upstream[prov[name]['upstream_image']], prov[name]['image'])
        self.assertEqual(by_upstream[prov['signal']['upstream_image']], prov['signal']['mirror_image'])

    def test_bridges_workflow_mirrors_by_digest(self):
        wf = yaml.safe_load((ROOT / '.github/workflows/bridges.yml').read_text())
        on = wf[True] if True in wf else wf['on']
        for event in ('push', 'pull_request'):
            self.assertIn('plumbing/mirrored-images.json', on[event]['paths'])
        run = '\n'.join(s.get('run', '') for s in wf['jobs']['mirror']['steps'])
        self.assertIn('plumbing/mirrored-images.json', run)
        self.assertIn('--preserve-digests', run)
        self.assertIn('--all', run)
        self.assertIn('--no-creds', run)  # boxes pull anonymously: a private copy fails the job


if __name__ == '__main__':
    unittest.main()
