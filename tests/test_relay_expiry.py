"""Issue 883: Wizard-to-Wizard messages expire from relays 30 days after they were sent (engine patch 0003), the box
notices a longer absence (one plain line, never a silent empty chat) and invitations older than 30 days show as
expired with a one-tap Invite again."""
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import relay_gap
from engine import EngineError, MarmotEngine
from relay_gap import GAP_LINE, RELAY_EXPIRY_SECONDS, RelayGap

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / 'engine' / 'patches' / '0003-relay-expiry.patch'
DAY = 24 * 60 * 60
ME = 'a' * 64
FRIEND = 'b' * 64


class Clock:
    def __init__(self, now=1_800_000_000):
        self.now = now

    def __call__(self):
        return self.now


class EnginePatch(unittest.TestCase):
    def test_patch_stamps_a_fixed_30_day_expiry_on_app_messages_and_welcomes_only(self):
        text = PATCH.read_text()
        self.assertEqual([line for line in text.splitlines() if line.startswith('diff --git ')],
                         ['diff --git a/crates/transport-nostr-peeler/src/peeler.rs b/crates/transport-nostr-peeler/src/peeler.rs'])
        self.assertIn('+pub const RELAY_EXPIRY_SECONDS: u64 = 30 * 24 * 60 * 60;', text)
        self.assertIn('+            .expiration(Duration::from_secs(RELAY_EXPIRY_SECONDS))', text)
        # Commits and proposals keep no expiry; the group's own retention (local pruning) is never switched on.
        self.assertIn('(GroupMessageMetadata::commit_or_proposal(), None)', text)
        self.assertNotIn('update_message_retention', text)
        self.assertEqual(RELAY_EXPIRY_SECONDS, 2592000)

    def test_provenance_dockerfile_and_label_record_the_patch(self):
        provenance = json.loads((ROOT / 'engine' / 'provenance.json').read_text())['relay_expiry_patch']
        self.assertEqual(provenance['patch'], 'engine/patches/0003-relay-expiry.patch')
        self.assertEqual(provenance['sha256'], hashlib.sha256(PATCH.read_bytes()).hexdigest())
        self.assertEqual(provenance['nip40_expiry_seconds'], RELAY_EXPIRY_SECONDS)
        dockerfile = (ROOT / 'Dockerfile').read_text()
        self.assertIn('engine/patches/0003-relay-expiry.patch ', dockerfile.split('/engine-patches/\n', 1)[0])  # in the COPY line
        self.assertIn('am /engine-patches/0003-relay-expiry.patch', dockerfile)
        self.assertIn('mdk-patches="rustls-0.23.46,relay-plane-drop,relay-expiry', dockerfile)
        self.assertLess(dockerfile.index('0002-relay-plane-drop.patch &&'), dockerfile.index('0003-relay-expiry.patch &&'))
        for name in ('Dockerfile', 'Dockerfile.overlay'):
            self.assertIn(' relay_gap.py ', (ROOT / name).read_text(), name)

    def test_chats_are_still_created_without_local_retention(self):
        self.assertIn("'retention':None", (ROOT / 'engine.py').read_text())


