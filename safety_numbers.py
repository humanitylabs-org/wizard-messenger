"""Safety numbers for Wizard-to-Wizard chats (issue 887; derivation in docs/safety-numbers.md).

A pair of members gets one 60-digit number (12 groups of 5). Both sides compute it from the same input: the two
members' Nostr public keys plus their current MLS leaf signature keys, ordered by Nostr key, so the numbers match.
Comparing it (or scanning the other side's QR code) proves no NIP-05 host, directory or relay swapped a key in.

Verified state is kept on this box per chat and per member, with the key material it covered. When a verified
member's material changes (a new leaf key, a new device, a re-added member, a new identity) the check goes and the
chat gets one system line until it is verified again. Unverified chats show nothing on a change.
"""
import hashlib
import json
import re
import threading
import time
from pathlib import Path

VERSION = 1
ITERATIONS = 5200  # as Signal's numeric fingerprints: slows brute-forcing a colliding key pair
DOMAIN = b'wizard-messenger.safety-number.v1'
HEX = re.compile(r'[0-9a-f]+\Z')
PUBKEY = re.compile(r'[0-9a-f]{64}\Z')
QR_PREFIX = 'wizard-safety:'
CHANGED = "{name}'s safety number changed. Verify again"
OWN_CHANGED = "Your safety number with {name} changed (this Wizard's chat key is new). Verify again"


class SafetyError(Exception):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def _side(pubkey, signature_key):
    pubkey = (pubkey or '').lower()
    signature_key = (signature_key or '').lower()
    if not PUBKEY.fullmatch(pubkey):
        raise SafetyError('no_key', 'This member has no public key yet', 409)
    if not signature_key or len(signature_key) % 2 or len(signature_key) > 512 or not HEX.fullmatch(signature_key):
        raise SafetyError('no_key', 'This member has no chat key yet', 409)
    return bytes.fromhex(pubkey), bytes.fromhex(signature_key)


def digest(a, b):
    """60 bytes for the pair; a and b are (nostr pubkey hex, leaf signature key hex), in either order."""
    sides = sorted([_side(*a), _side(*b)])
    data = DOMAIN + bytes([VERSION])
    for pubkey, signature_key in sides:
        data += pubkey + len(signature_key).to_bytes(2, 'big') + signature_key
    h = hashlib.sha512(data).digest()
    for _ in range(ITERATIONS - 1):
        h = hashlib.sha512(h + data).digest()
    return h[:60]


def number(raw):
    """12 groups of 5 digits: each 5-byte chunk taken mod 100000."""
    return ' '.join('%05d' % (int.from_bytes(raw[i:i + 5], 'big') % 100000) for i in range(0, 60, 5))


def qr_payload(raw):
    """What the QR code holds: the version byte plus the same 60 bytes, as text."""
    return QR_PREFIX + bytes([VERSION]).hex() + raw.hex()


def matches(raw, scanned):
    """A scanned QR payload or a typed/pasted number matches this pair's number."""
    if not isinstance(scanned, str):
        return False
    value = scanned.strip().lower()
    if value.startswith(QR_PREFIX):
        return value == qr_payload(raw)
    digits = re.sub(r'\D', '', value)
    return len(digits) == 60 and digits == number(raw).replace(' ', '')


def material(a, b):
    """The key material a verification covered (order-independent)."""
    return hashlib.sha256(b''.join(sorted(p + s for p, s in [_side(*a), _side(*b)]))).hexdigest()


def own_member(own, members):
    """(own pubkey, own leaf key) from the roster; own is this account's Nostr public key (hex)."""
    mine = next((m for m in members if member_key(m)[0] == own), {})
    return own, mine.get('signature_key') or ''


def side_hash(key):
    """One member's part of the material (their Nostr key and leaf key), to tell whose key changed."""
    pubkey, signature_key = _side(*key)
    return hashlib.sha256(pubkey + signature_key).hexdigest()


def member_key(member):
    """(nostr pubkey hex, leaf signature key hex) for one engine member."""
    pubkey = member.get('member_id') or member.get('account_id') or ''
    return pubkey, member.get('signature_key') or ''


