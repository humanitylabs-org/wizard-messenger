"""Opt-in, installation-local owner handoff. Never an agent capability.

Gateway authenticates the outer Wizard owner BEFORE signing each forwarded
request, strips client proof headers, and never signs agent/bearer ingress.
Keys are independent private files mounted outside Messenger's data volume.
"""
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import stat
import threading
import time
from engine import EngineError, vault_password

HEADER = 'X-Messenger-Owner-Proof'
DOMAIN = 'wizard-messenger-owner-v1'
# Platform owner proof (wizard-os spec/OWNER_PROOF.md, DECISIONS 106 approved, amended by 107): the App Manager's owner edge signs with this header and
# domain, bound to the app id. The legacy header/domain above stay accepted for boxes still on a hand-built ingress.
PLATFORM_HEADER = 'X-Wizard-App-Owner-Proof'
PLATFORM_DOMAIN = 'wizard-app-owner-v1'


def private_key(path):
    # Refuse symlinks and permissive credentials, including manager chmod damage.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
            raise ValueError('Trusted owner key must be a private regular file')
        raw = os.read(fd, 33)
        if len(raw) != 32:
            raise ValueError('Trusted owner key must contain exactly 32 bytes')
        return raw
    finally:
        os.close(fd)


def sign_request(key, method, target, *, now=None, nonce=None):
    """Gateway integration helper; call only AFTER authenticated-owner resolution."""
    timestamp = str(int(time.time() if now is None else now))
    nonce = nonce or secrets.token_hex(24)
    message = '\n'.join((DOMAIN, timestamp, nonce, method, target)).encode()
    signature = hmac.new(key, message, hashlib.sha256).hexdigest()
    return '.'.join((timestamp, nonce, signature))


def sign_platform_request(key, app_id, method, target, *, now=None, nonce=None):
    """What the platform owner edge sends (tests and fixtures only; Messenger never signs in production)."""
    timestamp = str(int(time.time() if now is None else now))
    nonce = nonce or secrets.token_hex(24)
    message = '\n'.join((PLATFORM_DOMAIN, app_id, timestamp, nonce, method, target)).encode()
    return '.'.join((timestamp, nonce, hmac.new(key, message, hashlib.sha256).hexdigest()))


