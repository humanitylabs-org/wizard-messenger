"""The Wizard's own agents, each with one owner-chosen Messenger level. No keys to copy.

The Wizard Agent Service (the gateway every agent on this box uses for app tools) calls Messenger's
/mcp with its app grant key in X-Wizard-Grant (wizard-os spec/PERMISSIONS.md layer 2: the App
Manager mints it, keeps it in <wizard-os>/grants/agent-service.json and puts only its SHA-256 in the
`incoming` list of this app's grants file, $WIZARD_GRANTS_FILE, as `from: host:agent-service`, a name no
app ID can take). Only a
request carrying that key may name an agent in X-Wizard-Agent; Messenger then applies the level the
owner picked for that agent in Settings → Agents. The gateway authenticates each agent with the
agent's own gateway token, so an agent cannot speak as another one, and only the owner's signed-in
screen can change a level. This separates agents that cannot read the box's Wizard files (agents in
their own containers); an agent running as the same user as the Agent Service can read the gateway's
keys and tokens, so for it the levels are defense in depth until privilege separation lands.

Levels for Wizard agents stop at Draft-only: nothing here lets an agent send. The main agent
('hermes', the Wizard's own agent) is always listed; other agents appear after their first call.
Application defense in depth, not protection against host root.
"""
from __future__ import annotations
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import stat
import threading
import time
from urllib.parse import unquote

LEVELS = ('no_access', 'read_only', 'draft_only')
LABELS = {'no_access': 'No access', 'read_only': 'Read-only', 'draft_only': 'Draft-only'}
MAIN = 'hermes'
AGENT_ID = re.compile(r'[a-z0-9][a-z0-9_-]{0,63}')
KEY_RE = re.compile(r'[A-Za-z0-9_-]{32,256}')
MAX_AGENTS = 32
# Issue 895: the AI provider the gateway declares for an agent (X-Wizard-Agent-Provider, the agent's model provider).
PROVIDER_ID = re.compile(r'[a-z][a-z0-9_-]{0,31}')


class WizardAgentError(ValueError):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def clean_label(value, fallback):
    try:
        text = unquote(str(value or ''))
    except Exception:
        text = ''
    text = ' '.join(re.sub(r'[\x00-\x1f\x7f]', ' ', text).split())[:60]
    return text or fallback


GATEWAY = 'host:agent-service'  # outside the app-ID namespace: no app grant can produce this row
SHA256_HEX = re.compile(r'[0-9a-f]{64}')
MAX_GRANTS_FILE = 256 * 1024


class GatewayGrant:
    """The gateway's grant, from this app's grants file (only key hashes, never keys), re-read when it changes.

    A missing, oversized, non-regular or malformed file holds no gateway row: the gateway is then an unknown caller.
    The file is only read for a request that carries a well-formed grant, so a bad file never affects other callers.
    """
    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.stamp = None
        self.hashes = ()
        self.lock = threading.Lock()

    def _read(self):
        """(stamp, hashes) through one no-follow, non-blocking, bounded read."""
        fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            st = os.fstat(fd)
            stamp = (st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino)  # ctime: utime cannot fake it
            if stamp == self.stamp:
                return stamp, self.hashes
            if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_GRANTS_FILE:
                return stamp, ()
            data = b''
            while len(data) <= MAX_GRANTS_FILE:
                chunk = os.read(fd, MAX_GRANTS_FILE + 1 - len(data))
                if not chunk:
                    break
                data += chunk
            if len(data) > MAX_GRANTS_FILE:
                return stamp, ()
        finally:
            os.close(fd)
        doc = json.loads(data)
        rows = doc.get('incoming') if isinstance(doc, dict) else None
        return stamp, tuple((row['from'], row['sha256']) for row in (rows if isinstance(rows, list) else ())
                            if isinstance(row, dict) and isinstance(row.get('from'), str) and self.accepts(row['from'])
                            and isinstance(row.get('sha256'), str) and SHA256_HEX.fullmatch(row['sha256']))

    @staticmethod
    def accepts(caller):
        """Which `incoming` rows this grant reads: only the gateway's."""
        return caller == GATEWAY

    def current(self):
        if not self.path:
            return ()
        with self.lock:
            try:
                stamp, hashes = self._read()
            except Exception:  # missing, unreadable, malformed or pathological (deep nesting): no gateway row
                self.stamp, self.hashes = None, ()
                return ()
            # A stamp younger than 2 s is not trusted: an in-place rewrite within one mtime tick keeps inode and size.
            self.stamp = stamp if time.time_ns() - max(stamp[0], stamp[1]) > 2_000_000_000 else None
            self.hashes = hashes
            return hashes

    def caller(self, grant):
        """Who the grant belongs to (the row's `from`), taken from the file and never from the request; else None."""
        if not isinstance(grant, str) or not KEY_RE.fullmatch(grant):
            return None
        rows = self.current()
        if not rows:
            return None
        digest = hashlib.sha256(grant.encode()).hexdigest().encode()
        found = None
        for who, h in rows:  # compare against every row: the time taken does not say which one matched
            if hmac.compare_digest(digest, h.encode()):
                found = found or who
        return found

    def matches(self, grant):
        return self.caller(grant) is not None


APP_ID = re.compile(r'[a-z0-9][a-z0-9-]{0,63}')


