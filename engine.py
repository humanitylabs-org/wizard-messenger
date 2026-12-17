"""Pinned MDK v0.12.0 adapter. No cryptography or signing implementation.

All account secrets stay in upstream's OS keychain backend. The headless
Secret Service vault is encrypted by GNOME Keyring and unlocked via stdin.
Messages and imported keys cross only the private wnd Unix socket, never argv.
"""
from __future__ import annotations
import copy
import json
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import socket
import sqlite3
import subprocess
import threading
import time
import agent_label
import agent_disclosure
import media_servers
import chat_profile
import relays as relay_list
from switches import SwitchStore
from relay_gap import RelayGap, away_line

MDK_REV = '122bd90ffac60bb6311346e228d0f609a18521ee'
PUBLIC = re.compile(r'(?:[0-9a-f]{64}|npub1[023456789acdefghjklmnpqrstuvwxyz]{58})\Z')
GROUP = re.compile(r'(?:[0-9a-f]{2}){16,64}\Z')

EXPIRED_MEDIA='No longer available (over 30 days old)'

class EngineError(Exception):
    def __init__(self, code, message, status=409):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status

def _json_failure(stdout):
    """True when wn's stdout is its own JSON error ({"ok": false, "error": {...}})."""
    try: body = json.loads(stdout or '')
    except (TypeError, ValueError): return False
    return isinstance(body, dict) and body.get('ok') is False and isinstance(body.get('error'), dict)

def text(value, field, maximum=160):
    if not isinstance(value, str) or not value.strip() or len(value.encode('utf-8')) > maximum or '\x00' in value:
        raise EngineError('invalid_input', f'Invalid {field}', 400)
    return value

def peer_member(members, own):
    """The other person in a DM's member list: the member that is not this account (by any of its ids)."""
    own=own or {}
    mine={own.get(k) for k in ('account_id','member_id','npub')}-{None}
    return next((m for m in members if not mine.intersection(m.get(k) for k in ('account_id','member_id','npub'))),{})

def public_key(value):
    if not isinstance(value, str) or not PUBLIC.fullmatch(value):
        raise EngineError('invalid_public_key', 'Use a lowercase npub or 64-character hex public key', 400)
    return value

def timeline_row(m, me, names=None):
    """One materialized Marmot message as the view's row: text, edits, delete tombstone, reactions, reply quote."""
    by=(m.get('reactions') or {}).get('by_emoji') or {}
    reactions=[{'key':k,'count':len(v) if isinstance(v,list) else int(v or 0),'mine':isinstance(v,list) and me in v} for k,v in by.items()]
    reactions=[r for r in reactions if r['count']>0]
    for reaction in reactions:
        senders = by[reaction['key']]
        reaction['reactors'] = [{'id': ident, 'name': 'You' if ident == me else (names or {}).get(ident) or ident,
                                 'mine': ident == me, 'avatar': None} for ident in dict.fromkeys(senders) if isinstance(ident, str)] if isinstance(senders, list) else []
        reaction['identities_complete'] = len(reaction['reactors']) == reaction['count']
    preview=m.get('reply_preview') or None
    reply=None
    if m.get('reply_to_message_id'):
        reply={'message_id':m['reply_to_message_id'],'text':agent_label.read((preview or {}).get('plaintext') or '','')[0],'deleted':bool((preview or {}).get('deleted')),
               'outgoing':bool(preview) and preview.get('sender')==me,'missing':preview is None}
    # Issue 877: a message the signer's agent wrote carries a checked agent field; its first line is for older clients.
    shown,agent=agent_label.read(m.get('plaintext',''),m.get('from') or '',(me,) if me and m.get('direction')=='sent' else ())
    row={'message_id':m['message_id'],'group_id':m['group_id'],'author':m['from'],'author_name':m.get('from_display_name',''),
            'text':'' if m.get('deleted') else shown,'direction':m['direction'],'created_at':m.get('timeline_at') or m.get('received_at'),
            'edited':bool(m.get('edit')),'deleted':bool(m.get('deleted')),'reactions':reactions,'reply':reply,
            'attachments':[] if m.get('deleted') else timeline_attachments(m)}
    if agent and not m.get('deleted'): row['agent']=dict(agent,label=agent_label.label(agent))
    return row

HEX64 = re.compile(r'[0-9a-f]{64}\Z')

def timeline_attachments(m):
    """Encrypted-media (MIP-04) references carried as `imeta` tags on a kind-9 message.
    Only the display fields leave the engine; locators, nonces and ciphertext hashes stay inside wnd,
    which resolves them again from the group history when a file is downloaded by its plaintext hash."""
    out=[]
    for tag in ((m.get('media') or {}).get('imeta') or [])[:32]:
        if not isinstance(tag,list): continue
        fields={}
        for f in tag[1:]:
            if isinstance(f,str) and ' ' in f:
                k,v=f.split(' ',1); fields.setdefault(k,v)
        digest=fields.get('plaintext_sha256','')
        if not HEX64.fullmatch(digest): continue
        mime=fields.get('m','').strip().lower()
        if not re.fullmatch(r'[a-z0-9.+-]+/[a-z0-9.+-]+',mime): mime='application/octet-stream'
        item={'sha256':digest,'mime':mime,'filename':fields.get('filename','')[:200]}
        dim=re.fullmatch(r'(\d{1,6})x(\d{1,6})',fields.get('dim',''))
        if dim and all(0<int(x)<10**6 for x in dim.groups()): item['w'],item['h']=int(dim.group(1)),int(dim.group(2))
        out.append(item)
    return out


def group_id(value):
    if not isinstance(value, str) or not GROUP.fullmatch(value):
        raise EngineError('invalid_group_id', 'Invalid group identifier', 400)
    return value

def vault_password(value):
    """The single passphrase rule shared by the vault and the browser verifier."""
    if (not isinstance(value, str) or len(value) < 16 or len(value.encode('utf-8')) > 1024
            or any(c in value for c in '\x00\r\n')):
        raise EngineError('invalid_vault_password', 'Use a passphrase of at least 16 characters, on one line', 400)
    return value

# Issue 356: how long a DM's members are kept before a background refresh (a member without a name: sooner).
MEMBERS_TTL = 600.0
MEMBERS_NAMELESS_TTL = 60.0