class TrustedOwner:
    def __init__(self, data, *, enabled=False, proof_file=None, wrap_file=None, app_id='messenger'):
        self.enabled = enabled
        self.app_id = app_id
        self.lock = threading.Lock()
        self.seen = {}
        if not enabled:
            return
        if not data or not proof_file or not wrap_file:
            raise ValueError('Trusted owner requires persistent data and independent proof/wrapping keys')
        if any(Path(path).resolve().is_relative_to(Path(data).resolve()) for path in (proof_file, wrap_file)):
            raise ValueError('Trusted owner keys must be outside the Messages data volume')
        self.proof_key = private_key(proof_file)
        self.wrap_key = private_key(wrap_file)
        if hmac.compare_digest(self.proof_key, self.wrap_key):
            raise ValueError('Trusted owner proof and wrapping keys must differ')
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        self.cipher = AESGCM(self.wrap_key)
        self.path = Path(data) / 'trusted-owner-unlock.json'

    @classmethod
    def from_environment(cls, data):
        env = os.environ.get
        # The App Manager provisions WIZARD_OWNER_* for apps that declare `owner_proof` in wizard.md; a box with a
        # hand-built ingress keeps its MESSENGER_OWNER_* lines. An explicit MESSENGER_TRUST_WIZARD_OWNER=0 opts out.
        flag = env('MESSENGER_TRUST_WIZARD_OWNER')
        platform = bool(env('WIZARD_OWNER_PROOF_KEY_FILE') and env('WIZARD_OWNER_WRAP_KEY_FILE'))
        return cls(data, enabled=flag == '1' or (flag is None and platform),
                   proof_file=env('MESSENGER_OWNER_PROOF_KEY_FILE') or env('WIZARD_OWNER_PROOF_KEY_FILE'),
                   wrap_file=env('MESSENGER_OWNER_WRAP_KEY_FILE') or env('WIZARD_OWNER_WRAP_KEY_FILE'),
                   app_id=env('WIZARD_OWNER_PROOF_APP') or 'messenger')

    def require(self, handler):
        if not self.enabled:
            raise EngineError('trusted_owner_disabled', 'Wizard owner access is not enabled', 403)
        # A bearer can NEVER borrow browser authority, even with a valid proof.
        if handler.headers.get('Authorization'):
            raise EngineError('owner_only', 'Owner browser access is required', 403)
        handler._origin(required=handler.command not in ('GET', 'HEAD'))
        legacy = handler.headers.get_all(HEADER, [])
        platform = handler.headers.get_all(PLATFORM_HEADER, [])
        try:
            # Exactly one proof, of one kind: both kinds at once means something in front is misconfigured.
            if len(legacy) + len(platform) != 1:
                raise ValueError()
            value = (platform or legacy)[0]
            timestamp, nonce, signature = value.split('.')
            if not timestamp.isdigit() or len(nonce) != 48 or any(c not in '0123456789abcdef' for c in nonce):
                raise ValueError()
            now = time.time()
            if abs(now - int(timestamp)) > 30:
                raise ValueError()
            if platform:
                expected = sign_platform_request(self.proof_key, self.app_id, handler.command, handler.path,
                                                 now=int(timestamp), nonce=nonce)
            else:
                expected = sign_request(self.proof_key, handler.command, handler.path, now=int(timestamp), nonce=nonce)
            if not hmac.compare_digest(expected, value):
                raise ValueError()
            with self.lock:
                self.seen = {k: v for k, v in self.seen.items() if v > now}
                if nonce in self.seen or len(self.seen) >= 8192:
                    raise ValueError()
                self.seen[nonce] = now + 61
        except (ValueError, TypeError, OverflowError):
            raise EngineError('trusted_gateway_required', 'Open Messages through your authenticated Wizard', 403) from None

    def remember(self, password, credential):
        """Called only after successful owner password verification + vault unlock."""
        vault_password(password)
        nonce = secrets.token_bytes(12)
        aad = json.dumps(credential, sort_keys=True).encode()
        encrypted = self.cipher.encrypt(nonce, password.encode(), aad)
        payload = json.dumps({'version': 1, 'nonce': base64.b64encode(nonce).decode(),
                              'ciphertext': base64.b64encode(encrypted).decode()}).encode()
        temp = self.path.with_name('.trusted-owner-' + secrets.token_hex(12))
        try:
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(payload); stream.flush(); os.fsync(stream.fileno())
            os.replace(temp, self.path)
            directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try: os.fsync(directory)
            finally: os.close(directory)
        finally:
            temp.unlink(missing_ok=True)

    def password(self, credential):
        if not self.path.exists():
            return None
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, 'rb') as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
                    raise ValueError()
                if info.st_mode & 0o077:
                    # App Manager backups widen app-data to 0777 while Messenger keeps running. Our own file
                    # (same uid, regular, not a symlink): tighten it back instead of locking the owner out.
                    os.fchmod(stream.fileno(), 0o600)
                value = json.loads(stream.read(8193))
            if value['version'] != 1:
                raise ValueError()
            aad = json.dumps(credential, sort_keys=True).encode()
            password = self.cipher.decrypt(base64.b64decode(value['nonce'], validate=True),
                base64.b64decode(value['ciphertext'], validate=True), aad).decode()
            return vault_password(password)
        except Exception:
            # Never replace, clear or log a failed envelope, nor touch account data.
            raise EngineError('remembered_unlock_unavailable', 'Unlock once with your existing passphrase to remember this Wizard again.', 401) from None

    def forget(self):
        self.path.unlink(missing_ok=True)
        directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try: os.fsync(directory)
        finally: os.close(directory)


