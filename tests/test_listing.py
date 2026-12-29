"""Issue 966: listing/listing.json is the one place for what Messages says about itself (first-open screen, Settings >
About Messages, and the App Store page later), and the installed app can serve it and say who made it."""
import json
import os
import re
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

import server
from connectors import PROVIDERS

ROOT = Path(__file__).resolve().parents[1]
LISTING = json.loads((ROOT / 'listing/listing.json').read_text())
CARD = yaml.safe_load((ROOT / 'wizard.md').read_text().split('---')[1])


class ListingTests(unittest.TestCase):
    def one_line(self, text, limit):
        self.assertTrue(isinstance(text, str) and 0 < len(text) <= limit and '\n' not in text, text)

    def test_shape(self):
        """The limits of wizard-os 1928, so the file fits the Store's contract as it stands."""
        self.assertEqual(LISTING['listing'], 1)
        self.one_line(LISTING['headline'], 80)
        self.assertTrue(1 <= len(LISTING['about']) <= 3)
        for text in LISTING['about']: self.one_line(text, 400)
        self.assertTrue(2 <= len(LISTING['screenshots']) <= 6)
        for shot in LISTING['screenshots']:
            self.one_line(shot['caption'], 80)
            data = (ROOT / 'listing' / shot['file']).read_bytes()
            self.assertTrue(data.startswith(b'\x89PNG\r\n\x1a\n') and len(data) <= 400_000, shot['file'])
        self.assertTrue(len(LISTING['connect']) <= 16 and 2 <= len(LISTING['facts']) <= 6)
        for row in LISTING['connect']: self.one_line(row['name'], 40); self.one_line(row['how'], 80)
        for row in LISTING['facts']: self.one_line(row['q'], 60); self.one_line(row['a'], 320)

    def test_every_network_says_how_it_connects(self):
        """A new or renamed network needs its line in listing.json `connect`, in the Accounts sheet's order."""
        self.assertEqual([row['name'] for row in LISTING['connect']], [p.label for p in PROVIDERS.values()])

    def test_the_words_are_in_no_second_place(self):
        code = ''.join((ROOT / 'static' / name).read_text() for name in ('unified.js', 'connectors.js', 'app.js', 'index.html'))
        for text in [LISTING['headline'], *LISTING['about'], *(f['a'] for f in LISTING['facts']), *(s['caption'] for s in LISTING['screenshots'])]:
            self.assertNotIn(text, code)

    def test_the_release_carries_whats_new(self):
        env = yaml.safe_load((ROOT / 'runtipi/docker-compose.yml').read_text())['services']['messenger']['environment']
        self.one_line(CARD['whats_new'], 140)
        self.assertEqual(env['MESSENGER_WHATS_NEW'], CARD['whats_new'], 'set both to one line about the release')

    def test_images_carry_the_listing(self):
        for name in ('Dockerfile', 'Dockerfile.overlay'):
            text = (ROOT / name).read_text()
            for target in ('/app/listing', '/app/wizard.md', '/app/runtipi/config.json'):
                self.assertRegex(text, r'(?m)^COPY .*' + re.escape(target), name)
        overlay = (ROOT / 'Dockerfile.overlay').read_text()
        for file in (ROOT / 'listing').iterdir(): self.assertIn('listing/' + file.name, overlay)

    def test_about_reads_the_card_and_the_release(self):
        with patch.dict(os.environ, {'MESSENGER_VERSION': '1.2.3-x.4', 'MESSENGER_WHATS_NEW': 'From the release.'}):
            self.assertEqual(server.app_about(), {'listing': LISTING, 'version': '1.2.3-x.4', 'maker': 'Humanity Labs', 'license': 'MIT',
                                                  'source': CARD['source'], 'whats_new': 'From the release.'})
        with patch.dict(os.environ, {'MESSENGER_WHATS_NEW': ''}):
            self.assertEqual(server.app_about()['whats_new'], CARD['whats_new'])