class AppGrant(GatewayGrant):
    """Other Wizard apps on this box that declare `uses: [messenger]` (wizard-os spec/PERMISSIONS.md layer 2: the App
    Manager puts each caller's key hash in `incoming` as `from: <app id>`). Only plain app ids match, never the
    gateway's `host:` row or a `slot:` name, so an app grant can never act as the gateway (and the reverse)."""
    @staticmethod
    def accepts(caller):
        return bool(APP_ID.fullmatch(caller))


class GatewayKey:
    """Legacy per-app gateway key (Agent Services that predate app grants send `Authorization: Bearer <key>`).

    Off unless the box operator provisioned MESSENGER_GATEWAY_KEY_FILE (the same key as the Agent Service's
    <wizard-os>/app-mcp-keys/messenger). Stock installs never set it, so for them app grants stay the only gateway
    proof; a box whose Agent Service still uses per-app keys keeps its agents' Messenger tools after updating.
    """
    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.stamp = None
        self.key = ''
        self.lock = threading.Lock()

    def current(self):
        if not self.path:
            return ''
        try:
            st = self.path.stat()
        except OSError:
            return ''
        stamp = (st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino)
        with self.lock:
            if stamp != self.stamp:
                try:
                    key = self.path.read_text().strip() if stat.S_ISREG(st.st_mode) and st.st_size <= 512 else ''
                except OSError:
                    key = ''
                self.key = key if KEY_RE.fullmatch(key) else ''
                self.stamp = stamp
            return self.key

    def matches(self, authorization):
        key = self.current()
        return bool(key) and isinstance(authorization, str) and hmac.compare_digest(authorization.encode(), ('Bearer ' + key).encode())


class WizardAgents:
    def __init__(self, root=None, filename='wizard-agents.json'):
        self.path = Path(root) / filename if root else None
        self.lock = threading.RLock()
        self.agents = {}
        if self.path and self.path.exists():
            try:
                data = json.loads(self.path.read_text())
                rows = data.get('agents') if isinstance(data, dict) and data.get('version') == 1 else None
                for ident, row in (rows or {}).items():
                    if AGENT_ID.fullmatch(ident) and isinstance(row, dict) and row.get('level') in LEVELS:
                        self.agents[ident] = {'id': ident, 'label': clean_label(row.get('label'), ident), 'level': row['level'],
                                              'last_used': row.get('last_used') if isinstance(row.get('last_used'), int) else None}
                        if isinstance(row.get('provider'), str) and PROVIDER_ID.fullmatch(row['provider']):
                            self.agents[ident]['provider'] = row['provider']
            except (OSError, ValueError, TypeError, AttributeError):
                self.agents = {}  # Corrupt store fails closed: every agent is No access until the owner picks again.

    def _save(self):
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        with tmp.open('w') as f:
            os.chmod(tmp, 0o600)
            json.dump({'version': 1, 'agents': self.agents}, f)
            f.flush(); os.fsync(f.fileno())
        os.replace(tmp, self.path)

    def caller(self, agent_id, label=None, provider=None):
        """The row a gateway call speaks for. Unknown agents are remembered at No access so the owner sees them.
        `provider`: the AI provider the gateway declares for that agent (issue 895), kept for the Wizard-chat notice."""
        ident = (agent_id or '').strip()
        if not AGENT_ID.fullmatch(ident):
            return None
        provider = (provider or '').strip().lower()
        provider = provider if PROVIDER_ID.fullmatch(provider) else None
        with self.lock:
            row = self.agents.get(ident)
            fresh = clean_label(label, 'Your Wizard agent' if ident == MAIN else ident)
            now = int(time.time() * 1000)
            if row is None:
                if len(self.agents) >= MAX_AGENTS:
                    return {'id': ident, 'label': fresh, 'level': 'no_access', 'last_used': now}
                row = self.agents[ident] = {'id': ident, 'label': fresh, 'level': 'no_access', 'last_used': now}
                if provider:
                    row['provider'] = provider
                self._save()
            else:
                changed = (label and row['label'] != fresh) or not row.get('last_used') or now - row['last_used'] > 60000
                if provider and row.get('provider') != provider:
                    row['provider'], changed = provider, True
                if label:
                    row['label'] = fresh
                row['last_used'] = now
                if changed:
                    self._save()
            return dict(row)

    def set_level(self, agent_id, level):
        if level not in LEVELS:
            raise WizardAgentError('invalid_level', 'Choose No access, Read-only or Draft-only')
        ident = (agent_id or '').strip()
        if not AGENT_ID.fullmatch(ident):
            raise WizardAgentError('not_found', 'No such agent', 404)
        with self.lock:
            row = self.agents.get(ident)
            if row is None:
                if ident != MAIN:
                    raise WizardAgentError('not_found', 'No such agent', 404)
                row = self.agents[ident] = {'id': ident, 'label': 'Your Wizard agent', 'level': 'no_access', 'last_used': None}
            row['level'] = level
            self._save()
            return dict(row, label_level=LABELS[level])

    def list(self):
        with self.lock:
            rows = dict(self.agents)
        if MAIN not in rows:
            rows[MAIN] = {'id': MAIN, 'label': 'Your Wizard agent', 'level': 'no_access', 'last_used': None}
        out = [dict(r, main=r['id'] == MAIN, level_label=LABELS[r['level']]) for r in rows.values()]
        return sorted(out, key=lambda r: (not r['main'], r['label'].casefold()))