class MarmotEngine:
    def __init__(self, data='/data', relays=None):
        self.data = Path(data)
        self.home = self.data / 'marmot'
        self.runtime = Path(os.environ.get('XDG_RUNTIME_DIR', '/run/messenger'))
        self.socket = self.runtime / 'wnd.sock'
        self.service = 'org.wizardos.messenger.marmot.v1'
        # Issue 884: the list is the owner's (Settings › Wizard chats › Relays), read again at every wnd start.
        self.fixed_relays = list(relays) if relays else None
        self.relays = self.fixed_relays or relay_list.load(self.data)
        self.relays_synced = self.data / 'relays-synced.json'
        self.relays_retry_at = 0.0
        self.relays_retry_wait = 30.0
        self.data.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.runtime.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.home.mkdir(exist_ok=True, mode=0o700)
        # Writes (sends, setup, lock, a daemon restart) take `mutex` alone. Reads share `_reading()` (issue 356): they
        # wait for a write, never for each other, so an opening view's reads don't queue behind the unread count.
        self.mutex = threading.RLock()
        self._read_cv = threading.Condition(threading.Lock())
        self._readers = 0
        self._local = threading.local()
        # Issue 356: a DM's two members barely change, so they are asked once (not on every list, read and send).
        self._members = {}  # group -> (fresh until, members | None for not a DM)
        self._refreshing = set()
        self._cache_lock = threading.Lock()
        self.daemon = None
        self.keyring_process = None
        self.unlocked = False
        self.marker = self.data / 'identity-public.json'
        # Issue 288: the address was made on this Wizard while the relays were out of reach, so its keys still wait
        # to be published. The guard thread publishes them once the relays answer.
        self.keys_pending = self.data / 'keys-pending'
        self.keys_retry_at = 0.0
        self.keys_retry_wait = 30.0
        # Issue 883: relays drop Wizard-to-Wizard messages after 30 days; this notices a longer absence.
        self.relay_gap = RelayGap(self.data / 'relay-expiry.json')
        # Issue 885: names travel inside Wizard chats (switch private-profiles), not in a public profile.
        self.profiles = chat_profile.ChatProfiles(self.data / 'chat-profiles.json')
        self.switches = SwitchStore(self.data / 'switches.json')
        # Issue 895: which kind of AI reads each side of a Wizard chat. agent_read(group) -> this box's declaration
        # for that chat, set by the view server (it holds the agent levels and Catch me up grants); None = not yet.
        self.disclosure = agent_disclosure.AgentDisclosure(self.data / 'agent-disclosure.json')
        self.agent_read = None
        self.env = os.environ.copy()
        self.env.update(WN_HOME=str(self.home), WN_SOCKET=str(self.socket), WN_SECRET_STORE='keychain', WN_KEYCHAIN_SERVICE=self.service, XDG_DATA_HOME=str(self.data), XDG_RUNTIME_DIR=str(self.runtime), GNOME_KEYRING_CONTROL=str(self.runtime / 'keyring'), RUST_LOG='off')
        # Never inherit a development file-store switch or inject one.
        self.env.pop('WN_DEV_SETTLEMENT_QUIESCENCE_MS', None)
        if os.environ.get('MESSENGER_WND_GUARD', '1') == '1':
            threading.Thread(target=self._guard_memory, name='wnd-memory-guard', daemon=True).start()
        with self._db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS contacts (pubkey TEXT PRIMARY KEY, label TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS sends (request_id TEXT PRIMARY KEY, group_id TEXT NOT NULL, body_sha256 TEXT NOT NULL, state TEXT NOT NULL, result_json TEXT)')

    @contextmanager
    def _db(self):
        connection = sqlite3.connect(self.data / 'contacts.sqlite', timeout=10)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    @contextmanager
    def _writing(self):
        """An operation that may change something (or restart the daemon): alone, after every running read."""
        with self.mutex:
            local = self._local
            depth = getattr(local, 'writes', 0)
            if not depth:
                with self._read_cv:
                    while self._readers - getattr(local, 'reads', 0) > 0:  # a read on this thread can't wait for itself
                        self._read_cv.wait()
            local.writes = depth + 1
            try:
                yield
            finally:
                local.writes = depth

    @contextmanager
    def _reading(self):
        """A read-only daemon call: runs side by side with other reads, never during a write (issue 356)."""
        local = self._local
        if getattr(local, 'writes', 0) or getattr(local, 'reads', 0):
            yield  # already inside a write or a read on this thread
            return
        with self.mutex:  # a write in progress (or waiting for reads to end) goes first
            with self._read_cv:
                self._readers += 1
        local.reads = 1
        try:
            yield
        finally:
            local.reads = 0
            with self._read_cv:
                self._readers -= 1
                if not self._readers:
                    self._read_cv.notify_all()

    def _forget_members(self, group=None):
        with self._cache_lock:
            if group is None: self._members.clear()
            else: self._members.pop(group, None)

    def _refresh_later(self, key, work):
        """Run `work` once in the background (deduplicated by key); the caller keeps answering from its cache."""
        with self._cache_lock:
            if key in self._refreshing: return
            self._refreshing.add(key)
        def run():
            try:
                if self.status()['state'] == 'ready':
                    with self._reading(): work()
            except Exception:
                pass
            finally:
                with self._cache_lock: self._refreshing.discard(key)
        threading.Thread(target=run, name='messenger-cache-refresh', daemon=True).start()

    def daemon_memory_mb(self):
        daemon = self.daemon
        if daemon is None or daemon.poll() is not None:
            return 0.0
        try:
            with open(f'/proc/{daemon.pid}/status') as status:
                return sum(int(line.split()[1]) for line in status if line.startswith(('VmRSS:', 'VmSwap:'))) / 1024
        except (OSError, ValueError, IndexError):
            return 0.0

    def recycle_if_bloated(self, limit_mb=None):
        """wnd grows a few MB a second even on a tiny account until the container's memory limit swaps everything
        and the kernel kills it, which slows every Messenger request long before that (31 Oct 2026). Restart only
        the daemon, and only between operations: every RPC holds the mutex, so no send is ever cut in half.
        If the relaunch fails the engine reads as locked and keep_unlocked opens it again."""
        limit = limit_mb or float(os.environ.get('MESSENGER_WND_MAX_MB', '600'))
        if self.daemon_memory_mb() < limit:
            return False
        with self._writing():
            if not self.unlocked or self.daemon_memory_mb() < limit:
                return False
            try: self._restart_daemon()
            except EngineError: pass
            return True

    def _guard_memory(self):
        while True:
            time.sleep(15)
            try: self.recycle_if_bloated()
            except Exception: pass
            try: self.publish_pending_keys()
            except Exception: pass
            try:
                if self.status()['state'] == 'ready': self.relay_gap.alive()
            except Exception: pass
            try: self.sync_account_relays()
            except Exception: pass
            try: self.sync_private_profiles()
            except Exception: pass
            try: self.sync_agent_disclosure()
            except Exception: pass

    def publish_pending_keys(self, now=None):
        """Publish the keys of an address made while the relays were out of reach (issue 288). Others can start a
        chat with it only after this. Retries with a growing wait (30 s up to 10 min) and stops once it worked."""
        now = time.time() if now is None else now
        if not self.keys_pending.exists() or now < self.keys_retry_at or self.status()['state'] != 'ready':
            return False
        with self._writing():
            try:
                self._execute({'Keys':{'command':'Publish'}})
            except EngineError:
                self.keys_retry_at = now + self.keys_retry_wait
                self.keys_retry_wait = min(self.keys_retry_wait * 2, 600.0)
                return False
            self.keys_pending.unlink(missing_ok=True)
            self.keys_retry_at, self.keys_retry_wait = 0.0, 30.0
            return True

    def relay_settings(self):
        """Issue 884: the relays Wizard chats use and whether the account's published lists already name them."""
        current = self.relays if self.fixed_relays else relay_list.load(self.data)
        return {'relays': current, 'defaults': self.fixed_relays or relay_list.defaults(), 'max': relay_list.MAX_RELAYS,
                'customized': relay_list.customized(self.data), 'published': self._synced_relays() == current}

    def change_relays(self, action, url=None):
        """Issue 884: add / remove / reset. wnd starts again at once with the new list; the account's relay lists and
        key package follow on the new set (sync_account_relays, retried by the guard while a relay does not answer)."""
        if self.fixed_relays:
            raise EngineError('relays_fixed', 'This Messenger runs with a fixed relay list', 409)
        with self._writing():  # one change at a time: two at once must not both start from the same list
            try:
                new = relay_list.change(self.data, action, url)
            except relay_list.RelayError as error:
                raise EngineError(error.code, error.message, 400) from None
            if new != self.relays:
                self.relays = new
                self.relays_retry_at, self.relays_retry_wait = 0.0, 30.0
                if self.unlocked and self.daemon is not None and self.daemon.poll() is None:
                    self._restart_daemon()
        threading.Thread(target=self._sync_quietly, name='wnd-relay-sync', daemon=True).start()
        return self.relay_settings()

    def media_settings(self):
        """Issue 886: the Blossom server Wizard-chat photos, voice notes and files are uploaded to (encrypted)."""
        servers = media_servers.load(self.data)
        return {'server': servers[0], 'servers': servers, 'default': media_servers.defaults()[0],
                'customized': media_servers.customized(self.data)}

    def change_media_server(self, action, url=None):
        """Issue 886: set (after a passing check) or reset the owner's media server. New uploads go there at once."""
        try:
            if action == 'reset':
                media_servers.reset(self.data)
            elif action == 'set':
                server = media_servers.normalize(url)
                checked = media_servers.check(server)
                if not checked['ok']:
                    raise EngineError('media_server_failed', 'That server did not pass the test: ' + checked['error'], 400)
                media_servers.save(self.data, server)
            else:
                raise EngineError('invalid_media_server_action', 'Use set or reset', 400)
        except media_servers.MediaServerError as error:
            raise EngineError(error.code, error.message, 400) from None
        return self.media_settings()

    def _set_media_endpoints(self, group, servers):
        self._execute({'Media':{'command':{'SetEndpoints':{'group':group,'urls':list(servers),'locator_kind':'blossom-v1'}}}})

    def media_server_for_existing(self):
        """Issue 886: "Use for existing chats": every Wizard chat where this account may change it (an admin) names the
        owner's media server in its group record, so other members' apps upload there too. The rest keep theirs."""
        with self._writing():
            self._require_ready()
            servers = media_servers.load(self.data)
            try: records = {g.get('group_id'): g for g in self._groups('List').get('groups') or []}
            except (EngineError, AttributeError, TypeError): records = {}
            def named(group):  # the chat's record already names exactly these servers: no new commit needed
                endpoints = ((records.get(group) or {}).get('encrypted_media') or {}).get('default_blob_endpoints')
                return isinstance(endpoints, list) and [str((e or {}).get('base_url') or '').rstrip('/') for e in endpoints] == list(servers)
            moved, kept = 0, 0
            for dm in self.dms()['dms']:
                if dm.get('pending_confirmation') or dm.get('unrecoverable'): continue
                if named(dm['group_id']): moved += 1; continue
                try:
                    self._set_media_endpoints(dm['group_id'], servers); moved += 1
                except EngineError:
                    kept += 1
            return {**self.media_settings(), 'moved': moved, 'kept': kept}

    def _sync_quietly(self):
        try: self.sync_account_relays()
        except Exception: pass

    def _synced_relays(self):
        try: return json.loads(self.relays_synced.read_text())['relays']
        except (OSError, ValueError, KeyError, TypeError): return None

    def daemon_args(self, source=None):
        """wnd's relay arguments. wnd reads the current profile and relay lists (before it replaces them) from ONE
        relay, the first discovery relay unless --relay names one; with that relay down a name or relay-list change
        fails though the others work, so `source` is a relay that answered just now (relays.first_reachable)."""
        return [*(['--relay', source] if source else []), '--discovery-relays', ','.join(self.relays),
                '--default-account-relays', ','.join(self.relays)]

    def sync_account_relays(self, now=None):
        """Issue 884: make the account's nip65 (kind 10002) and inbox (kind 10050) lists name exactly the relays wnd runs
        with, then publish a fresh key package there, so a new chat (both sides) uses the same set. Also brings an
        account made before this list existed onto it once. Retries with a growing wait while relays don't answer."""
        now = time.time() if now is None else now
        if now < self.relays_retry_at or self.status()['state'] != 'ready':
            return False
        with self._writing():
            wanted = list(self.relays)
            if self._synced_relays() == wanted:
                return False
            try:
                if not self._execute('Whoami')['accounts']:
                    return False
                changed = False
                for kind in ('nip65', 'inbox'):
                    have = self._execute({'Relays':{'command':{'List':{'relay_type':kind}}}}).get('relays') or []
                    for url in [r for r in wanted if r not in have]:
                        self._execute({'Relays':{'command':{'Add':{'url':url,'relay_type':kind}}}}); changed = True
                    for url in [r for r in have if r not in wanted]:
                        self._execute({'Relays':{'command':{'Remove':{'url':url,'relay_type':kind}}}}); changed = True
                if changed:
                    self._execute({'Keys':{'command':'Publish'}})
            except EngineError:
                self.relays_retry_at = now + self.relays_retry_wait
                self.relays_retry_wait = min(self.relays_retry_wait * 2, 600.0)
                return False
            self.relays_synced.write_text(json.dumps({'relays': wanted, 'at': int(now)}))
            self.relays_retry_at, self.relays_retry_wait = 0.0, 30.0
            return True

    def _restart_daemon(self):
        """Stop wnd between operations and start it again with the current relays (caller holds _writing)."""
        daemon = self.daemon
        try: self._rpc('Shutdown', timeout=5)
        except EngineError: daemon.terminate()
        try: daemon.wait(timeout=10)
        except subprocess.TimeoutExpired: daemon.kill(); daemon.wait()
        self.daemon = None
        try:
            self._launch()
        except EngineError:
            if self.daemon is not None and self.daemon.poll() is None: self.daemon.kill()
            self.daemon, self.unlocked = None, False
            self._stop_keyring()
            raise

    def status(self):
        ready = self.unlocked and self.daemon is not None and self.daemon.poll() is None
        state = 'ready' if ready else ('locked' if self.marker.exists() else 'setup_required')
        return {'state': state, 'engine': 'marmot', 'mdk_version': '0.12.0', 'mdk_revision': MDK_REV, 'secret_store': 'keychain', 'vault_provider': 'gnome-secret-service', 'requires_unlock_after_restart': True, 'account_configured': self.marker.exists(), 'capabilities': ['encrypted_text', 'invites', 'dm', 'attachments', 'voice_notes'], 'unsupported': ['notifications', 'group_chats', 'key_export']}

    def _require_ready(self):
        if self.status()['state'] != 'ready':
            raise EngineError('vault_locked', 'Unlock the dedicated messaging vault first', 423)

    def _rpc(self, request, timeout=90):
        # No automatic write retry: a timed-out operation may already have published.
        try:
            with socket.socket(socket.AF_UNIX) as stream:
                stream.settimeout(timeout)
                stream.connect(str(self.socket))
                stream.sendall(json.dumps(request, ensure_ascii=False).encode()+b'\n')
                with stream.makefile('rb') as reader:
                    frame = reader.readline(8*1024*1024+1)
            if not frame.endswith(b'\n') or len(frame) > 8*1024*1024:
                raise EngineError('invalid_engine_response', 'Marmot response exceeded the safe frame limit', 502)
            outer = json.loads(frame)
            if outer['code'] != 0:
                # wn prints its JSON error and exits 1: hand it to _execute so a failure() handler can read it
                # (issue 886: an expired blob is "download returned HTTP 404"). Anything else stays an error here.
                if _json_failure(outer.get('stdout')): return outer['stdout']
                raise EngineError('marmot_operation_failed', 'Marmot could not complete this operation', 502)
            return outer['stdout']
        except (OSError, ValueError, KeyError, TypeError):
            raise EngineError('engine_unavailable', 'Marmot is unavailable; inspect status before retrying a send', 503) from None

    def _execute(self, command, *, account=None, import_nsec=None, timeout=90, failure=None):
        cli = {'home':str(self.home), 'socket':None, 'relay':None, 'secret_store':'Keychain', 'keychain_service':self.service, 'account':account, 'json':True, 'command':command}
        request = {'cli':cli}
        if import_nsec is not None:
            request['import_nsec'] = import_nsec
        data = json.loads(self._rpc({'Execute':request}, timeout))
        if not data.get('ok'):
            error = data.get('error') if isinstance(data.get('error'), dict) else {}
            if failure: failure(str(error.get('code') or ''), str(error.get('message') or ''))
            raise EngineError('marmot_operation_failed', 'Marmot could not complete this operation', 502)
        return data['result']

    def _groups(self, command):
        return self._execute({'Groups':{'command':command}})

    def _launch(self):
        self.socket.unlink(missing_ok=True)
        args = ['wnd','--home',str(self.home),'--socket',str(self.socket),'--secret-store','keychain','--keychain-service',self.service,*self.daemon_args(relay_list.first_reachable(self.relays))]
        self.daemon = subprocess.Popen(args, env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(60):
            if self.daemon.poll() is not None:
                raise EngineError('engine_start_failed', 'Marmot daemon could not start', 503)
            if self.socket.exists():
                try:
                    self._rpc('Status', timeout=2)
                    return
                except EngineError:
                    pass
            time.sleep(.1)
        raise EngineError('engine_start_failed', 'Marmot daemon startup timed out', 503)

    def _stop_keyring(self):
        if self.keyring_process is not None and self.keyring_process.poll() is None:
            self.keyring_process.terminate()
            try: self.keyring_process.wait(timeout=5)
            except subprocess.TimeoutExpired: self.keyring_process.kill(); self.keyring_process.wait()
        self.keyring_process = None

    def _unlock(self, password):
        vault_password(password)
        self._stop_keyring()
        try:
            # Own the provider process. A failed first unlock must not leave a
            # background daemon whose login-unlock state poisons later attempts.
            self.keyring_process = subprocess.Popen(['gnome-keyring-daemon','--foreground','--unlock','--components=secrets','--control-directory',str(self.runtime / 'keyring')],stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=self.env)
            assert self.keyring_process.stdin is not None
            self.keyring_process.stdin.write(password.encode())
            self.keyring_process.stdin.close()
            unlocked = False
            for _ in range(30):
                if self.keyring_process.poll() is not None:
                    raise EngineError('vault_unavailable', 'The encrypted messaging vault provider could not start', 503)
                # Query the bus itself first: do not auto-activate a competing
                # provider while our foreground daemon is still starting.
                owner = subprocess.run(['gdbus','call','--session','--dest','org.freedesktop.DBus','--object-path','/org/freedesktop/DBus','--method','org.freedesktop.DBus.GetNameOwner','org.freedesktop.secrets'],env=self.env,capture_output=True,timeout=3)
                if owner.returncode:
                    time.sleep(.1)
                    continue
                # --unlock can succeed at the process level with a wrong password.
                locked = subprocess.run(['gdbus','call','--session','--dest','org.freedesktop.secrets','--object-path','/org/freedesktop/secrets/collection/login','--method','org.freedesktop.DBus.Properties.Get','org.freedesktop.Secret.Collection','Locked'],env=self.env,capture_output=True,text=True,timeout=3)
                if locked.returncode == 0 and locked.stdout.strip() == '(<false>,)':
                    unlocked = True
                    break
                time.sleep(.1)
            if not unlocked:
                raise EngineError('vault_unlock_failed', 'The messaging vault remains locked', 423)
            self._launch()
            self.unlocked = True
        except EngineError:
            self._abort_start()
            raise
        except (OSError, subprocess.TimeoutExpired):
            self._abort_start()
            raise EngineError('vault_unavailable', 'The encrypted messaging vault is unavailable', 503) from None

    def _abort_start(self):
        """Every failed unlock/start leaves neither provider nor daemon running."""
        self.unlocked = False
        if self.daemon is not None and self.daemon.poll() is None:
            self.daemon.terminate()
            try: self.daemon.wait(timeout=10)
            except subprocess.TimeoutExpired: self.daemon.kill(); self.daemon.wait()
        self.daemon = None
        self._stop_keyring()

    @staticmethod
    def _identity(account):
        profile = account.get('profile') or {}
        return {'account_id':account['account_id'], 'npub':account['npub'], 'display_name':profile.get('display_name') or profile.get('name') or '', 'dedicated_messaging_identity':True}

    def identity(self):
        with self._reading():
            self._require_ready()
            accounts = self._execute('Whoami')['accounts']
            if not accounts:
                return {'identity':None}
            if len(accounts) != 1:
                raise EngineError('account_invariant_failed', 'This app supports exactly one dedicated messaging identity', 409)
            identity = self._identity(accounts[0])
            # Issue 885: with the name out of the public profile, the box's own copy is the owner's name.
            if self.profiles.own(): identity['display_name'] = self.profiles.own()
            return {'identity':identity}

    def setup(self, payload):
        return self.setup_with_proof(payload)[0]

    def setup_with_proof(self, payload):
        """Return (result, proved): proved is True only when THIS call's
        passphrase is the one that just unlocked the encrypted provider."""
        with self._writing():
            action = payload.get('action')
            if action == 'lock':
                self.lock()
                return self.status(), False
            if action not in ['unlock','create','import']:
                raise EngineError('invalid_setup_action', 'Use unlock, create, import or lock', 400)
            name=text(payload['display_name'],'display name') if payload.get('display_name') is not None else None
            proved = False
            offline = False
            if not self.unlocked or self.daemon is None or self.daemon.poll() is not None:
                self._unlock(payload.get('vault_password'))
                proved = True
            accounts = self._execute('Whoami')['accounts']
            if action == 'import' and accounts:
                raise EngineError('identity_exists', 'A dedicated messaging identity already exists', 409)
            if action == 'create':
                if len(accounts)>1:
                    raise EngineError('account_invariant_failed', 'Multiple messaging accounts are not supported', 409)
                if accounts:
                    account=accounts[0]
                    # Repair the existing stable KeyPackage slot, not the key.
                    try:
                        self._execute({'Keys':{'command':'Publish'}})
                    except EngineError:
                        offline = True  # issue 288: publish once the relays answer
                else:
                    try:
                        account = self._execute('CreateIdentity')
                    except EngineError:
                        # Issue 288: the identity is made on this Wizard first and then published. With the relays
                        # out of reach the publish fails, but the identity stands: keep it (a second create would
                        # refuse two accounts) and publish its keys once the relays answer.
                        made = self._execute('Whoami')['accounts']
                        if len(made) != 1:
                            raise
                        account = made[0]
                        offline = True
            elif action == 'import':
                secret = payload.get('nsec')
                if not isinstance(secret, str) or not secret.startswith('nsec1') or len(secret) != 63:
                    raise EngineError('invalid_nsec', 'Supply a dedicated messaging nsec; never use your Wizard root key', 400)
                account = self._execute({'Login':{'identity':None,'nsec_stdin':True,'relay':None}},import_nsec=secret)
            else:
                account = accounts[0] if len(accounts) == 1 else None
                if len(accounts) > 1:
                    raise EngineError('account_invariant_failed', 'Multiple messaging accounts are not supported', 409)
                # Issue 288: an address whose first setup broke off offline has no marker yet; its keys may never
                # have reached the relays, so publish them (the stable slot, never a new key).
                offline = account is not None and not self.marker.exists()
            if account is not None:
                identity = self._identity(account)
                temporary = self.marker.with_suffix('.new')
                temporary.write_text(json.dumps(identity))
                temporary.replace(self.marker)
                if offline:
                    self.keys_pending.write_text('1')
                    self.keys_retry_at, self.keys_retry_wait = time.time() + 30.0, 30.0
                if name is not None and self.private_profiles():
                    # Issue 885: the name stays on this box and goes into each Wizard chat (sync_private_profiles).
                    self.profiles.set_own(name)
                    self.marker.write_text(json.dumps(self.identity()['identity']))
                elif name is not None:
                    try:
                        self._execute({'Profile':{'command':{'Update':{'name':None,'display_name':name,'about':None,'picture':None,'nip05':None,'lud16':None}}}})
                    except EngineError:
                        # Offline (issue 288) the name can't be published yet; the address still works.
                        if not offline:
                            raise
                    else:
                        # Persist only public presentation metadata after upstream
                        # publication; any failure leaves the identity intact.
                        if self.profiles.own(): self.profiles.set_own(name)
                        self.marker.write_text(json.dumps(self.identity()['identity']))
            return {**self.status(), **self.identity()}, proved

    def lock(self):
        with self._writing():
            self.unlocked = False
            self._forget_members()
            if self.daemon is not None and self.daemon.poll() is None:
                try: self._rpc('Shutdown', timeout=5)
                except EngineError: self.daemon.terminate()
                try: self.daemon.wait(timeout=10)
                except subprocess.TimeoutExpired: self.daemon.kill(); self.daemon.wait()
            self.daemon = None
            try:
                subprocess.run(['gdbus','call','--session','--dest','org.freedesktop.secrets','--object-path','/org/freedesktop/secrets','--method','org.freedesktop.Secret.Service.Lock',"['/org/freedesktop/secrets/collection/login']"],env=self.env,capture_output=True,timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                pass
            self._stop_keyring()

    def stranded_vault(self):
        """True when a vault provider file exists but no address was ever finished (no identity marker)."""
        keyrings = self.data / 'keyrings'
        return not self.marker.exists() and keyrings.is_dir() and any(keyrings.iterdir())

    def set_aside(self):
        """Issue 667: move an address whose vault key nobody holds out of the way (never delete it), so the box can
        make a new one with a key it keeps. Only web.box_setup calls this, for a first setup that never finished."""
        with self._writing():
            # Lock only a running vault: lock()'s Secret Service call on a closed one makes D-Bus start a second
            # keyring provider, which then holds the bus name and the new vault's unlock fails ("remains locked").
            if self.unlocked or (self.daemon is not None and self.daemon.poll() is None):
                self.lock()
            else:
                self._stop_keyring()
            aside = self.data / ('stranded-setup-%d' % int(time.time()))
            aside.mkdir(mode=0o700)
            for name in ('marmot', 'keyrings', 'identity-public.json', 'keys-pending'):
                path = self.data / name
                if path.exists() or path.is_symlink():
                    os.replace(path, aside / name)
            self.home.mkdir(exist_ok=True, mode=0o700)
            return aside

    def contacts(self):
        self._require_ready()
        with self._db() as db:
            return {'contacts':[{'pubkey':p,'label':l} for p,l in db.execute('SELECT pubkey,label FROM contacts ORDER BY label COLLATE NOCASE,pubkey')]}

    def save_contact(self, payload):
        with self._writing():
            self._require_ready()
            key = public_key(payload.get('pubkey'))
            label = text(payload.get('label'), 'contact label')
            with self._db() as db:
                db.execute('INSERT INTO contacts VALUES (?,?) ON CONFLICT(pubkey) DO UPDATE SET label=excluded.label',(key,label))
            return {'contact':{'pubkey':key,'label':label}, 'publication':'local_only'}

    def delete_contact(self, key):
        with self._writing():
            self._require_ready()
            public_key(key)
            with self._db() as db: db.execute('DELETE FROM contacts WHERE pubkey=?',(key,))
            return {'deleted':True}

    @staticmethod
    def _group(group, members=None):
        return {'group_id':group['group_id'], 'name':group.get('name') or group.get('profile',{}).get('name',''), 'pending_confirmation':group.get('pending_confirmation',False), 'welcomer_account_id':group.get('welcomer_account_id'), 'members':members or []}

    def _peer(self, members):
        return peer_member(members, self.identity()['identity'])

    def _dm_members(self, group):
        """The DM's two members (public fields only). Issue 356: asked once per chat and kept (MEMBERS_TTL, then
        refreshed in the background while the kept answer is served), instead of one daemon call per chat on every
        list, read and send."""
        group_id(group)
        with self._cache_lock:
            hit = self._members.get(group)
        if hit is None:
            return self._load_members(group)
        fresh, members = hit
        if fresh <= time.monotonic():
            self._refresh_later(('members', group), lambda: self._load_members(group))
        if members is None:
            raise EngineError('not_a_dm', 'Only two-member direct messages are supported', 409)
        return copy.deepcopy(members)

    def _load_members(self, group):
        members = self._groups({'Members':{'group_id':group}})['members']
        if len(members) != 2:
            with self._cache_lock:
                self._members[group] = (time.monotonic() + MEMBERS_TTL, None)
            raise EngineError('not_a_dm', 'Only two-member direct messages are supported', 409)
        # Only public identity fields; discard MLS cryptographic metadata. The leaf signature key is public too
        # (issue 887: safety numbers compare it).
        result=[{k:v for k,v in member.items() if k in ['account_id','member_id','npub','display_name','profile','signature_key']} for member in members]
        own=self._own_ids()
        for member in result:
            ids=[member.get(k) for k in ('account_id','member_id','npub') if member.get(k)]
            # Issue 885: the name a member sent inside this chat wins; then the name in the invitation (the other
            # side's only); then a public profile (a peer without the switch).
            name=self.profiles.name(group, ids) or ('' if own.intersection(ids) else self.profiles.inviter(group))
            if name: member['display_name']=name
            elif not member.get('display_name'):
                name=self._public_name(member.get('npub') or member.get('member_id') or member.get('account_id'))
                if name: member['display_name']=name
        # A member still without a name is asked again sooner (its profile may arrive), in the background.
        ttl = MEMBERS_TTL if all(m.get('display_name') for m in result) else MEMBERS_NAMELESS_TTL
        if self.private_profiles():
            for member in result:
                # Issue 885: until a name arrives, the short address (first 8 and last 4 characters).
                if not member.get('display_name') and member.get('npub'): member['display_name']=chat_profile.short_npub(member['npub'])
        with self._cache_lock:
            self._members[group] = (time.monotonic() + ttl, copy.deepcopy(result))
        return result

    def _own_ids(self):
        try: own=json.loads(self.marker.read_text())
        except (OSError, ValueError): return set()
        return {own.get(k) for k in ('account_id','member_id','npub') if isinstance(own, dict) and own.get(k)}

    def private_profiles(self):
        """Issue 885: the owner's name stays out of the public profile and travels inside each Wizard chat."""
        return self.switches.is_on(chat_profile.SWITCH)

    def _learn_invitation(self, group):
        """An invitation's encrypted group description may carry the inviter's name (issue 885)."""
        profile = group.get('profile') if isinstance(group.get('profile'), dict) else {}
        if self.profiles.made_here(group['group_id']): return
        if self.profiles.learn_invite(group['group_id'], profile.get('description') or group.get('description') or ''):
            self._forget_members(group['group_id'])

    def sync_private_profiles(self):
        """Issue 885, run by the guard thread. Switch on: empty the published profile once (keeping the name on the
        box first), then send the owner's name into every Wizard chat that does not have the current one yet. Switch
        off after it was on: publish the name again, as before."""
        if self.status()['state'] != 'ready': return False
        on = self.private_profiles()
        if not on and not self.profiles.cleared(): return False
        with self._writing():
            accounts = self._execute('Whoami')['accounts']
            if len(accounts) != 1: return False
            public = accounts[0].get('profile') or {}
            if not on:
                name = self.profiles.own()
                if name:
                    self._execute({'Profile':{'command':{'Update':{'name':None,'display_name':name,'about':None,'picture':None,'nip05':None,'lud16':None}}}})
                self.profiles.set_cleared(False)
                return True
            if not self.profiles.own(): self.profiles.set_own(public.get('display_name') or public.get('name') or '')
            if not self.profiles.cleared():
                # A fresh address already carries a made-up name ("Young Pony") from wnd; an older one the owner's.
                self.profiles.set_cleared(True, passes=chat_profile.CLEAR_PASSES if any(public.get(k) for k in ('name','display_name','about','picture')) else 0)
            if self.profiles.clear_due():
                # A relay may refuse a publish right after others (rate limits): the empty profile goes out a few
                # times, CLEAR_EVERY apart, so every relay ends up with it.
                self.profiles.clear_done()
                self._execute({'Profile':{'command':{'Update':{'name':'','display_name':'','about':'','picture':'','nip05':None,'lud16':None}}}})
            name = self.profiles.own()
            if not name: return False
            sent = False
            for dm in self.dms()['dms']:
                if dm.get('unrecoverable') or not self.profiles.needs_send(dm['group_id']): continue
                self._execute({'Messages':{'command':{'Send':{'group_flag':dm['group_id'],'reply_to':None,'args':[chat_profile.message_text(name)]}}}})
                self.profiles.sent(dm['group_id'], name)
                sent = True
            return sent

    def sync_agent_disclosure(self):
        """Issue 895, run by the guard thread: tell every Wizard chat which kind of AI reads this side of it, when the
        chat is new here, when that changes, and once a day as a refresh. Encrypted inside the chat only."""
        if not callable(self.agent_read) or self.status()['state'] != 'ready': return False
        sent = False
        for dm in self.dms()['dms']:
            group = dm['group_id']
            if dm.get('unrecoverable'): continue
            current = self.agent_read(group)
            if not current or not self.disclosure.needs_send(group, current): continue
            with self._writing():
                self._execute({'Messages':{'command':{'Send':{'group_flag':group,'reply_to':None,'args':[agent_disclosure.message_text(current)]}}}})
            self.disclosure.sent(group, current)
            sent = True
        return sent

    def agent_read_view(self, group):
        """Issue 895: what a Wizard chat shows. theirs: each other member's declaration (ended grants read as none);
        strictest: the class the header shows; yours: what this box tells the chat."""
        theirs = self.disclosure.theirs(group, self._own_ids())
        yours = self.agent_read(group) if callable(self.agent_read) else self.disclosure.last_sent(group)
        return {'theirs': [dict(found, member=member) for member, found in theirs.items()],
                'strictest': agent_disclosure.strictest(theirs.values()) if theirs else None,
                'yours': yours or agent_disclosure.state()}
    def group_roster(self, group):
        """Issue 887: every member of a Wizard chat (any size), read fresh, with its current leaf signature key and
        public name, plus this account's own public key. Public fields only."""
        group_id(group)
        with self._reading():
            self._require_ready()
            own=(self.identity().get('identity') or {}).get('account_id')
            members=self._groups({'Members':{'group_id':group}})['members']
        roster=[]
        for member in members:
            row={k:member.get(k) for k in ['member_id','npub','signature_key'] if isinstance(member.get(k),str)}
            row['display_name']=self._public_name(member.get('npub') or member.get('member_id')) if member.get('member_id')!=own else ''
            roster.append(row)
        return {'own':own,'members':roster}

    def _public_name(self, key):
        """Best-effort public profile name from upstream's local user directory (cached)."""
        if not isinstance(key,str) or not PUBLIC.fullmatch(key): return ''
        cache=getattr(self,'_names',None)
        if cache is None: cache=self._names={}
        hit=cache.get(key)
        if hit and hit[1]>time.monotonic(): return hit[0]
        name=''
        try:
            found=self._execute({'Users':{'command':{'Show':{'pubkey':key}}}})
            stack=[found]
            while stack and not name:
                item=stack.pop()
                if isinstance(item,dict):
                    for field in ['display_name','name']:
                        value=item.get(field)
                        if isinstance(value,str) and value.strip() and len(value.encode())<=160 and '\x00' not in value:
                            name=value.strip(); break
                    stack.extend(v for v in item.values() if isinstance(v,(dict,list)))
                elif isinstance(item,list): stack.extend(item)
        except EngineError: pass
        cache[key]=(name,time.monotonic()+(300 if name else 30))
        return name

    def dms(self):
        with self._reading():
            self._require_ready()
            self.relay_gap.alive()
            away=self.relay_gap.recently_back()
            result=[]
            for group in self._groups('List')['groups']:
                if any(group.get(k) for k in ['archived','disbanded','pending_confirmation']): continue
                if self.relay_gap.replaced(group['group_id']): continue
                self._learn_invitation(group)
                # Issue 883: a chat this Wizard can no longer read after a long absence stays listed with one plain
                # line and an Ask button (never a silent empty chat); without such a gap it stays hidden as before.
                if group.get('unrecoverable') and not away: continue
                try: members=self._dm_members(group['group_id'])
                except EngineError as e:
                    if e.code=='not_a_dm' or group.get('unrecoverable'): continue
                    raise
                dm=self._group(group,members)
                if group.get('unrecoverable'):
                    peer=self._peer(members)
                    dm.update(unrecoverable=True, notice=away_line(peer.get('display_name') or 'them'))
                elif self.relay_gap.invite_expired(group['group_id']):
                    # Joining a chat sends nothing, so "no answer in 30 days" is all this side can know.
                    dm['invite_expired']=True
                result.append(dm)
            return {'dms':result}

    def create_dm(self, payload):
        with self._writing():
            self._require_ready()
            key=public_key(payload.get('pubkey'))
            own=self.identity()['identity']
            if own is None: raise EngineError('identity_required','Create a dedicated messaging identity first',409)
            if key in [own['account_id'],own['npub']]: raise EngineError('cannot_invite_self','Choose another Marmot identity',400)
            stale=[]
            for existing in self.dms()['dms']:
                if any(key in [member.get('member_id'),member.get('npub')] for member in existing['members']):
                    # Issue 883: an expired invitation or an unreadable chat gets a fresh one, never reused.
                    if existing.get('unrecoverable') or existing.get('invite_expired'): stale.append(existing); continue
                    return {'dm':existing, 'invite_sent':False, 'reused':True}
            name=text(payload.get('name','Direct message'),'conversation name')
            result=self._invite(key,name)
            for old in stale:
                # An unreadable chat leaves the list. An unanswered invitation's chat stays (the person may have joined
                # without writing; nothing in it is ever hidden), it just stops asking to be sent again.
                self.relay_gap.replace(old['group_id'],result['dm']['group_id'],hide=bool(old.get('unrecoverable')))
            return result

    def _invite(self, key, name):
        # Retention stays off: relay expiry is the engine's fixed transport-only window (issue 883), never local pruning.
        # Issue 885: with private profiles the invitation carries the owner's name inside the encrypted welcome.
        about=chat_profile.description(self.profiles.own()) if self.private_profiles() else None
        group=self._groups({'Create':{'name':name,'members':[key],'description':about,'retention':None,'image':None,'image_media_type':None}})
        self.relay_gap.invite_sent(group['group_id'])
        # Issue 886: the new chat's record names the owner's media server instead of MDK's public defaults, so every
        # member's app uploads there. Our own uploads name it on each send anyway, so a failure here changes nothing.
        try: self._set_media_endpoints(group['group_id'], media_servers.load(self.data))
        except EngineError: pass
        if about: self.profiles.made(group['group_id'])
        # DM creation sends an encrypted welcome. Receiving peer must accept.
        return {'dm':self._group(group,self._dm_members(group['group_id'])), 'invite_sent':True}

    def invite_again(self, group):
        """Issue 883: one tap after an invitation expired, or after this Wizard was away too long to read a chat:
        a fresh chat with the same person sends them a new invitation, and replaces the old chat in the list."""
        with self._writing():
            self._require_ready()
            group_id(group)
            dm=next((d for d in self.dms()['dms'] if d['group_id']==group),None)
            if dm is None or not (dm.get('unrecoverable') or dm.get('invite_expired')):
                raise EngineError('not_expired','This chat does not need a new invitation',409)
            peer=self._peer(dm['members'])
            key=peer.get('member_id') or peer.get('npub') or peer.get('account_id')
            if not key: raise EngineError('no_peer','No one to invite in this chat',409)
            return {**self.create_dm({'pubkey':key,'name':dm.get('name') or 'Direct message'}),'replaces':group}

    def invites(self):
        with self._reading():
            self._require_ready()
            result=[]; unsupported=0
            for g in self._groups('Invites')['invites']:
                self._learn_invitation(g)
                # A remote group invitation must not hide valid DM invitations.
                try: invite=self._group(g,self._dm_members(g['group_id']))
                except EngineError as e:
                    if e.code!='not_a_dm': raise
                    unsupported+=1; continue
                # Issue 883: the relays dropped this invitation's chat history after 30 days.
                if self.relay_gap.invite_seen(g['group_id']): invite['expired']=True
                result.append(invite)
            return {'invites':result,'unsupported_invites':unsupported}

    def invite_action(self, group, action):
        with self._writing():
            self._require_ready()
            group_id(group)
            if action not in ['accept','decline']: raise EngineError('invalid_action','Use accept or decline',400)
            if action == 'accept':
                self._dm_members(group)
                if self.relay_gap.invite_seen(group): raise EngineError('invite_expired','This invitation expired. Ask them to invite you again',409)
            self._groups({action.title():{'group_id':group}})
            self.relay_gap.forget_invite(group)
            return {'group_id':group,'action':action,'completed':True}

    def messages(self, group, limit=100, before=None, before_message_id=None):
        with self._reading():
            self._require_ready()
            members = self._dm_members(group)
            names = {member[k]: member.get('display_name') or '' for member in members for k in ('account_id','member_id','npub') if member.get(k)}
            if not isinstance(limit,int) or isinstance(limit,bool) or not 1 <= limit <= 200:
                raise EngineError('invalid_limit','Use a message limit between 1 and 200',400)
            if (before is None) != (before_message_id is None): raise EngineError('invalid_cursor','Supply both before and before_message_id',400)
            if before is not None and (not isinstance(before,int) or before < 0 or not re.fullmatch('[0-9a-f]{64}', before_message_id)):
                raise EngineError('invalid_cursor','Invalid message cursor',400)
            # The materialized timeline folds edits, delete tombstones, reactions and replies into each message.
            command={'Timeline':{'command':{'List':{'group_id':group,'group':None,'before':before,'before_message_id':before_message_id,'after':None,'after_message_id':None,'limit':limit}}}}
            result=self._execute({'Messages':{'command':command}})
            me=result.get('account_id') or ''
            shown=[]
            for m in result['messages']:
                if m.get('kind',9)!=9 or m.get('group_system'): continue
                declared=None if m.get('deleted') else agent_disclosure.read(m.get('plaintext'))
                if declared is not None:
                    # Issue 895: a declaration of which AI reads that side is never a bubble; the newest is kept.
                    if m.get('from') and m.get('direction')!='sent' and m['from'] not in self._own_ids():
                        self.disclosure.learn(group, m['from'], declared, m.get('timeline_at') or m.get('received_at') or 0)
                    continue
                profile=None if m.get('deleted') else chat_profile.read(m.get('plaintext'))
                if profile is None: shown.append(m); continue
                # Issue 885: a profile message is never a bubble; its name is kept for the member who signed it.
                if m.get('from') and self.profiles.learn(group, m['from'], profile['name'], m.get('timeline_at') or m.get('received_at') or 0):
                    self._forget_members(group)
                    names[m['from']]=profile['name']
            rows=[timeline_row(m,me,names) for m in shown]
            raw=result['messages']
            cursor={'before':raw[0]['timeline_at'],'before_message_id':raw[0]['message_id']} if raw and (len(raw)==limit or result.get('has_more_before')) else None
            if any(r['direction']=='received' for r in rows): self.relay_gap.answered(group)
            self.relay_gap.alive()
            # Issue 883: one plain line where this Wizard was away longer than the relays keep messages.
            agent_lines=self.disclosure.notices(group, lambda member: names.get(member) or self.profiles.name(group, [member]))
            return {'messages':rows,'next_cursor':cursor,'notices':self.relay_gap.notices(rows)+self.profiles.notices(group)+agent_lines}

    def _message_target(self, group, payload):
        message_id=payload.get('message_id')
        if not isinstance(message_id,str) or not re.fullmatch('[0-9a-f]{64}',message_id):
            raise EngineError('invalid_message_id','Invalid message identifier',400)
        return message_id

    def edit(self, group, payload):
        with self._writing():
            self._require_ready()
            self._dm_members(group)
            message_id=self._message_target(group,payload)
            body=text(payload.get('text'),'TEXT message',16384)
            result=self._execute({'Messages':{'command':{'Edit':{'group_id':group,'message_id':message_id,'text':[body]}}}})
            return {'group_id':group,'message_id':message_id,'message_ids':result.get('message_ids',[]),'published':result.get('published')}

    def delete(self, group, payload):
        with self._writing():
            self._require_ready()
            self._dm_members(group)
            message_id=self._message_target(group,payload)
            result=self._execute({'Messages':{'command':{'Delete':{'group_id':group,'message_id':message_id}}}})
            return {'group_id':group,'message_id':message_id,'message_ids':result.get('message_ids',[]),'published':result.get('published')}

    def react(self, group, payload):
        with self._writing():
            self._require_ready()
            self._dm_members(group)
            message_id=self._message_target(group,payload)
            if payload.get('remove') is True:
                result=self._execute({'Messages':{'command':{'Unreact':{'group_id':group,'message_id':message_id}}}})
            else:
                emoji=payload.get('emoji')
                if not isinstance(emoji,str) or not emoji.strip() or len(emoji)>32 or any(c in emoji for c in '\r\n\t'):
                    raise EngineError('invalid_input','Choose a reaction',400)
                result=self._execute({'Messages':{'command':{'React':{'group_id':group,'message_id':message_id,'emoji':emoji}}}})
            return {'group_id':group,'message_id':message_id,'message_ids':result.get('message_ids',[]),'published':result.get('published')}

    def retry(self, group, payload):
        with self._writing():
            self._require_ready()
            self._dm_members(group)
            event_id=payload.get('message_id')
            if event_id is not None and (not isinstance(event_id,str) or not re.fullmatch('[0-9a-f]{64}',event_id)):
                raise EngineError('invalid_message_id','Invalid message identifier',400)
            result=self._execute({'Messages':{'command':{'Retry':{'group_id':group,'event_id':event_id}}}})
            return {k:result[k] for k in ['group_id','target_event_id','retry_scope','published','message_ids','maintenance_disposition']}

    # Failures wnd reports before anything is published: the encrypted blob never reached a Blossom
    # server, or the reference was refused locally. Only these release the send intent for a retry.
    MEDIA_PRE_PUBLISH = ('invalid_media_attachment','invalid_encrypted_media','media_reference_stale_epoch',
                         'media_reference_epoch_unsettled','io_error')

    def send_media(self, group, payload):
        """Encrypt each file with the group's MIP-04 media key, upload the ciphertext to the group's
        media server (issue 886) and publish one kind-9 message carrying every imeta tag."""
        with self._writing():
            self._require_ready()
            self._dm_members(group)
            paths=payload.get('paths')
            if not isinstance(paths,list) or not 1 <= len(paths) <= 10 or not all(isinstance(p,str) and os.path.isfile(p) for p in paths):
                raise EngineError('invalid_upload','Attach the file again',400)
            caption=payload.get('text') or None
            if caption is not None: caption=text(caption,'caption',16384)
            request_id=payload.get('request_id')
            if not isinstance(request_id,str) or not re.fullmatch('[a-zA-Z0-9_-]{16,128}',request_id):
                raise EngineError('invalid_request_id','Use a unique 16..128 character client request id',400)
            digest=hashlib.sha256()
            for p in paths:
                with open(p,'rb') as f: digest.update(hashlib.sha256(f.read()).digest())
            digest.update((caption or '').encode()); digest=digest.hexdigest()
            with self._db() as db:
                previous=db.execute('SELECT group_id,body_sha256,state,result_json FROM sends WHERE request_id=?',(request_id,)).fetchone()
                if previous:
                    if previous[0]!=group or previous[1]!=digest:
                        raise EngineError('request_id_conflict','A request id cannot be reused for different message content',409)
                    if previous[2]=='accepted':
                        return {**json.loads(previous[3]),'replayed':True}
                    raise EngineError('send_outcome_unknown','Refresh history before resolving this send; it will not be automatically duplicated',409)
                db.execute('INSERT INTO sends VALUES (?,?,?,\'pending\',NULL)',(request_id,group,digest))
            def release(code, message):
                if code in self.MEDIA_PRE_PUBLISH or (code=='command_failed' and message.startswith('blob store request failed')):
                    with self._db() as db: db.execute('DELETE FROM sends WHERE request_id=? AND state=\'pending\'',(request_id,))
                    raise EngineError('media_upload_failed','The attachment could not be uploaded. Try again.',502)
            # Issue 886: always the owner's media server (default AI Wizards, 30-day lifetime), never the chat's
            # public defaults: an explicit server overrides the group's list for this upload.
            server=media_servers.load(self.data)[0]
            result=self._execute({'Media':{'command':{'Upload':{'group':group,'file_paths':paths,'send':True,'message':caption,'media_type':None,'server':server}}}},
                                 timeout=300,failure=release)
            sent=result.get('sent') or {}
            if not sent.get('message_ids'):
                raise EngineError('send_outcome_unknown','Refresh history before resolving this send; it will not be automatically duplicated',409)
            receipt={'group_id':group,'message_ids':sent['message_ids'],'published':sent.get('published'),'delivery':'published_not_receipt','request_id':request_id,
                     'attachments':[{'sha256':a['media']['plaintext_sha256'],'mime':a['media'].get('media_type') or 'application/octet-stream','filename':a['media'].get('file_name') or ''}
                                    for a in result.get('attachments',[])]}
            with self._db() as db:
                db.execute('UPDATE sends SET state=\'accepted\',result_json=? WHERE request_id=?',(json.dumps(receipt),request_id))
            return receipt

    def media_download(self, group, sha256, output):
        """Fetch one attachment's ciphertext from Blossom and decrypt it with the group key into `output`."""
        with self._reading():
            self._require_ready()
            self._dm_members(group)
            if not isinstance(sha256,str) or not HEX64.fullmatch(sha256):
                raise EngineError('not_found','No media on that message',404)
            def missing(code, message):
                if code=='media_attachment_not_found': raise EngineError('not_found','No media on that message',404)
                # Issue 886: the media server deleted it (AI Wizards keeps blobs 30 days): say so, never retry forever.
                if re.search(r'returned HTTP (404|410)\b',message): raise EngineError('media_expired',EXPIRED_MEDIA,410)
                raise EngineError('upstream_unavailable','Could not load that media. Try again.',503)
            result=self._execute({'Media':{'command':{'Download':{'group':group,'file_hash':sha256,'output':str(output)}}}},timeout=300,failure=missing)
            return {'size':result.get('size_bytes'),'mime':(result.get('media') or {}).get('media_type')}

    def send(self, group, payload):
        with self._writing():
            self._require_ready()
            self._dm_members(group)
            body=text(payload.get('text'),'TEXT message',16384)
            reply_to=payload.get('reply_to')
            if reply_to is not None and (not isinstance(reply_to,str) or not re.fullmatch('[0-9a-f]{64}',reply_to)):
                raise EngineError('invalid_message_id','Invalid reply target',400)
            request_id=payload.get('request_id')
            if request_id is not None:
                if not isinstance(request_id,str) or not re.fullmatch('[a-zA-Z0-9_-]{16,128}',request_id):
                    raise EngineError('invalid_request_id','Use a unique 16..128 character client request id',400)
                digest=hashlib.sha256(body.encode()).hexdigest()
                with self._db() as db:
                    previous=db.execute('SELECT group_id,body_sha256,state,result_json FROM sends WHERE request_id=?',(request_id,)).fetchone()
                    if previous:
                        if previous[0]!=group or previous[1]!=digest:
                            raise EngineError('request_id_conflict','A request id cannot be reused for different message content',409)
                        if previous[2]=='accepted':
                            return {**json.loads(previous[3]),'replayed':True}
                        # Persisted intent with no receipt is ambiguous after a
                        # crash/timeout. Never fresh-encrypt/send the body again.
                        raise EngineError('send_outcome_unknown','Refresh history before resolving this send; it will not be automatically duplicated',409)
                    db.execute('INSERT INTO sends VALUES (?,?,?,\'pending\',NULL)',(request_id,group,digest))
            result=self._execute({'Messages':{'command':{'Send':{'group_flag':group,'reply_to':reply_to,'args':[body]}}}})
            receipt={'group_id':group,'message_ids':result['message_ids'],'published':result['published'],'delivery':'published_not_receipt'}
            if request_id is not None:
                receipt['request_id']=request_id
                with self._db() as db:
                    db.execute('UPDATE sends SET state=\'accepted\',result_json=? WHERE request_id=?',(json.dumps(receipt),request_id))
            return receipt
