"""Faster updates (issue 563, switch lean-backups): the rebuildable caches carry the App Manager's no-backup marker."""
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import lean_backups
from switches import SwitchStore
from unified import UnifiedInbox

CACHES = [Path('unified/media-cache'), Path('matrix/media/local_thumbnails')]


class LeanBackupsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name) / 'data'
        self.data.mkdir()

    def markers(self):
        return [f for f in CACHES if (self.data / f / lean_backups.MARKER).is_file()]

    def test_off_by_default_changes_nothing(self):
        self.assertEqual(lean_backups.sync(self.data), [])
        self.assertEqual(self.markers(), [])
        # no folder is made either: the data looks exactly as before
        self.assertEqual(list(self.data.iterdir()), [])

    def test_on_marks_both_caches_and_off_takes_the_marks_away(self):
        (self.data / 'unified' / 'media-cache').mkdir(parents=True)
        (self.data / 'unified' / 'media-cache' / 'abc').write_bytes(b'photo')
        self.assertEqual(lean_backups.apply(self.data, True), [str(f) for f in CACHES])
        self.assertEqual(self.markers(), CACHES)
        self.assertIn('Faster updates', (self.data / CACHES[0] / lean_backups.MARKER).read_text())
        self.assertEqual((self.data / CACHES[1]).stat().st_mode & 0o777, 0o700)
        lean_backups.apply(self.data, True)  # again: still one marker each, nothing else touched
        self.assertEqual(sorted(p.name for p in (self.data / CACHES[0]).iterdir()), [lean_backups.MARKER, 'abc'])
        self.assertEqual(lean_backups.apply(self.data, False), [])
        self.assertEqual(self.markers(), [])
        self.assertEqual((self.data / CACHES[0] / 'abc').read_bytes(), b'photo')

    def test_sync_follows_the_stored_switch(self):
        store = SwitchStore(self.data / 'switches.json')
        store.set('lean-backups', True)
        self.assertEqual(lean_backups.sync(self.data), [str(f) for f in CACHES])
        store.set('lean-backups', False)
        self.assertEqual(lean_backups.sync(self.data), [])
        (self.data / 'switches.json').write_text('{')
        self.assertFalse(lean_backups.switch_on(self.data))

    def test_a_symlinked_marker_or_folder_is_never_written_through(self):
        outside = self.data.parent / 'outside'
        outside.mkdir()
        (self.data / 'unified').mkdir()
        (self.data / 'unified' / 'media-cache').symlink_to(outside)
        (self.data / 'matrix' / 'media' / 'local_thumbnails').mkdir(parents=True)
        (self.data / CACHES[1] / lean_backups.MARKER).symlink_to(outside / 'target')
        self.assertEqual(lean_backups.apply(self.data, True), [])
        self.assertEqual(list(outside.iterdir()), [])
        lean_backups.apply(self.data, False)
        self.assertFalse(os.path.lexists(self.data / CACHES[1] / lean_backups.MARKER))

    def test_cache_eviction_never_deletes_the_marker(self):
        cache = self.data / 'unified' / 'media-cache'
        lean_backups.apply(self.data, True)
        for name in ('old', 'new'):
            with open(cache / name, 'wb') as f:
                f.truncate(200 * 1024 * 1024)  # sparse: counts its size, takes no disk
        with patch.dict(os.environ, {'MESSENGER_MEDIA_CACHE_MB': '300'}):
            UnifiedInbox.__new__(UnifiedInbox).evict(cache)
        names = sorted(p.name for p in cache.iterdir())
        self.assertIn(lean_backups.MARKER, names)
        self.assertEqual(len(names), 2)  # one 200 MB file had to go, the marker stayed

    def test_the_switch_on_the_box_marks_and_unmarks_at_once(self):
        # The real ViewServer: flipping the switch (Tracker, Try new features) puts or takes the marker right away,
        # and a restart with the switch on puts it back (a restore brings the folders back without it).
        import test_trusted_owner  # noqa: F401  (sets up the import path the fixtures use)
        from trusted_owner_browser_fixture import BrowserEngine
        from web import ViewServer
        env = {'MESSENGER_PUBLIC_PATH': '/messenger/', 'CONNECTORS_ENABLED': '0', 'UNIFIED_ENABLED': '0',
               'MESSENGER_REMOTE_REQUIRED': '0', 'MESSENGER_COOKIE_SECURE': '0'}

        def serve():
            with patch.dict(os.environ, env):
                server = ViewServer(('127.0.0.1', 0), BrowserEngine(self.data), 'x' * 40, ['https://box.ts.net'])
            threading.Thread(target=server.serve_forever, daemon=True).start()
            return server

        server = serve()
        try:
            self.assertEqual(self.markers(), [])
            server.switches.set('lean-backups', True)
            self.assertEqual(self.markers(), CACHES)
            server.switches.set('lean-backups', False)
            self.assertEqual(self.markers(), [])
            server.switches.set('lean-backups', True)
        finally:
            server.shutdown(); server.server_close()
        for f in CACHES:
            (self.data / f / lean_backups.MARKER).unlink()
        server = serve()
        try:
            self.assertEqual(self.markers(), CACHES)
        finally:
            server.shutdown(); server.server_close()

    def test_the_image_carries_the_module(self):
        root = Path(__file__).resolve().parents[1]
        for name in ('Dockerfile', 'Dockerfile.overlay'):
            self.assertIn(' lean_backups.py ', (root / name).read_text(), name)


if __name__ == '__main__':
    unittest.main()