class Gap(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR'))
        self.clock = Clock()
        self.path = Path(self.dir.name) / 'relay-expiry.json'

    def tearDown(self):
        self.dir.cleanup()

    def test_an_absence_longer_than_30_days_is_one_gap_and_survives_a_restart(self):
        gap = RelayGap(self.path, self.clock)
        self.assertFalse(gap.alive())
        self.clock.now += RELAY_EXPIRY_SECONDS  # exactly 30 days: the relays still hold the newest messages
        self.assertFalse(gap.alive())
        self.clock.now += RELAY_EXPIRY_SECONDS + 1
        self.assertTrue(gap.alive())
        again = RelayGap(self.path, self.clock)
        self.assertEqual(again.gaps(), [{'from': 1_800_000_000 + RELAY_EXPIRY_SECONDS, 'to': self.clock.now}])
        self.assertFalse(again.alive())

    def test_a_running_box_never_records_a_gap(self):
        gap = RelayGap(self.path, self.clock)
        for _ in range(40):
            self.clock.now += DAY
            gap.alive()
        self.assertEqual(gap.gaps(), [])

    def test_gap_line_shows_only_in_chats_that_had_messages_before_it(self):
        gap = RelayGap(self.path, self.clock)
        gap.alive()
        self.clock.now += 40 * DAY
        gap.alive()
        before = {'created_at': 1_800_000_000 - 60}
        after = {'created_at': (self.clock.now + 60) * 1000}
        # Lost: what was sent from going away until 30 days before coming back; the line sits where history resumes.
        resumes = self.clock.now - RELAY_EXPIRY_SECONDS
        self.assertEqual(gap.notices([before, after]),
                         [{'id': 'relay-gap:%d' % self.clock.now, 'kind': 'relay_gap', 'text': GAP_LINE, 'created_at': resumes}])
        self.assertEqual(gap.notices([after]), [])
        self.assertEqual(gap.notices([{'created_at': resumes + 1}]), [], 'a chat that began after the lost stretch')
        self.assertEqual(gap.notices([]), [])

    def test_a_corrupt_file_starts_fresh(self):
        self.path.write_text('{not json')
        gap = RelayGap(self.path, self.clock)
        self.assertEqual(gap.gaps(), [])
        self.assertFalse(gap.alive())

    def test_stamps_in_any_timeline_format(self):
        self.assertEqual(relay_gap.seconds(1_800_000_000), 1_800_000_000)
        self.assertEqual(relay_gap.seconds(1_800_000_000_000), 1_800_000_000)
        self.assertEqual(relay_gap.seconds('1970-01-02T00:00:00Z'), DAY)
        self.assertEqual(relay_gap.seconds(None), 0)


class FakeWnd(MarmotEngine):
    """The real engine with the daemon replaced (like test_engine_read_cache): one DM, one invitation."""

    def __init__(self, directory, clock):
        with patch.dict(os.environ, {'XDG_RUNTIME_DIR': directory + '/runtime', 'MESSENGER_WND_GUARD': '0'}):
            super().__init__(directory + '/data', ['wss://relay.invalid'])
        self.relay_gap.clock = clock
        self.groups = {'1' * 32: {}}
        self.invited = {'2' * 32}
        self.timeline = []
        self.created = []


    def status(self):
        return {'state': 'ready'}

    def _execute(self, command, **kwargs):
        name = next(iter(command)) if isinstance(command, dict) else command
        if name == 'Whoami':
            return {'accounts': [{'account_id': ME, 'npub': 'npub1' + 'q' * 58}]}
        if name == 'Messages':
            return {'account_id': ME, 'messages': self.timeline}
        if name == 'Media':  # issue 886: a new chat names the media server (SetEndpoints)
            return {}
        sub = command['Groups']['command']
        sub_name = sub if isinstance(sub, str) else next(iter(sub))
        if sub_name == 'List':
            return {'groups': [{'group_id': g, 'name': 'Friend', **flags} for g, flags in self.groups.items()]}
        if sub_name == 'Invites':
            return {'invites': [{'group_id': g, 'name': 'Friend', 'pending_confirmation': True} for g in self.invited]}
        if sub_name == 'Members':
            return {'members': [{'account_id': ME, 'member_id': ME, 'display_name': 'Me'},
                                {'account_id': FRIEND, 'member_id': FRIEND, 'display_name': 'Ana'}]}
        if sub_name == 'Create':
            group = '%032x' % (len(self.groups) + 10)
            self.groups[group] = {}
            self.created.append(sub['Create'])
            return {'group_id': group, 'name': sub['Create']['name']}
        if sub_name in ('Accept', 'Decline'):
            self.invited.discard(sub[sub_name]['group_id'])
            return {}
        raise AssertionError('unexpected daemon call %r' % (command,))


class EngineFlow(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR'))
        self.clock = Clock()
        self.engine = FakeWnd(self.dir.name, self.clock)
        self.group = '1' * 32

    def tearDown(self):
        self.dir.cleanup()

    def message(self, at, direction='received'):
        return {'message_id': '%064x' % at, 'group_id': self.group, 'kind': 9, 'plaintext': 'hi', 'timeline_at': at,
                'from': FRIEND if direction == 'received' else ME, 'direction': direction}

    def test_after_a_long_absence_the_chat_shows_one_line_and_new_messages_still_arrive(self):
        self.engine.dms()
        start = self.clock.now
        self.clock.now += 45 * DAY
        self.engine.timeline = [self.message(start - 10), self.message(self.clock.now + 5)]
        page = self.engine.messages(self.group)
        self.assertEqual([m['text'] for m in page['messages']], ['hi', 'hi'])
        self.assertEqual([n['text'] for n in page['notices']], [GAP_LINE])
        self.assertEqual(page['notices'][0]['created_at'], self.clock.now - RELAY_EXPIRY_SECONDS)

    def test_without_a_gap_an_unreadable_chat_stays_hidden_as_before(self):
        self.engine.groups[self.group] = {'unrecoverable': True}
        self.assertEqual(self.engine.dms()['dms'], [])

    def test_away_too_long_and_unreadable_lists_the_chat_with_ask(self):
        self.engine.dms()
        self.clock.now += 31 * DAY
        self.engine.groups[self.group] = {'unrecoverable': True}
        [dm] = self.engine.dms()['dms']
        self.assertTrue(dm['unrecoverable'])
        self.assertEqual(dm['notice'], 'You were away too long. Ask Ana to add you again')
        result = self.engine.invite_again(self.group)
        self.assertTrue(result['invite_sent'])
        self.assertEqual(result['replaces'], self.group)
        self.assertEqual(self.engine.created[-1]['members'], [FRIEND])
        self.assertIsNone(self.engine.created[-1]['retention'])
        self.assertEqual([d['group_id'] for d in self.engine.dms()['dms']], [result['dm']['group_id']])

    def test_an_invitation_older_than_30_days_is_expired_on_both_sides(self):
        self.engine.groups = {}
        sent = self.engine.create_dm({'pubkey': FRIEND, 'name': 'Ana'})['dm']['group_id']
        [incoming] = self.engine.invites()['invites']
        self.assertNotIn('expired', incoming)
        self.clock.now += 31 * DAY
        [incoming] = self.engine.invites()['invites']
        self.assertTrue(incoming['expired'])
        with self.assertRaises(EngineError) as accept:
            self.engine.invite_action('2' * 32, 'accept')
        self.assertEqual(accept.exception.code, 'invite_expired')
        self.assertEqual(self.engine.invite_action('2' * 32, 'decline')['completed'], True)
        flags = {d['group_id']: d.get('invite_expired', False) for d in self.engine.dms()['dms']}
        self.assertEqual(flags, {sent: True})
        # Starting a chat with the same person again replaces the expired one instead of reusing it.
        again = self.engine.invite_again(sent)
        # Joining sends nothing, so Ana may be in the old chat already: it stays listed (never hidden), it just
        # stops asking to be sent again; the fresh invitation is a chat of its own.
        flags = {d['group_id']: d.get('invite_expired', False) for d in self.engine.dms()['dms']}
        self.assertEqual(flags, {sent: False, again['dm']['group_id']: False})

    def test_an_unreadable_chat_long_after_the_absence_stays_hidden(self):
        self.engine.dms()
        self.clock.now += 31 * DAY
        self.engine.dms()  # the gap
        for _ in range(31):  # back and running for more than 30 days; then something else broke the chat
            self.clock.now += DAY
            self.engine.relay_gap.alive()
        self.engine.groups[self.group] = {'unrecoverable': True}
        self.assertEqual(self.engine.dms()['dms'], [])

    def test_an_answered_invitation_never_expires(self):
        self.engine.groups = {}
        sent = self.engine.create_dm({'pubkey': FRIEND, 'name': 'Ana'})['dm']['group_id']
        self.group = sent
        self.engine.timeline = [self.message(self.clock.now + 1)]
        self.engine.messages(sent)
        self.clock.now += 60 * DAY
        self.assertFalse(any(d.get('invite_expired') for d in self.engine.dms()['dms']))
        with self.assertRaises(EngineError) as refused:
            self.engine.invite_again(sent)
        self.assertEqual(refused.exception.code, 'not_expired')


if __name__ == '__main__':
    unittest.main()
