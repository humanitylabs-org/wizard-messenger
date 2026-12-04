"""wizard-app-manager issue 1215: the setup jobs hand data to uid 1000 without a chown per file on every start."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import unified_setup


class OwnTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.top = Path(self.tmp.name) / 'data'
        (self.top / 'matrix' / 'media' / 'ab').mkdir(parents=True)
        for n in range(50):
            (self.top / 'matrix' / 'media' / 'ab' / ('f%d' % n)).write_bytes(b'x')
        (self.top / 'unified').mkdir()
        (self.top / 'unified' / 'people.sqlite3').write_bytes(b'db')
        self.outside = Path(self.tmp.name) / 'outside'
        self.outside.mkdir()
        (self.outside / 'secret').write_bytes(b's')
        (self.top / 'unified' / 'link-out').symlink_to(self.outside)
        (self.top / 'unified' / 'dangling').symlink_to(Path(self.tmp.name) / 'gone')
        self.me = (os.getuid(), os.getgid())

    def calls(self, uid, gid):
        with mock.patch.object(unified_setup.os, 'chown') as chown:
            unified_setup.own(self.top, uid, gid)
        return chown.call_args_list

    def test_nothing_changes_when_everything_is_already_owned(self):
        self.assertEqual(self.calls(*self.me), [])

    def test_every_entry_changes_for_a_new_owner_and_links_are_not_followed(self):
        paths = [c.args[0] for c in self.calls(4242, 4242)]
        self.assertEqual(len(paths), len(set(paths)))
        self.assertIn(os.fspath(self.top), paths)
        self.assertIn(str(self.top / 'unified' / 'link-out'), paths)
        self.assertIn(str(self.top / 'unified' / 'dangling'), paths)
        self.assertFalse([p for p in paths if p.startswith(str(self.outside))])
        # data + matrix, media, ab + 50 files + unified + db + 2 links
        self.assertEqual(len(paths), 1 + 3 + 50 + 1 + 1 + 2)

    def test_a_missing_folder_is_fine(self):
        unified_setup.own(Path(self.tmp.name) / 'nope', *self.me)

    def test_setup_as_root_changes_nothing_on_a_second_start(self):
        uid, gid = self.me
        with mock.patch.object(unified_setup.os, 'getuid', return_value=0), \
                mock.patch.object(unified_setup, 'own', wraps=lambda root: None) as own:
            unified_setup.setup(self.top)
        own.assert_called_once_with(self.top)
        # The real walk, with this user standing in for 1000: a started box has nothing left to change.
        with mock.patch.object(unified_setup.os, 'chown') as chown:
            unified_setup.own(self.top, uid, gid)
        self.assertEqual(chown.call_args_list, [])


    def test_walk_false_changes_only_the_path_itself(self):
        with mock.patch.object(unified_setup.os, 'chown') as chown:
            unified_setup.own(self.top / 'matrix', 4242, 4242, walk=False)
        self.assertEqual([c.args[0] for c in chown.call_args_list], [str(self.top / 'matrix')])


class ConnectorSetupOwnerTest(unittest.TestCase):
    def test_connector_init_hands_over_only_what_it_wrote(self):
        import connector_setup
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            unified_setup.setup(root)
            for n in range(30):
                (root / 'matrix' / ('media-%d' % n)).write_bytes(b'x')
            with mock.patch.object(connector_setup.os, 'getuid', return_value=0), \
                    mock.patch.object(connector_setup, 'own') as own:
                connector_setup.setup_connectors(root, ['whatsapp'])
            paths = {c.args[0] for c in own.call_args_list}
            self.assertTrue(all(c.kwargs == {'walk': False} for c in own.call_args_list))
            self.assertIn(root / 'matrix' / 'homeserver.yaml', paths)
            self.assertIn(root / 'unified' / 'connector-secrets.json', paths)
            self.assertIn(root / 'whatsapp' / 'config.yaml', paths)
            self.assertIn(root / 'whatsapp' / 'configured', paths)
            self.assertIn(root / 'matrix' / 'whatsapp-registration.yaml', paths)
            self.assertFalse([p for p in paths if p.name.startswith('media-')])
            # Every file and folder it made is in the list.
            made = {p for p in root.rglob('*') if (
                p.name in ('config.yaml', 'configured', 'connectors.json', 'connector-secrets.json')
                or p.name.endswith('-registration.yaml') and p.name.split('-')[0] in connector_setup.EXTRA_NETWORKS
                or p.parent == root and p.name in connector_setup.EXTRA_NETWORKS)}
            made = {p for p in made if p.parent.name != 'telegram' and p.name != 'configuration.json'}
            self.assertEqual(made - paths, set())

if __name__ == '__main__':
    unittest.main()