class SafetyNumbers:
    def __init__(self, path, clock=time.time):
        self.path = Path(path)
        self.clock = clock
        self.lock = threading.Lock()
        self.state = self._load()

    def _load(self):
        try:
            state = json.loads(self.path.read_text())
            if isinstance(state, dict):
                state.setdefault('verified', {})
                state.setdefault('changes', {})
                return state
        except (OSError, ValueError):
            pass
        return {'verified': {}, 'changes': {}}

    def _save(self):
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.state, sort_keys=True))
        tmp.replace(self.path)

    def verified(self, group, peer):
        return bool(self.state['verified'].get(group, {}).get(peer))

    def any_verified(self, group):
        with self.lock:
            return bool(self.state['verified'].get(group))

    def verified_groups(self):
        with self.lock:
            return set(self.state['verified'])

    def check(self, group, own, members, names=None):
        """Compare current keys with what was verified; a change drops the check and adds the chat line.
        own is this account's Nostr public key (hex), members the engine roster (member_id, signature_key).
        Returns the peers whose number changed."""
        names = names or {}
        own_key = own_member(own, members)
        changed = []
        with self.lock:
            kept = self.state['verified'].get(group) or {}
            if not kept or not own_key[1]:
                return []  # nothing verified, or a roster without keys (older engine): nothing to compare
            current, sides, unknown = {}, {}, set()
            for m in members:
                peer = member_key(m)[0]
                if peer and peer != own_key[0]:
                    try:
                        current[peer] = material(own_key, member_key(m))
                        sides[peer] = side_hash(member_key(m))
                    except SafetyError:
                        unknown.add(peer)
            for peer, covered in list(kept.items()):
                if peer in unknown or (peer in current and current[peer] == covered.get('material')):
                    continue
                if peer not in current and not members:
                    continue  # no roster read this time: nothing to compare
                del kept[peer]
                name = names.get(peer) or covered.get('name') or 'This contact'
                # Their part unchanged: only this Wizard's own leaf key is new, so the line never blames them.
                own_only = peer in sides and covered.get('peer') == sides[peer]
                self.state['changes'].setdefault(group, []).append(
                    {'id': 'safety-changed:%s:%d' % (peer[:16], int(self.clock() * 1000)), 'kind': 'safety_changed',
                     'peer': peer, 'text': (OWN_CHANGED if own_only else CHANGED).format(name=name), 'created_at': int(self.clock())})
                del self.state['changes'][group][:-20]
                changed.append(peer)
            if not kept:
                self.state['verified'].pop(group, None)
            if changed:
                self._save()
        return changed

    def mark(self, group, own, members, peer, scanned=None, compared=False, verified=True, name=''):
        """Mark one member verified: after a matching scan/typed number, or the owner's own manual compare."""
        own_key = own_member(own, members)
        member = next((m for m in members if member_key(m)[0] == peer and peer != own_key[0]), None)
        if member is None:
            raise SafetyError('not_member', 'That person is not in this chat', 404)
        if verified:
            raw = digest(own_key, member_key(member))
            if scanned is not None and not matches(raw, scanned):
                raise SafetyError('no_match', "That code doesn't match. This may not be the right person, or their keys changed.", 409)
            if scanned is None and compared is not True:
                raise SafetyError('invalid_input', 'Scan their code or compare the number first', 400)
        with self.lock:
            if verified:
                self.state['verified'].setdefault(group, {})[peer] = {
                    'material': material(own_key, member_key(member)), 'peer': side_hash(member_key(member)),
                    'at': int(self.clock()), 'name': (name or '')[:160]}
            else:
                kept = self.state['verified'].get(group) or {}
                kept.pop(peer, None)
                if not kept:
                    self.state['verified'].pop(group, None)
            self._save()

    def notices(self, group):
        return [dict(n) for n in self.state['changes'].get(group, [])]

    def sheet(self, group, own, members, names=None):
        """The Verify safety number sheet: one entry per other member with number, QR payload and state (the caller runs
        check() first, so a change is noticed before the state is shown)."""
        names = names or {}
        own_key = own_member(own, members)
        rows = []
        for m in members:
            peer = member_key(m)[0]
            if not peer or peer == own_key[0]:
                continue
            row = {'member_id': peer, 'npub': m.get('npub'), 'name': names.get(peer) or m.get('display_name') or '',
                   'verified': self.verified(group, peer)}
            try:
                raw = digest(own_key, member_key(m))
                row.update(number=number(raw), qr=qr_payload(raw))
            except SafetyError as e:
                row.update(number=None, qr=None, error=e.message)
            rows.append(row)
        return {'group_id': group, 'members': rows, 'version': VERSION}