class BoxKey:
    """Issue 667: the vault key of a Messenger set up on a Wizard WITHOUT the platform owner proof (the App Manager's
    default). Setup makes a random key (never shown, never typed) and the box keeps it here, a private 0600 file in
    Messenger's own data, the way other Wizard apps keep their keys. A restart unlocks the vault from it, so the owner
    never invents or retypes a passphrase. An owner who chose a passphrase before has no such file and keeps it."""
    NAME = 'box-unlock.json'

    def __init__(self, data):
        self.path = Path(data) / self.NAME if data else None
        self._memory = None  # no data dir (tests): kept for the life of the process only

    def exists(self):
        return self._memory is not None if self.path is None else self.path.exists()

    def claimed(self):
        """Issue 667 (fresh Mac): has any browser had a full owner session from this key yet? Until then the Wizard
        window on the box may open with no tailnet identity (a Mac before its Tailscale sign-in), as before the first
        address existed; afterwards a cookieless call needs Wizard's front door."""
        if self.path is None:
            return getattr(self, '_claimed', False)
        return self.path.with_name('box-claimed').exists()

    def claim(self):
        if self.path is None:
            self._claimed = True
            return
        marker = self.path.with_name('box-claimed')
        if marker.exists():
            return
        fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(b'1'); stream.flush(); os.fsync(stream.fileno())

    def forget_claim(self):
        if self.path is None:
            self._claimed = False
        else:
            self.path.with_name('box-claimed').unlink(missing_ok=True)

    def remember(self, password):
        vault_password(password)
        self._write({'version': 1, 'vault_password': password})

    def _write(self, value):
        if self.path is None:
            self._memory = value
            return
        payload = json.dumps(value).encode()
        temp = self.path.with_name('.box-unlock-' + secrets.token_hex(12))
        try:
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(payload); stream.flush(); os.fsync(stream.fileno())
            os.replace(temp, self.path)
            directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try: os.fsync(directory)
            finally: os.close(directory)
        finally:
            temp.unlink(missing_ok=True)

    def _read(self):
        if self.path is None:
            return self._memory
        if not self.path.exists():
            return None
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, 'rb') as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
                    raise ValueError()
                if info.st_mode & 0o077:
                    os.fchmod(stream.fileno(), 0o600)  # an App Manager backup widened app-data: tighten our own file
                value = json.loads(stream.read(8193))
            if not isinstance(value, dict) or value.get('version') not in (1, 2):
                raise ValueError()
            return value
        except Exception:
            # Never replace, clear or log a damaged key file, nor touch account data.
            raise EngineError('remembered_unlock_unavailable', 'Messages could not read its key on this Wizard.', 401) from None

    # Issue 669: an owner who wants one puts a passphrase on the kept key. The key is then
    # stored only wrapped with it (scrypt + AES-GCM, version 2), so nothing on the box can open the vault by itself:
    # after a restart, a Lock or on a new device Messenger asks for the passphrase, as before issue 667. The
    # passphrase itself is never stored.
    LOCK_AAD = b'wizard-messenger-box-lock-v1'

    @staticmethod
    def _lock_cipher(passphrase, salt):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        vault_password(passphrase)
        return AESGCM(hashlib.scrypt(passphrase.encode(), salt=salt, n=16384, r=8, p=1, dklen=32))

    def locked(self):
        """True when the owner put a passphrase on the kept key (issue 669)."""
        value = self._read()
        return bool(value) and value.get('version') == 2

    def lock_with(self, passphrase):
        """Wrap the kept key with the owner's passphrase. Only a plain kept key can be wrapped."""
        value = self._read()
        if not value or value.get('version') != 1:
            raise EngineError('passphrase_lock_unavailable', 'Messages has no key on this Wizard to lock', 409)
        self.wrap_with(value['vault_password'], passphrase)

    def wrap_with(self, key, passphrase):
        """Keep the vault key `key` only wrapped with the owner's passphrase (version 2). Issue 1680 (switch
        change-passphrase) also calls it to change the passphrase: the vault key itself never changes."""
        if not isinstance(passphrase, str) or len(passphrase) < 16:
            raise EngineError('invalid_vault_password', 'Needs at least 16 characters.', 400)
        vault_password(key)
        salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
        sealed = self._lock_cipher(passphrase, salt).encrypt(nonce, key.encode(), self.LOCK_AAD)
        self._write({'version': 2, 'salt': base64.b64encode(salt).decode(), 'nonce': base64.b64encode(nonce).decode(),
                     'ciphertext': base64.b64encode(sealed).decode()})

    def open_with(self, passphrase):
        """The vault key from a passphrase-locked kept key, or vault_unlock_failed for a wrong passphrase."""
        value = self._read()
        if not value or value.get('version') != 2:
            raise EngineError('passphrase_lock_off', 'Messages has no passphrase on this Wizard', 409)
        try:
            cipher = self._lock_cipher(passphrase, base64.b64decode(value['salt'], validate=True))
            return vault_password(cipher.decrypt(base64.b64decode(value['nonce'], validate=True),
                base64.b64decode(value['ciphertext'], validate=True), self.LOCK_AAD).decode())
        except Exception:
            raise EngineError('vault_unlock_failed', 'That passphrase is not right', 401) from None

    def unlock_with(self, passphrase):
        """Take the passphrase off again: the kept key goes back to opening Messenger by itself."""
        self.remember(self.open_with(passphrase))

    def password(self):
        """The kept vault key, or None when there is none or the owner put a passphrase on it (issue 669)."""
        value = self._read()
        if not value or value.get('version') != 1:
            return None
        try:
            return vault_password(value['vault_password'])
        except Exception:
            raise EngineError('remembered_unlock_unavailable', 'Messages could not read its key on this Wizard.', 401) from None
