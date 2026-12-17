"""Issue 887: safety numbers for Wizard-to-Wizard chats (docs/safety-numbers.md)."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import safety_numbers as sn
from safety_numbers import SafetyError, SafetyNumbers

ROOT = Path(__file__).resolve().parents[1]
A, B, C = 'aa' * 32, 'bb' * 32, 'cc' * 32
KA, KB, KB2, KC = '11' * 32, '22' * 32, '33' * 32, '44' * 32


def roster(*pairs):
    return [{'member_id': pk, 'npub': 'npub-' + pk[:4], 'signature_key': key} for pk, key in pairs]


class Derivation(unittest.TestCase):
    def test_same_number_on_both_sides(self):
        one = sn.number(sn.digest((A, KA), (B, KB)))
        other = sn.number(sn.digest((B, KB), (A, KA)))
        self.assertEqual(one, other)
        groups = one.split(' ')
        self.assertEqual(len(groups), 12)
        self.assertTrue(all(len(g) == 5 and g.isdigit() for g in groups))

    def test_number_changes_with_any_key(self):
        base = sn.number(sn.digest((A, KA), (B, KB)))
        self.assertNotEqual(base, sn.number(sn.digest((A, KA), (B, KB2))))  # new leaf key
        self.assertNotEqual(base, sn.number(sn.digest((A, KA), (C, KB))))  # another Nostr key
        self.assertNotEqual(base, sn.number(sn.digest((A, KC), (B, KB))))  # my own leaf key

    def test_documented_derivation(self):
        sides = sorted([(bytes.fromhex(A), bytes.fromhex(KA)), (bytes.fromhex(B), bytes.fromhex(KB))])
        data = b'wizard-messenger.safety-number.v1' + b'\x01' + b''.join(p + len(k).to_bytes(2, 'big') + k for p, k in sides)
        h = hashlib.sha512(data).digest()
        for _ in range(5199):
            h = hashlib.sha512(h + data).digest()
        self.assertEqual(sn.digest((A, KA), (B, KB)), h[:60])

    def test_qr_and_typed_number_match(self):
        raw = sn.digest((A, KA), (B, KB))
        qr = sn.qr_payload(raw)
        self.assertTrue(qr.startswith('wizard-safety:01'))
        self.assertEqual(len(qr), len('wizard-safety:') + 122)
        self.assertTrue(sn.matches(raw, qr))
        self.assertTrue(sn.matches(raw, sn.number(raw)))
        self.assertTrue(sn.matches(raw, sn.number(raw).replace(' ', '\n')))
        other = sn.digest((A, KA), (B, KB2))
        self.assertFalse(sn.matches(raw, sn.qr_payload(other)))
        self.assertFalse(sn.matches(raw, sn.number(other)))
        self.assertFalse(sn.matches(raw, '12345'))

    def test_missing_key_is_refused(self):
        with self.assertRaises(SafetyError):
            sn.digest((A, ''), (B, KB))


class VerifiedState(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / 'safety-numbers.json'
        self.now = [1000.0]
        self.safety = SafetyNumbers(self.path, clock=lambda: self.now[0])

    def tearDown(self):
        self.dir.cleanup()

    def test_scan_marks_verified_and_survives_restart(self):
        members = roster((A, KA), (B, KB))
        sheet = self.safety.sheet('g1', A, members, {B: 'Bob'})
        self.assertEqual([m['member_id'] for m in sheet['members']], [B])
        self.assertFalse(sheet['members'][0]['verified'])
        self.safety.mark('g1', A, members, B, scanned=sheet['members'][0]['qr'])
        self.assertTrue(SafetyNumbers(self.path).verified('g1', B))  # restart
        self.assertEqual(SafetyNumbers(self.path).verified_groups(), {'g1'})

    def test_wrong_code_is_refused(self):
        members = roster((A, KA), (B, KB))
        wrong = sn.qr_payload(sn.digest((A, KA), (B, KB2)))
        with self.assertRaises(SafetyError) as e:
            self.safety.mark('g1', A, members, B, scanned=wrong)
        self.assertEqual(e.exception.code, 'no_match')
        with self.assertRaises(SafetyError):
            self.safety.mark('g1', A, members, B)  # neither scanned nor compared
        self.assertFalse(self.safety.verified('g1', B))

    def test_key_change_drops_check_and_adds_line_once(self):
        members = roster((A, KA), (B, KB))
        self.safety.mark('g1', A, members, B, compared=True, name='Bob')
        self.assertEqual(self.safety.check('g1', A, members), [])
        self.now[0] = 2000.0
        rotated = roster((A, KA), (B, KB2))
        self.assertEqual(self.safety.check('g1', A, rotated, {B: 'Bob'}), [B])
        self.assertFalse(self.safety.verified('g1', B))
        notices = self.safety.notices('g1')
        self.assertEqual([n['text'] for n in notices], ["Bob's safety number changed. Verify again"])
        self.assertEqual(notices[0]['created_at'], 2000)
        self.assertEqual(self.safety.check('g1', A, rotated), [])  # no second line
        # A person read while still verified loses the check once the change is seen (the sheet path).
        import types
        import unified
        person = {'verified': True, 'identities': [{'network': 'messenger', 'address': 'g1'}]}
        unified.PeopleStore.mark_verified(types.SimpleNamespace(verified_groups=self.safety.verified_groups), person)
        self.assertNotIn('verified', person)
        self.safety.mark('g1', A, rotated, B, scanned=sn.number(sn.digest((A, KA), (B, KB2))))
        self.assertTrue(self.safety.verified('g1', B))

    def test_my_own_new_key_never_blames_them(self):
        self.safety.mark('g1', A, roster((A, KA), (B, KB)), B, compared=True, name='Bob')
        self.assertEqual(self.safety.check('g1', A, roster((A, KC), (B, KB)), {B: 'Bob'}), [B])
        self.assertEqual([n['text'] for n in self.safety.notices('g1')],
                         ["Your safety number with Bob changed (this Wizard's chat key is new). Verify again"])

    def test_unverified_chat_shows_nothing_on_change(self):
        self.safety.check('g1', A, roster((A, KA), (B, KB)))
        self.assertEqual(self.safety.check('g1', A, roster((A, KA), (B, KB2))), [])
        self.assertEqual(self.safety.notices('g1'), [])

    def test_member_replaced_counts_as_change(self):
        self.safety.mark('g1', A, roster((A, KA), (B, KB)), B, compared=True, name='Bob')
        self.assertEqual(self.safety.check('g1', A, roster((A, KA), (C, KC))), [B])

    def test_roster_without_keys_changes_nothing(self):
        self.safety.mark('g1', A, roster((A, KA), (B, KB)), B, compared=True)
        self.assertEqual(self.safety.check('g1', A, [{'member_id': A}, {'member_id': B}]), [])
        self.assertTrue(self.safety.verified('g1', B))

    def test_group_lists_each_member_with_its_own_number(self):
        sheet = self.safety.sheet('g3', A, roster((A, KA), (B, KB), (C, KC)))
        numbers = {m['member_id']: m['number'] for m in sheet['members']}
        self.assertEqual(set(numbers), {B, C})
        self.assertNotEqual(numbers[B], numbers[C])

    def test_clear_verification(self):
        members = roster((A, KA), (B, KB))
        self.safety.mark('g1', A, members, B, compared=True)
        self.safety.mark('g1', A, members, B, verified=False)
        self.assertFalse(self.safety.any_verified('g1'))
        self.assertEqual(json.loads(self.path.read_text())['verified'], {})


class EnginePatch(unittest.TestCase):
    def test_patch_is_recorded_and_applied_last(self):
        patch = ROOT / 'engine' / 'patches' / '0005-member-signature-keys.patch'
        text = patch.read_text()
        self.assertIn('fn member_signature_keys(', text)
        self.assertIn('value["signature_key"] = json!(key);', text)
        provenance = json.loads((ROOT / 'engine' / 'provenance.json').read_text())['member_signature_keys_patch']
        self.assertEqual(provenance['sha256'], hashlib.sha256(patch.read_bytes()).hexdigest())
        dockerfile = (ROOT / 'Dockerfile').read_text()
        self.assertLess(dockerfile.index('am /engine-patches/0004-group-routes-account-relays.patch'),
                        dockerfile.index('am /engine-patches/0005-member-signature-keys.patch'))
        self.assertIn('group-routes-account-relays,member-signature-keys"', dockerfile)
        for name in ('Dockerfile', 'Dockerfile.overlay'):
            self.assertIn(' safety_numbers.py ', (ROOT / name).read_text())


if __name__ == '__main__':
    unittest.main()
