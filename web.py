"""Container-owned browser view/session bridge. No host service or root-key access."""
from __future__ import annotations
import hashlib
import gzip
import hmac
import html
from http.cookies import SimpleCookie
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import signal
import threading
import time
from urllib.parse import urlsplit, parse_qs, quote
from typing import cast
from engine import EngineError, MarmotEngine, vault_password
from server import Handler, MessengerServer, app_about
import messenger_addresses
import media_servers
import relays
from unified import UnifiedInbox, Blob, UPLOAD_MAX
from telegram_originals import Stream
from passkey import Passkeys, PasskeyError

# A phone that opened Messenger stays signed in for 30 days (Lock signs out at once).
SESSION_SECONDS=30*24*3600

# GET routes a sandboxed Messenger window loads straight from its <img>/<video>/<audio> (BrowserAuth.media_ticket).
MEDIA_TICKET_ROUTES=re.compile(r'/api/unified/(?:media/[^/]+|picker/media/[^/]+|people/[^/]+/avatar)')

class BrowserAuth:
    def __init__(self,path=None):
        self.lock=threading.Lock(); self.tickets={}; self.sessions={}; self.credential=None
        self.path=Path(path) if path else None; self.login_attempts=[]
        if self.path and self.path.exists():
            data=json.loads(self.path.read_text())
            self.tickets=data.get('tickets',{}) if data.get('version') == 2 else {}; self.sessions=data.get('sessions',{}) if data.get('version') == 2 else {}; self.credential=data.get('credential')
    def _save(self):
        if self.path:
            self.path.parent.mkdir(parents=True,exist_ok=True)
            tmp=self.path.with_suffix('.tmp')
            with tmp.open('w') as f:
                os.chmod(tmp,0o600)
                json.dump({'version':2,'tickets':self.tickets,'sessions':self.sessions,'credential':self.credential},f)
                f.flush(); os.fsync(f.fileno())
            os.replace(tmp,self.path)
    def _clean(self):
        now=time.time()
        self.tickets={k:v for k,v in self.tickets.items() if (v['expires'] if isinstance(v,dict) else v)>now}
        self.sessions={k:v for k,v in self.sessions.items() if v['expires']>now}
    def ticket(self,bootstrap=False):
        with self.lock:
            self._clean()
            if len(self.tickets)>=256: raise EngineError('session_limit','Please try opening Messages again shortly',429)
            token=secrets.token_urlsafe(32)
            self.tickets[hashlib.sha256(token.encode()).hexdigest()]={'expires':time.time()+(7*24*3600 if bootstrap else 300),'bootstrap':bootstrap}
            self._save()
            return token
    def create(self,ticket=None,allow_bootstrap=False,owner_setup=False):
        with self.lock:
            self._clean()
            if ticket is not None:
                if not isinstance(ticket,str) or len(ticket)>128:
                    raise EngineError('invalid_view_ticket','Open Messages from Wizard again',401)
                key=hashlib.sha256(ticket.encode()).hexdigest()
                issued=self.tickets.pop(key,None)
                if issued is None or (isinstance(issued,dict) and issued.get('bootstrap') and not allow_bootstrap):
                    self._save()
                    raise EngineError('invalid_view_ticket','Open Messages from Wizard again',401)
            # A full table drops its oldest sessions instead of refusing a new one: a refusal here locked the
            # owner out (every new browser, private window or lost cookie adds one and they live 30 days).
            while len(self.sessions)>=256:
                del self.sessions[min(self.sessions,key=lambda k:self.sessions[k]['expires'])]
            token=secrets.token_urlsafe(32)
            # owner_setup: first setup on a fresh trusted-Wizard install, proven by the owner edge (no ticket).
            session={'csrf':secrets.token_urlsafe(32),'expires':time.time()+SESSION_SECONDS, 'setup_only': ticket is not None or owner_setup,
                     'owner_enrollment': bool(owner_setup or (ticket is not None and isinstance(issued, dict) and issued.get('bootstrap')))}
            self.sessions[hashlib.sha256(token.encode()).hexdigest()]=session
            self._save()
            return token,session
    def renew(self,token):
        """Slide an in-use session forward, so a Messenger opened at least monthly never signs out."""
        with self.lock:
            if not isinstance(token,str) or len(token)>128: return False
            session=self.sessions.get(hashlib.sha256(token.encode()).hexdigest())
            if session is None or session['expires']-time.time()>SESSION_SECONDS/2: return False
            session['expires']=time.time()+SESSION_SECONDS; self._save(); return True
    def media_ticket(self,session):
        """The session's read-only media ticket (wizard-os issue 133, browser boundary). A Messenger window sandboxed
        by the shell has an opaque origin, so its <img>/<video>/<audio> loads go straight from the window with no
        session cookie. Those addresses carry this ticket instead. It opens only GET of media, picker previews and
        profile pictures (MEDIA_TICKET_ROUTES), and it ends with its session (expiry, Lock)."""
        with self.lock:
            if session.get('setup_only'): return None
            if not session.get('media'):
                session['media']=secrets.token_urlsafe(32); self._save()
            return session['media']
    def media_session(self,ticket):
        with self.lock:
            self._clean()
            if not isinstance(ticket,str) or not 32<=len(ticket)<=128: return None
            found=None
            for session in self.sessions.values():
                media=session.get('media')
                if isinstance(media,str) and hmac.compare_digest(media.encode(),ticket.encode()) and not session.get('setup_only'):
                    found=session
            return found
    def lookup(self,token):
        with self.lock:
            self._clean()
            if not isinstance(token,str) or len(token)>128: return None
            return self.sessions.get(hashlib.sha256(token.encode()).hexdigest())
    @staticmethod
    def _digest(password,salt):
        try: vault_password(password)
        except EngineError: raise EngineError('vault_unlock_failed','That passphrase is not right',401) from None
        return hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1,dklen=32).hex()
    def verify_password(self,password,rate_limit=False):
        with self.lock:
            if rate_limit:
                now=time.monotonic(); self.login_attempts=[t for t in self.login_attempts if now-t<60]
                if len(self.login_attempts)>=6:
                    raise EngineError('login_rate_limited','Please wait a minute before trying again',429)
                self.login_attempts.append(now)
            if not self.credential:
                raise EngineError('initial_setup_required','Open Messages from Wizard to create your address',401)
            digest=self._digest(password,self.credential['salt'])
            if not hmac.compare_digest(digest,self.credential['digest']):
                raise EngineError('vault_unlock_failed','That passphrase is not right',401)
            if rate_limit: self.login_attempts=[]
    def verify_rate(self):
        with self.lock:
            now=time.monotonic(); self.login_attempts=[t for t in self.login_attempts if now-t<60]
            if len(self.login_attempts)>=6:
                raise EngineError('login_rate_limited','Please wait a minute before trying again',429)
            self.login_attempts.append(now)
    def stranded(self):
        """Issue 667: a passphrase record whose setup never finished. Its first setup handed out setup-only sessions
        (they live 30 days) but no browser ever got a full session, which every finished setup gives (the unlock that
        follows the create). Nobody can know that random key, so nobody can ever open that address."""
        with self.lock:
            self._clean()
            live=list(self.sessions.values())
            return bool(self.credential) and any(s.get('setup_only') and s.get('owner_enrollment') for s in live) \
                and not any(not s.get('setup_only') for s in live)
    def opened(self):
        """Has any browser a live full (owner) session? (Boxes set up before the box-claimed marker existed.)"""
        with self.lock:
            self._clean()
            return any(not s.get('setup_only') for s in self.sessions.values())
    def forget_everything(self):
        with self.lock:
            self.credential=None; self.sessions={}; self.tickets={}; self.login_attempts=[]; self._save()
    def remember_password(self,password):
        with self.lock:
            if self.credential: return
            salt=secrets.token_hex(16)
            self.credential={'salt':salt,'digest':self._digest(password,salt)}
            self._save()

# Machine keys are untrusted agent capabilities, never owner browser authority.
from drafts import Drafts
from switches import SwitchStore, UnknownSwitch

def gateway_origins(origins):
    """The box's Wizard origins (MESSENGER_ALLOWED_ORIGINS) in a form safe for a CSP source list and app.js.
    A plain function over the server's `origins`: the owner Unix hop (owner_unix.OwnerUnixServer) copies the
    ViewServer's attributes, not its methods, and serves this same page."""
    return sorted(o for o in origins or () if re.fullmatch(r'https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?', o))


# Issue 482: the page's own scripts and styles. index.html names each with a ?v=<content hash> key, so a phone keeps
# them for a year (immutable) and a release (new bytes, new key) is picked up on the next open; index.html itself is
# revalidated every open (no-cache + ETag). Text is sent gzip-encoded when the browser accepts it, compressed once
# per file version. A module-level cache: the owner Unix hop copies the ViewServer's attributes, not its methods.
STATIC_FILES={'/':'index.html','/index.html':'index.html','/app.css':'app.css','/app.js':'app.js','/boot-early.js':'boot-early.js','/unified.js':'unified.js','/unified.css':'unified.css','/qr.js':'qr.js','/jsqr.js':'jsqr.js','/connectors.js':'connectors.js','/wizard-try-features.js':'wizard-try-features.js','/offline-kit.js':'offline-kit.js','/offline-sw.js':'offline-sw.js','/favicon.svg':'favicon.svg','/icon.png':'icon.png','/icon-192.png':'icon-192.png','/api/spec':'../API-contract.json'}
# Issue 966: the listing's sample pictures (its words come with /api/view/about).
LISTING_FILE=re.compile(r'/listing/([a-z0-9-]+\.png)')
def static_name(path):
    """The file under static/ a page path serves, or None."""
    listed=LISTING_FILE.fullmatch(path)
    return '../listing/'+listed.group(1) if listed else STATIC_FILES.get(path)
IMMUTABLE='public, max-age=31536000, immutable'
_STATIC_CACHE={}
_STATIC_LOCK=threading.Lock()

def static_asset(source):
    """(bytes, gzip bytes or None, version key) for a static file, read and compressed once per file version."""
    st=source.stat()
    key=str(source)
    stamp=(st.st_mtime_ns,st.st_size)
    with _STATIC_LOCK:
        hit=_STATIC_CACHE.get(key)
        if hit and hit[0]==stamp: return hit[1]
    body=source.read_bytes()
    packed=gzip.compress(body,6,mtime=0) if compressible(source.name) else None
    if packed is not None and len(packed)>=len(body): packed=None
    asset=(body,packed,hashlib.sha256(body).hexdigest()[:16])
    with _STATIC_LOCK: _STATIC_CACHE[key]=(stamp,asset)
    return asset

def compressible(name):
    return name.rsplit('.',1)[-1].lower() in ('html','js','css','svg','json')

def accepts_gzip(header):
    """True when an Accept-Encoding header allows gzip (q=0 refuses it)."""
    for part in (header or '').split(','):
        token,_,params=part.strip().partition(';')
        if token.strip().lower() in ('gzip','x-gzip','*'):
            q=re.search(r'q\s*=\s*([0-9.]+)',params)
            try: return not q or float(q.group(1))>0
            except ValueError: return False
    return False

def versioned_page(body,root):
    """index.html with every local script/style/icon reference carrying its content key (?v=...)."""
    local=set(STATIC_FILES.values())
    def tag(m):
        name=m.group(2).decode()
        if name not in local or name=='index.html': return m.group(0)
        try: version=static_asset(root/name)[2]
        except OSError: return m.group(0)
        return m.group(1)+m.group(2)+b'?v='+version.encode()+m.group(3)
    return re.sub(rb'((?:src|href)=")([A-Za-z0-9._-]+)(")',tag,body)


# Issue 912: Messenger's offline shell, the shared wizard-ux WizOffline worker (static/offline-sw.js, vendored byte for
# byte). The page files it keeps are listed here and its version is their content keys, worked out when served, so a
# release (new bytes) installs a new shell and no generated file has to follow every edit. Release-stamped files
# (?v=<key>, issue 482) still come from the browser's own cache; only with no connection does the worker answer.
OFFLINE_SHELL=['index.html','app.css','app.js','boot-early.js','unified.js','unified.css','qr.js','connectors.js',
               'wizard-try-features.js','offline-kit.js','offline-sw.js']
# The Wizard's shared app client and the shell files Messenger loads from it: network first, the last copy kept for
# when there is no connection (the worker's data rule). Not part of the install, so a Messenger opened on its raw port
# (no /wizard-os-home/ there) still gets its offline shell.
OFFLINE_SHARED=['/wizard-os-home/core/'+name for name in ('app-capture.js','app-client.js','app-identity.js',
                'browser-boundary-client.js','composer-input.js','attach-chip.css','attach-chip.js','context-menu.css',
                'context-menu.js','chat-topic-emojis.js','chat-topic-emojis-data.js')]+\
               ['/wizard-os-home/kit/wizard-ui.css','/wizard-os-home/kit/wizard-tokens.css']

def offline_worker(root,push=False):
    """The service worker script (sw.js) for the files under root, or None when a shell file is missing. push: the box
    runs the opt-in push notifications, whose handlers this worker then carries (one worker owns the app's scope)."""
    keys=[]
    for name in OFFLINE_SHELL:
        try: keys.append(name+'='+static_asset(root/name)[2])
        except OSError: return None
    config={'prefix':'messenger-','version':hashlib.sha256('\n'.join(keys).encode()).hexdigest()[:20],
            'shell':['./',*OFFLINE_SHELL],'data':OFFLINE_SHARED,'assets':[],'onlineOnly':[],
            'stamped':{'param':'v','pattern':'^[0-9a-f]{16}$','copies':[]}}
    return ('/* Messenger offline shell (issue 912). Never reloads or navigates a client. */\nself.WIZ_OFFLINE_CONFIG = '
            +json.dumps(config,sort_keys=True)+';\nimportScripts("./offline-sw.js");\n'
            +('importScripts("./push-service-worker.js");\n' if push else '')).encode()


def first_setup_needs_link(service):
    """True where only a setup link may start the first setup: a box whose operator provisions owner enrollment
    links (MESSENGER_PROVISION_OWNER_ENROLLMENT=1, or one is waiting), or a remote-authority box. Everywhere else a
    fresh install opens straight into creating the address (issue 214), also without the platform owner proof."""
    if os.environ.get('MESSENGER_PROVISION_OWNER_ENROLLMENT') == '1': return True
    if getattr(service,'remote_required',False) or getattr(service.remote_authority,'endpoint',None): return True
    return service.auth.path is not None and (service.auth.path.parent/'owner-enrollment.json').exists()


def box_mode(service):
    """Issue 667: a Wizard without the platform owner proof and without setup links (the App Manager default, every
    new Mac): Tailscale is the only sign-in, so Messenger's vault key is made and kept by the box (BoxKey)."""
    box=getattr(service,'box_key',None)
    return box is not None and box.path is not None and not service.trusted_owner.enabled and not first_setup_needs_link(service)


def box_locked(service):
    """Issue 669: the owner put a passphrase on the box-kept key. Such a Messenger opens the way it did before
    issue 667: nothing on the box unlocks it, every new device and every restart asks."""
    return box_mode(service) and service.box_key.locked()


def box_setup(service):
    """Issue 667 (fresh Mac): the box makes its own Messenger address, with no browser and no human. True when the box
    keeps the key of a finished address; False where an owner chose a passphrase before (kept unchanged).

    The key is written to the box BEFORE the vault is made with it, in one server step under setup_lock. Before, the
    view made the key and sent it in two requests (create, then unlock asking the box to keep it); any break between
    them (the view cancels its work when the window hides or opens again, a reload, a restart) left an address whose
    key nobody held: trusted-owner said disabled, the session stayed setup-only, and the Inbox said "Finish setup or
    unlock with your passphrase first" for good. Such a stranded first setup is set aside (kept, never deleted) and
    made again here; an address any browser ever opened is never touched."""
    if not box_mode(service): return False
    box,auth,engine=service.box_key,service.auth,service.engine
    if auth.credential and box.exists(): return True
    with service.setup_lock:
        if auth.credential and not box.exists():
            if not auth.stranded(): return False
            if not hasattr(engine,'set_aside'): return False
            engine.set_aside(); auth.forget_everything(); box.forget_claim()
        if auth.credential: return True
        if not box.exists():
            if engine.status().get('account_configured',False): return False   # not made by this box: never ours to key
            stranded=getattr(engine,'stranded_vault',None)
            if stranded is not None and stranded():
                engine.set_aside()
            box.remember(secrets.token_urlsafe(32))
        password=box.password()
        result,proved=engine.setup_with_proof({'action':'create','vault_password':password})
        if proved or engine.status().get('state')=='ready':
            auth.remember_password(password)
        return bool(auth.credential)


class ViewServer(MessengerServer):
    def __init__(self,address,engine,token,origins):
        super().__init__(address,engine,token,origins)
        engine=self.engine
        data=getattr(engine,'data',None)
        from remote_authority import RemoteAuthority, CachedDirectory
        self.remote_authority=RemoteAuthority.from_environment()
        self.remote_required=os.environ.get('MESSENGER_REMOTE_REQUIRED') == '1'
        if self.remote_required and not data:
            raise ValueError('remote-required needs persistent credential-free data')
        self.auth=BrowserAuth(Path(data)/'browser-auth.json' if data else None)
        from trusted_owner import TrustedOwner, BoxKey
        self.trusted_owner=TrustedOwner.from_environment(data)
        self.box_key=BoxKey(data)
        if self.trusted_owner.enabled and any(hmac.compare_digest(key,token.encode()) for key in (self.trusted_owner.proof_key,self.trusted_owner.wrap_key)):
            raise ValueError('Trusted owner keys must not reuse the machine API token')
        if self.trusted_owner.enabled and (self.remote_required or self.remote_authority.endpoint):
            raise ValueError('Trusted Wizard owner access is incompatible with remote authority')
        self.passkeys=Passkeys(Path(data)/'passkeys.json' if data else None)
        self.drafts=Drafts(data)
        self.switches=SwitchStore(Path(data)/'switches.json' if data else None)
        self.call_door=None
        self.call_cloudflare=None
        if data:
            # Issue 445: the calls switch starts and stops LiveKit and its token service (their marker file).
            import calls
            calls.sync(data)
            # The call door (call_door.py): Element Call and the call-scoped passes to Synapse and LiveKit. It answers
            # only while the switch is on; the owner reaches it at <app path>call/, guests on its own listener.
            import call_door
            self.call_door=call_door.Door(data)
            # The guests' public door in the owner's own Cloudflare account (call_cloudflare.py): made while the
            # switch is on, removed from the account when it goes off.
            import call_cloudflare
            door=self.call_door
            self.call_cloudflare=call_cloudflare.Cloudflare(data,idle=lambda: not door.busy())
            def calls_changed(on, data=data, keeper=self.call_cloudflare):
                calls.set_running(data,on)
                keeper.kick()
            self.switches.changed[calls.SWITCH]=calls_changed
            # Issue 563: the lean-backups switch marks the rebuildable caches so the App Manager's backups leave them out.
            import lean_backups
            lean_backups.sync(data)
            self.switches.changed[lean_backups.SWITCH]=lambda on, data=data: lean_backups.apply(data,on)
        from private_unread import PrivateUnread
        self.private_unread=PrivateUnread(Path(data)/'private-seen.json' if data else None)
        # One transaction for provider proof, engine transition and verifier issuance.
        self.setup_lock=threading.Lock()
        self.public_path=os.environ.get('MESSENGER_PUBLIC_PATH','/')
        if not re.fullmatch(r'/(?:[a-zA-Z0-9_-]+/)*',self.public_path):
            raise ValueError('MESSENGER_PUBLIC_PATH must be an app path ending in /')
        self.cookie_secure=os.environ.get('MESSENGER_COOKIE_SECURE','1')!='0'
        self.static_root=Path(__file__).parent/'static'
        if self.remote_required:
            self.RequestHandlerClass=ViewHandler
            self.unified=CachedDirectory(data)
        elif os.environ.get('CONNECTORS_ENABLED') == '1':
            from connector_inbox import ConnectorInbox
            from connector_web import ConnectorViewHandler
            self.RequestHandlerClass = ConnectorViewHandler
            from connector_sender import LocalOwnerSender
            # Normal app only. Parent must authorize actor BEFORE this callback.
            # remote_required above takes precedence; never inject in strong mode.
            sender = LocalOwnerSender(matrix=os.environ.get('MATRIX_URL', 'http://matrix:8008')) if os.environ.get('MESSENGER_CONNECTOR_SENDER_MODE') == 'local-owner' else None
            self.unified = ConnectorInbox(data, engine, sender=sender) if data and os.environ.get('UNIFIED_ENABLED') == '1' else None
        else:
            self.RequestHandlerClass=ViewHandler
            self.unified = UnifiedInbox(data, engine) if data and os.environ.get('UNIFIED_ENABLED') == '1' else None
        self.push = None
        if os.environ.get('MESSENGER_PUSH_ENABLED') == '1':
            from push_notifications.runtime import PushRuntime
            self.push = PushRuntime(data, self.unified, self.public_path)
            self.push.start()
        if self.unified:
            if getattr(self.unified, 'store', None) is not None:
                self.unified.store.draft_people = self.drafts.waiting_people
                self.unified.drafts_forget = self.drafts.forget_people
            if self.call_door: self.unified.admin_token = self.call_door.bot  # issue 967
            # Issue 566: Draft a reply's box wake (app_wake.py) reads the owner's current agent levels at every wake.
            self.unified.wake_levels = self.wake_levels
            self.unified.start()
        # Issue 895: the engine tells each Wizard chat which kind of AI reads this side (agent_disclosure.py).
        if hasattr(engine, 'disclosure'):
            engine.agent_read = self.agent_read

    def wake_levels(self):
        """Agent id (as the MCP caller sees it) -> the level the owner picked for it now."""
        levels = {'wizard-' + r['id']: r['level'] for r in self.wizard_agents.list()}
        levels.update({r['id']: r['level'] for r in self.agent_keys.list()})
        # Issue 706: the Wizard app key is the box's own agent calling through the gateway without a per-agent header.
        levels['app-key'] = self.agent_access.effective_mode()
        return levels

    def agent_read(self, group):
        """Issue 895: this box's declaration for one Wizard chat (docs/agent-disclosure.md): every agent the owner
        let read Messenger (Wizard agents with the provider their gateway declared, agent keys, the app key and its
        expiry), else Messenger's own Tinfoil feature for that chat (a Catch me up grant)."""
        import agent_disclosure
        agents = [{'level': r['level'], 'provider': r.get('provider')} for r in self.wizard_agents.list()]
        agents += [{'level': r['level']} for r in self.agent_keys.list()]
        agents.append({'level': self.agent_access.effective_mode(), 'until': self.agent_access.until})
        tinfoil = None
        inbox = getattr(self, 'unified', None)
        if inbox is not None and hasattr(inbox, 'tinfoil_chat'):
            try: tinfoil = inbox.tinfoil_chat(group)
            except Exception: tinfoil = None
        return agent_disclosure.own_state(agents, tinfoil)

    def server_close(self):
        if getattr(self, 'push', None):
            self.push.close()
        if getattr(self, 'unified', None):
            self.unified.close()
        super().server_close()

def chat_accounts(profiles):
    """[(network, login)] from the bridges' /whoami -> [{network, label, name}]: names only, connected ones only,
    never ids, phone numbers beyond what the account is called, or tokens (issue 342)."""
    from connectors import PROVIDERS
    out, seen = [], set()
    for network, login in profiles or []:
        if not isinstance(login, dict) or network not in PROVIDERS:
            continue
        state = login.get('state')
        state = state.get('state_event') if isinstance(state, dict) else login.get('state_event', state)
        if state not in (None, 'CONNECTED'):
            continue
        prof = login.get('profile') if isinstance(login.get('profile'), dict) else {}
        name = next((v.strip() for v in (prof.get('name'), login.get('name')) if isinstance(v, str) and v.strip()), '')
        name = ' '.join(name.split())[:80]
        key = (network, name)
        if key in seen:
            continue
        seen.add(key)
        out.append({'network': network, 'label': PROVIDERS[network].label, 'name': name})
    return out


# Wizard Social's Connect screen (wizard-social issue 11) says "Found you as @handle" from these: the owner's own public
# username on the networks Social reads, as the bridge's /whoami reports it.
OWN_ACCOUNTS = {'twitter': ('x', re.compile(r'[A-Za-z0-9_]{1,15}')), 'instagram': ('instagram', re.compile(r'[A-Za-z0-9_.]{1,30}'))}


def own_accounts(profiles):
    """[(network, login)] -> [{network, username}]: connected logins on X and Instagram only. Never ids, names, phone
    numbers, chats or tokens."""
    out, seen = [], set()
    for network, login in profiles or []:
        if not isinstance(login, dict) or network not in OWN_ACCOUNTS:
            continue
        state = login.get('state')
        state = state.get('state_event') if isinstance(state, dict) else login.get('state_event', state)
        if state not in (None, 'CONNECTED'):
            continue
        prof = login.get('profile') if isinstance(login.get('profile'), dict) else {}
        name, pattern = OWN_ACCOUNTS[network]
        user = prof.get('username').strip().lstrip('@') if isinstance(prof.get('username'), str) else ''
        if pattern.fullmatch(user) and (name, user.lower()) not in seen:
            seen.add((name, user.lower()))
            out.append({'network': name, 'username': user})
    return out


def agent_levels_listing(agents, accounts):
    """The answer of /api/agent-levels: Messenger's own rows, exactly as Settings > Agents shows them."""
    from wizard_agents import LEVELS, LABELS
    from agent_keys import RECOMMENDED
    return {'app': 'messenger', 'accounts': accounts,
            'agents': [{'id': a['id'], 'label': a['label'], 'main': bool(a.get('main')), 'level': a['level'],
                        'level_label': LABELS[a['level']]} for a in agents],
            'levels': [{'id': l, 'label': LABELS[l], 'recommended': l == RECOMMENDED} for l in LEVELS]}


# Issue 484: the first open's reads, in the order the view asks for them (static/app.js boot and snapshot, then
# unified.js loadLists). A step that only ever runs nested inside /api/view/boot.
BOOT_STEPS=('/api/view/trusted-owner','/api/view/session','/api/status','/api/identity','/api/unified/people','/api/unified/groups')
def boot_continues(step,status,data):
    """Whether the view would ask for the next step after this answer (app.js boot / snapshot)."""
    result=data.get('result') if isinstance(data,dict) and data.get('ok') is True else None
    if step=='/api/view/trusted-owner':
        return status<500 or status==501  # a refused or missing owner proof still asks for a session; a restart does not
    if status!=200 or not isinstance(result,dict): return False
    if step=='/api/view/session':
        return result.get('authenticated') is True and isinstance(result.get('csrf_token'),str) and bool(result['csrf_token'])
    if step=='/api/status': return result.get('state')=='ready'
    if step=='/api/identity': return bool(result.get('identity'))
    return True


def download_disposition(blob):
    raw=blob.filename or 'file'
    ext=re.sub(r'[^A-Za-z0-9.]','',os.path.splitext(raw)[1])[:12]
    stem=re.sub(r'[^A-Za-z0-9._-]','_',os.path.splitext(raw)[0])[:80-len(ext)] or 'file'
    safe=stem+ext  # a long name never loses its extension (a cut .pdf is saved as .bin)
    disposition=('inline' if blob.inline else 'attachment')+'; filename="'+safe+'"'
    if safe!=raw: disposition+="; filename*=UTF-8''"+quote(raw[:160],safe='')
    return disposition

class ViewHandler(Handler):
    @property
    def service(self) -> ViewServer:
        return cast(ViewServer,self.server)
    def _call_door(self):
        """Issue 445 (switch calls): the owner's way into a call, Element Call at <app path>call/ (call_door.py).
        Only a call's owner key opens it here, and only the owner's own session gets that key (/api/view/calls)."""
        if not self.path.startswith('/call/') or getattr(self.service,'call_door',None) is None: return False
        import call_door
        self.pending_cookie=None
        try: call_door.serve(self,self.service.call_door,self.service.public_path+'call',True,self.path[len('/call'):])
        except (BrokenPipeError,ConnectionResetError): pass
        return True
    def _handle(self,method):
        if self._call_door(): return
        return super()._handle(method)
    def _origin(self,required=False):
        origin=self.headers.get('Origin')
        if (required and origin is None) or (origin is not None and not self._origin_allowed(origin)) or self.headers.get('Sec-Fetch-Site')=='cross-site':
            raise EngineError('origin_forbidden','This browser origin is not allowed',403)
    def _session_result(self,session,**extra):
        result={'authenticated':True,'csrf_token':session['csrf'],**extra}
        ticket=self.service.auth.media_ticket(session)
        if ticket: result['media_ticket']=ticket
        return 200,{'ok':True,'result':result}
    def _media_ticket(self):
        """True for a GET of a media address that carries a live session's media ticket (?t=, see
        BrowserAuth.media_ticket). Such a load comes from the sandboxed window: cross-site, no cookie, no Origin.
        A real other site's Origin is still refused, and nothing but MEDIA_TICKET_ROUTES ever takes a ticket."""
        if self.command!='GET' or self.headers.get('Authorization'): return False
        parts=urlsplit(self.path)
        if not MEDIA_TICKET_ROUTES.fullmatch(parts.path): return False
        ticket=(parse_qs(parts.query).get('t') or [''])[-1]
        if not ticket: return False
        origin=self.headers.get('Origin')
        if origin is not None and origin!='null' and not self._origin_allowed(origin): return False
        return self.service.auth.media_session(ticket) is not None
    def _session_token(self):
        # Issue 484: inside one boot answer, a session the session step just opened is the one the later steps use.
        if getattr(self,'_boot_token',None): return self._boot_token
        try:
            cookies=SimpleCookie(); cookies.load(self.headers.get('Cookie',''))
            return cookies['wizard_messenger_session'].value
        except (KeyError,ValueError): return None
    def _session(self):
        token=self._session_token()
        return None if token is None else self.service.auth.lookup(token)
    def _trusted_owner(self):
        # Verify once per HTTP request, never per TCP connection.
        if not getattr(self, '_trusted_owner_verified', False):
            self.service.trusted_owner.require(self)
            self._trusted_owner_verified=True
    def _box_setup_now(self):
        """box_setup for a request: a vault that can't be made right now (keyring starting, disk) is a restart-like
        wait for the view (it keeps \"Opening\" and retries), never a passphrase box."""
        try: return box_setup(self.service)
        except EngineError as e:
            raise EngineError('box_setting_up','Messages is getting ready on this Wizard',503) from None
    def _front_door(self):
        """Issue 667: True when this request is the owner coming in through Wizard's front door (front_door.py)."""
        import front_door
        return bool(front_door.owner(self.client_address[0] if self.client_address else '', self.headers))
    def _box_setup_door(self):
        """Issue 667: who may make a brand-new Messenger whose key the box keeps. The owner at Wizard's front door, and
        also the box's own side of the port with no tailnet identity: that is the Mac window before its Tailscale
        sign-in (try-wizard wizard-local-routes app_location strips identity headers until Serve has a row). Before
        the first address exists Stable already gives any caller the setup-only session (issue 214), so this hands
        out nothing new; containers on Messenger's networks (other apps, bridges) still only get the passphrase setup."""
        import front_door
        if self.headers.get('Authorization'): return False
        return self._front_door() or front_door.host_side(self.client_address[0] if self.client_address else '')
    def _typed_unlock(self,typed):
        """Issue 669: on a passphrase-locked box the owner types the passphrase, never the kept key; it unwraps the key
        (rate limited like a passphrase). Elsewhere what was typed is the vault's own passphrase. Under setup_lock."""
        if self.headers.get('Authorization') or not box_locked(self.service): return typed
        self.service.auth.verify_rate()
        return self.service.box_key.open_with(typed)
    def _relays(self,method):
        """Issue 884: Settings › Wizard chats › Relays. GET lists the relays with a live NIP-11 reachable/unreachable;
        POST {action: add|remove|reset, url} changes them (wnd restarts with the new list). Owner browser sessions only."""
        if self.headers.get('Authorization'):
            raise EngineError('owner_only','Owner browser access is required',403)
        self._authorize()
        engine=self.service.engine
        if not hasattr(engine,'relay_settings'): raise EngineError('not_found','No such view route',404)
        if method=='POST':
            body=self._body(); result=engine.change_relays(body.get('action'),body.get('url'))
        elif method=='GET': result=engine.relay_settings()
        else: raise EngineError('not_found','No such view route',404)
        result['status']=relays.probe_all(result['relays'])
        return 200,{'ok':True,'result':result}
    def _media_server(self,method):
        """Issue 886: Settings › Wizard chats › Media server. GET says where Wizard-chat media is uploaded; POST
        {action: test|set|reset|existing, url} tests a Blossom server, uses it (only after it passes), goes back to
        AI Wizards, or names the current one in every existing chat this account administers. Owner browser only."""
        if self.headers.get('Authorization'):
            raise EngineError('owner_only','Owner browser access is required',403)
        self._authorize()
        engine=self.service.engine
        if not hasattr(engine,'media_settings'): raise EngineError('not_found','No such view route',404)
        if method=='GET': return 200,{'ok':True,'result':engine.media_settings()}
        if method!='POST': raise EngineError('not_found','No such view route',404)
        body=self._body(); action=body.get('action')
        if action=='test':
            try: return 200,{'ok':True,'result':{**engine.media_settings(),'test':media_servers.check(body.get('url'))}}
            except media_servers.MediaServerError as error: raise EngineError(error.code,error.message,400) from None
        if action=='existing': return 200,{'ok':True,'result':engine.media_server_for_existing()}
        return 200,{'ok':True,'result':engine.change_media_server(action,body.get('url'))}
    def _passphrase_lock(self,method):
        """Issue 669: the owner's optional passphrase on a box-kept Messenger.
        GET says whether it can be offered and is on; POST {action: on|off, passphrase} sets or removes it. Owner
        browser sessions only (never an agent key)."""
        if self.headers.get('Authorization'):
            raise EngineError('owner_only','Owner browser access is required',403)
        self._authorize()
        box=self.service.box_key
        if method=='GET':
            return 200,{'ok':True,'result':self._passphrase_lock_state()}
        if method!='POST': raise EngineError('not_found','No such view route',404)
        body=self._body(); action=body.get('action'); passphrase=body.get('passphrase')
        if action=='change': return self._passphrase_change(passphrase,body.get('new_passphrase'))
        if not box_mode(self.service) or not box.exists():
            raise EngineError('passphrase_lock_unavailable','Messages already uses its own passphrase on this Wizard',409)
        with self.service.setup_lock:
            if action=='on':
                if box.locked(): raise EngineError('passphrase_lock_on','Messages already has a passphrase',409)
                kept=box.password()
                self.service.auth.verify_password(kept)
                box.lock_with(passphrase)
            elif action=='off':
                self.service.auth.verify_rate()
                box.unlock_with(passphrase)
            else: raise EngineError('invalid_input','Say on or off',400)
        return 200,{'ok':True,'result':self._passphrase_lock_state()}
    def _passphrase_lock_state(self):
        box=self.service.box_key; on=box_locked(self.service)
        result={'on':on,'available':on or (box_mode(self.service) and box.exists())}
        change=self._passphrase_change_kind()   # issue 1680: only with the change-passphrase switch on
        if change: result.update(on=True,available=True,change=True,kind=change)
        return result
    def _passphrase_change_kind(self):
        """Issue 1680 (switch change-passphrase): which passphrase the owner can change here, or None.
        'lock': the box-kept key wrapped with the owner's passphrase (issue 669). 'vault': a Messenger set up before
        the box kept its key, opened with the passphrase the owner chose at setup (the vault's own key)."""
        switches=getattr(self.service,'switches',None)
        if not (switches and switches.is_on('change-passphrase')) or not box_mode(self.service): return None
        if box_locked(self.service): return 'lock'
        if not self.service.box_key.exists() and self.service.auth.credential and not self.service.auth.stranded(): return 'vault'
        return None
    def _passphrase_change(self,current,new):
        """Issue 1680: change the owner's passphrase. The vault key (and with it the address and every chat) never
        changes: the box keeps it wrapped with the new passphrase only (as Passphrase lock does), so after a restart,
        a Lock and on a new device the new passphrase opens Messages and the old one is refused."""
        box=self.service.box_key
        if not isinstance(new,str) or len(new)<16:
            raise EngineError('invalid_vault_password','Needs at least 16 characters.',400)
        vault_password(new)
        if not isinstance(current,str) or not current:
            raise EngineError('vault_unlock_failed','That passphrase is not right',401)
        with self.service.setup_lock:
            kind=self._passphrase_change_kind()
            if kind is None:
                raise EngineError('passphrase_change_unavailable','Messages can\'t change its passphrase on this Wizard',409)
            self.service.auth.verify_rate()
            if kind=='lock': key=box.open_with(current)
            else:
                self.service.auth.verify_password(current); key=current
            box.wrap_with(key,new)
            # Fingerprint unlock keeps a copy of the old passphrase sealed on the phone: drop it, so the next
            # fingerprint unlock asks for the new passphrase once and seals that instead.
            keys=self.service.passkeys
            for k in [k['id'] for k in keys.keys if k.get('wrap')]: keys.set_wrap(k,None)
            return 200,{'ok':True,'result':self._passphrase_lock_state()}
    def _box_unlock(self):
        """Open the vault from the box-kept key (after a restart). Call under setup_lock."""
        password=self.service.box_key.password()
        if password is None:
            raise EngineError('remembered_unlock_unavailable','Messages could not read its key on this Wizard.',401)
        self.service.auth.verify_password(password)
        if self.service.engine.status().get('state')!='ready':
            self.service.engine.setup({'action':'unlock','vault_password':password})
    def _authorize(self):
        if urlsplit(self.path).path=='/mcp' and self.command=='POST':
            # Without a key /mcp offers only status/identity. The Wizard gateway authenticates with its per-app key
            # and names the calling agent (wizard_agents.py); a bare call is never trusted, because the app port is
            # also reachable from the tailnet.
            self._origin()
            return
        if self.headers.get('Authorization'):
            return super()._authorize()
        # A ticketed photo/video/avatar load from Wizard's sandboxed window (wizard-os issue 133) comes cross-site with
        # no cookie, and the owner edge passes it on unsigned (issue 413). The ticket, minted only for a live owner
        # session, is the proof here, also on a trusted Wizard; it opens nothing but MEDIA_TICKET_ROUTES reads.
        if self._media_ticket(): return
        if self.service.trusted_owner.enabled:
            self._trusted_owner()
        self._origin(required=self.command in ['POST','DELETE','PUT','PATCH'])
        session=self._session()
        if session is None: raise EngineError('unauthorized','Open Messages from Wizard to reconnect',401)
        if session.get('setup_only') and urlsplit(self.path).path == '/api/setup':
            if not session.get('owner_enrollment') or self.service.auth.credential:
                raise EngineError('owner_unlock_required', 'Use an independently issued owner enrollment link or unlock with your passphrase', 403)
        if session.get('setup_only') and urlsplit(self.path).path not in ('/api/setup', '/api/status', '/api/identity', '/api/view/session'):
            raise EngineError('owner_unlock_required', 'Finish setup or unlock with your passphrase first', 403)
        if self.command in ['POST','DELETE','PUT','PATCH']:
            supplied=self.headers.get('X-Messenger-CSRF','')
            if not hmac.compare_digest(supplied.encode(),session['csrf'].encode()):
                raise EngineError('csrf_forbidden','Reopen Messages before trying again',403)
    def _cookie(self,token):
        self._cookie_token=token
        secure='; Secure' if self.service.cookie_secure else ''
        return 'wizard_messenger_session='+token+'; Path='+self.service.public_path+'; Max-Age='+str(SESSION_SECONDS)+'; HttpOnly; SameSite=Strict'+secure
    def _headers(self,status,body,mime,csp=None,cache='no-store',extra=()):
        self.send_response(status)
        self.send_header('Content-Type',mime)
        if status!=304: self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control',cache)
        for name,value in extra: self.send_header(name,value)
        if urlsplit(self.path).path == '/push-service-worker.js':
            self.send_header('Service-Worker-Allowed', self.service.public_path)
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',csp or "default-src 'none'; frame-ancestors 'self'")
        cookie=getattr(self,'pending_cookie',None)
        if cookie: self.send_header('Set-Cookie',cookie)
        self.end_headers()
        self.wfile.write(body)
    def _reply(self,status,data):
        body=json.dumps(data,ensure_ascii=False).encode()
        self._headers(status,body,'application/json; charset=utf-8')
    def _raw_body(self):
        # Owner media upload: raw bytes, size-capped before reading; the type is sniffed server-side.
        if self.headers.get('Transfer-Encoding'):
            raise EngineError('invalid_request','Chunked bodies are not supported',400)
        try: length=int(self.headers.get('Content-Length','0'))
        except ValueError: raise EngineError('invalid_length','Invalid body length',400) from None
        if not 0 < length <= UPLOAD_MAX:
            raise EngineError('too_large','Files up to 25 MB can be sent',413)
        self.connection.settimeout(120)
        data=b''
        while len(data)<length:
            chunk=self.rfile.read(min(1<<20,length-len(data)))
            if not chunk: raise EngineError('invalid_length','Upload was interrupted',400)
            data+=chunk
        return data
    def _stream(self,stream):
        # Issue 525: a file copied from the Telegram bridge as it arrives; nothing is kept, so no Range and no cache.
        try:
            self.send_response(200)
            self.send_header('Content-Type',stream.mime)
            if stream.length: self.send_header('Content-Length',str(stream.length))
            else: self.close_connection=True
            self.send_header('Cache-Control','private, no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Referrer-Policy','no-referrer')
            self.send_header('Content-Security-Policy',"default-src 'none'; sandbox")
            self.send_header('Content-Disposition',download_disposition(stream))
            self.end_headers()
            self.connection.settimeout(300)
            sent=0
            for chunk in stream.chunks():
                self.wfile.write(chunk); sent+=len(chunk)
            if stream.length and sent!=stream.length: self.close_connection=True  # cut short: never let it pass as whole
        except Exception:
            self.close_connection=True  # the phone went away or Telegram stopped; the bridge download stops with the closed response
        finally:
            stream.close()
    def _blob(self,blob):
        # Media: private cache, Range for audio/video seeking, inline only for safe types.
        growing=getattr(blob,'growing',None)
        # Issue 524: a big file still downloading is served from its part file at its full size; reads wait for bytes.
        size=growing.total if growing is not None else blob.path.stat().st_size
        start,end,status=0,size-1,200
        rng=re.fullmatch(r'bytes=(\d*)-(\d*)',self.headers.get('Range','').strip())
        if rng and size:
            a,b=rng.groups()
            if a: start=int(a); end=min(int(b),size-1) if b else size-1
            elif b: start=max(0,size-int(b))
            if start>end or start>=size:
                self.send_response(416); self.send_header('Content-Range','bytes */%d'%size); self.send_header('Content-Length','0'); self.end_headers(); return None
            status=206
        self.send_response(status)
        self.send_header('Content-Type',blob.mime)
        self.send_header('Content-Length',str(end-start+1))
        self.send_header('Accept-Ranges','bytes')
        if status==206: self.send_header('Content-Range','bytes %d-%d/%d'%(start,end,size))
        self.send_header('Cache-Control','private, max-age=86400, immutable')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'none'; sandbox")
        self.send_header('Content-Disposition',download_disposition(blob))
        self.end_headers()
        with (growing.open() if growing is not None else blob.path.open('rb')) as f:
            f.seek(start); left=end-start+1; at=start
            while left>0:
                if growing is not None and not growing.wait_for(at+min(65536,left)): break
                chunk=f.read(min(65536,left))
                if not chunk: break
                self.wfile.write(chunk); left-=len(chunk); at+=len(chunk)
        return None
    def _passkey(self,method,path):
        # Fingerprint/face unlock: opens a browser session only; never the encrypted vault.
        if self.headers.get('Authorization'): raise EngineError('owner_only','Fingerprint unlock is set up from the Messages screen',403)
        self._origin(required=method!='GET')
        origin=self.headers.get('Origin') or ''; rp=urlsplit(origin).hostname or ''
        keys=self.service.passkeys
        try:
            if path=='/api/view/passkey' and method=='GET': return 200,{'ok':True,'result':keys.state()}
            if path=='/api/view/passkey/unlock-options' and method=='POST': return 200,{'ok':True,'result':keys.unlock_options(rp)}
            if path=='/api/view/passkey/unlock' and method=='POST':
                with self.service.setup_lock:
                    self.service.auth.verify_rate()
                    keys.unlock(self._body(),rp,origin)
                    if self.service.engine.status().get('state')!='ready':
                        # Locked vault (restart or Lock): only the passphrase reopens it.
                        raise EngineError('passkey_vault_locked','Type your passphrase once: Messages restarted or was locked.',401)
                token,session=self.service.auth.create(); self.pending_cookie=self._cookie(token)
                return self._session_result(session,status=self.service.engine.status())
            self._authorize()
            if self._session() is None: raise EngineError('owner_only','Fingerprint unlock is set up from the Messages screen',403)
            if path=='/api/view/passkey/register-options' and method=='POST': return 200,{'ok':True,'result':keys.register_options(rp)}
            if path=='/api/view/passkey/register' and method=='POST':
                body=self._body(); return 200,{'ok':True,'result':keys.register(body,rp,origin,body.get('label',''))}
            if path=='/api/view/passkey/clear' and method=='POST': return 200,{'ok':True,'result':keys.clear()}
            if path=='/api/view/passkey/wrap' and method=='POST':
                body=self._body(); return 200,{'ok':True,'result':keys.set_wrap(body.get('id'),body.get('wrap'))}
        except PasskeyError as error:
            code=str(error)
            raise EngineError('passkey_'+code,{'none':'Fingerprint unlock is not set up','expired':'That took too long. Try again.'}.get(code,'Fingerprint unlock did not work. Use your passphrase.'),401 if path.endswith('/unlock') else 400) from None
        raise EngineError('not_found','No such view route',404)
    def _agents(self,method,path):
        from agent_keys import AgentKeyError, LEVELS, LABELS, RECOMMENDED
        keys=self.service.agent_keys
        parts=path.split('/')[4:]
        try:
            if len(parts)==2 and parts[0]=='wizard' and method=='POST':
                # The Wizard's own agents: picking a level is the whole setup (no key to copy).
                from wizard_agents import WizardAgentError
                try: row=self.service.wizard_agents.set_level(parts[1],self._body().get('level'))
                except WizardAgentError as e: raise EngineError(e.code,e.message,e.status) from None
                self.service.agent_access.record('OWNER','/agents','%s → %s'%(row['label'],row['label_level']))
                parts=[]; method='GET'
            if not parts and method=='POST':
                created=keys.create(self._body().get('name'))
                self.service.agent_access.record('OWNER','/agents','added '+created['agent']['name'])
                return created
            if len(parts)==1 and method=='POST':
                body=self._body()
                if parts[0]=='app-key':
                    # The legacy machine key keeps its single global level.
                    self.service.agent_access.configure({'mode':body.get('level')})
                else:
                    row=keys.set_level(parts[0],body.get('level'))
                    self.service.agent_access.record('OWNER','/agents','%s → %s'%(row['name'],row['label']))
            elif len(parts)==1 and method=='DELETE':
                keys.remove(parts[0]); self.service.agent_access.record('OWNER','/agents','removed')
            elif parts or method!='GET':
                raise EngineError('not_found','No such agents route',404)
        except AgentKeyError as e:
            raise EngineError(e.code,e.message,e.status) from None
        app_level=self.service.agent_access.effective_mode()
        from wizard_agents import LEVELS as WIZARD_LEVELS, LABELS as WIZARD_LABELS
        return {'wizard_agents':self.service.wizard_agents.list(),
                'wizard_levels':[{'id':l,'label':WIZARD_LABELS[l],'recommended':l==RECOMMENDED} for l in WIZARD_LEVELS],
                'gateway_connected':bool(self.service.gateway_grant.current() or getattr(self.service, 'gateway_key', None) and self.service.gateway_key.current()),
                'agents':keys.list(),'app_key':{'id':'app-key','name':'Wizard app key','level':app_level,'label':LABELS[app_level]},
                'levels':[{'id':l,'label':LABELS[l],'recommended':l==RECOMMENDED} for l in LEVELS],
                'log':self.service.agent_access.recent(30)}
    def _inbox(self,method,path):
        # Wizard OS inbox feed (inbox_feed.py): owner only, never a bearer; errors in the feed contract's shape.
        try:
            if self.headers.get('Authorization'):
                raise EngineError('owner_only','Only the owner can use the Messages inbox feed',403)
            if self.service.trusted_owner.enabled:
                # The authenticated Wizard ingress proves the owner on every request: the same proof that opens a
                # view session. Writes still need an allowed Origin (never cross-site) and a JSON body.
                self._trusted_owner()
                self._origin(required=method!='GET')
            else:
                self._authorize()
            unified=self.service.unified
            if unified is None or not hasattr(unified,'store') or not hasattr(unified,'dispatch'):
                raise EngineError('not_configured','Unified inbox is not enabled',503)
            import inbox_feed
            if path=='/api/inbox' and method=='GET':
                return 200,inbox_feed.feed(unified)
            if path=='/api/inbox/wait' and method=='GET':
                # Long poll (the shell's change signal): the socket must outlive the hold.
                self.connection.settimeout(60)
                q=parse_qs(urlsplit(self.path).query)
                return 200,inbox_feed.wait(unified,(q.get('v') or [''])[0],(q.get('hold') or [inbox_feed.HOLD_MAX])[0])
            if path=='/api/inbox/act' and method=='POST':
                return 200,inbox_feed.act(unified,self._body())
            raise EngineError('method_not_allowed','Use GET /api/inbox, GET /api/inbox/wait or POST /api/inbox/act',405)
        except EngineError as e:
            self.close_connection=True
            return e.status,{'ok':False,'error':e.message,'code':e.code}
    def _unread(self,method):
        """Issue 296: the unread chat count for the phone's home-screen icon (on for everyone since James's yes).
        Read-only and a number only. Owner only on the inbox feed's boundary: the Wizard ingress proof on a trusted
        install (the phone's native call sends Origin only), else the owner's view session; never a bearer."""
        if self.headers.get('Authorization'):
            raise EngineError('owner_only','Only the owner can read the unread count',403)
        if self.service.trusted_owner.enabled:
            self._trusted_owner()
            self._origin()
        else:
            self._authorize()
        if method!='GET':
            raise EngineError('method_not_allowed','Use GET /api/unread',405)
        store=getattr(self.service.unified,'store',None)
        if store is None or not hasattr(store,'unread_total'):
            raise EngineError('not_configured','Unified inbox is not enabled',503)
        # Issue 302: plus Messenger's own private chats (seen marks the view hands the box, private_unread.py).
        private=self.service.private_unread.count(self.service.engine)
        return 200,{'ok':True,'result':{'unread_total':store.unread_total()+private}}
    def _private_seen(self,method):
        """Issue 302: the view hands the box its private chats' seen marks (one message id and
        a quiet flag per chat, nothing else), so the phone icon count includes them. Owner session + CSRF only."""
        if self.headers.get('Authorization'):
            raise EngineError('owner_only','Only the owner can mark private chats seen',403)
        self._authorize()
        if method!='POST':
            raise EngineError('method_not_allowed','Use POST /api/view/private-seen',405)
        from engine import group_id
        try: result=self.service.private_unread.mark(self._body(),group_id)
        except ValueError as e: raise EngineError('invalid_input',str(e),400) from None
        return 200,{'ok':True,'result':result}
    def _switches(self,method,feedback=False):
        """Messenger's feature switches for the box owner (wizard.app-switches/1): the Tracker's Try it toggle and
        Settings both use this. Owner session only (never a bearer or the gateway grant). A write needs the box's own
        Origin and the X-Wizard-Switch header, which a cross-site page cannot send without a CORS preflight we never
        answer; it replaces the Messenger CSRF token, which the Tracker page does not hold. Errors are {"error": ...}."""
        try:
            if self.headers.get('Authorization') or self.headers.get('X-Wizard-Grant'):
                raise EngineError('owner_only','Only the owner can change Messages switches',403)
            # With Wizard owner access on, the platform's signed owner proof IS the owner: no Messenger session or
            # unlock is needed to read or flip a switch (they hold no secrets). That is how the App Manager flips
            # them server-side for the Tracker's Try it, the same from every browser (wizard.app-switches/1).
            proven=False
            if self.service.trusted_owner.enabled:
                self._trusted_owner(); proven=True
            self._origin(required=method!='GET')
            if not proven:
                session=self._session()
                if session is None: raise EngineError('unauthorized','Open Messages from Wizard to reconnect',401)
                if session.get('setup_only'): raise EngineError('owner_unlock_required','Finish setup or unlock with your passphrase first',403)
            if method=='GET' and not feedback: return 200,self.service.switches.listing()
            if method!='POST': raise EngineError('method_not_allowed','Use GET or POST',405)
            if self.headers.get('X-Wizard-Switch')!='1':
                raise EngineError('switch_header_required','Send X-Wizard-Switch: 1',403)
            if self.headers.get('Content-Type','').split(';')[0].strip()!='application/json':
                raise EngineError('invalid_input','Send JSON {"id": ..., "on": true|false}',400)
            try: body=self._body()
            except EngineError as e: raise EngineError('invalid_input',e.message,400) from None
            # Issue 217: the shared Try new features section posts a vote to the switches path itself
            # ({"id": ..., "vote": ...}, wizard-os docs/APP_SWITCHES.md); /feedback stays for Messenger's own section.
            if isinstance(body,dict) and 'vote' in body and 'on' not in body: feedback=True
            if feedback:
                # Issue 202: thumbs up / down on Try new features ({"id": ..., "vote": "up"|"down"|null}).
                if not isinstance(body,dict) or not isinstance(body.get('id'),str) or 'vote' not in body or set(body)-{'id','vote'} or body['vote'] not in ('up','down',None):
                    raise EngineError('invalid_input','Send JSON {"id": ..., "vote": "up"|"down"|null}',400)
                try: return 200,self.service.switches.vote(body['id'],body['vote'])
                except UnknownSwitch: raise EngineError('unknown_switch','No such switch',404) from None
            if not isinstance(body,dict) or not isinstance(body.get('id'),str) or not isinstance(body.get('on'),bool) or set(body)-{'id','on'}:
                raise EngineError('invalid_input','Send JSON {"id": ..., "on": true|false}',400)
            # Issue 792: this owner-only POST is the one place a cloud switch is turned on; it records who flipped it.
            try: return 200,self.service.switches.set(body['id'],body['on'],by='owner-proof' if proven else 'owner-session')
            except UnknownSwitch: raise EngineError('unknown_switch','No such switch',404) from None
        except EngineError as e:
            self.close_connection=True
            return e.status,{'error':e.message,'code':e.code}
    def _agent_levels(self,method):
        """Issue 342: Connected accounts' Agent access screen reads Messenger's
        connected chat accounts (network and name only) and each Wizard agent's Messenger level, and sets a level.
        Messenger stays the only place the level is kept and enforced (wizard_agents.py); this is a second door to
        the same Settings > Agents row, never a copy. Same owner boundary as the switches route: the Wizard's owner
        proof on a trusted install, else the owner's view session; never a bearer or the gateway grant. A write
        needs the box's own Origin, JSON and X-Wizard-Agent-Level: 1 (a cross-site page cannot send it without a
        CORS preflight we never answer), which stands in for the Messenger CSRF token the other app does not hold.
        Always on since the switch was approved (issue 342). Errors are {"error", "code"}."""
        try:
            if self.headers.get('Authorization') or self.headers.get('X-Wizard-Grant'):
                raise EngineError('owner_only','Only the owner can see or change agent levels',403)
            proven=False
            if self.service.trusted_owner.enabled:
                self._trusted_owner(); proven=True
            self._origin(required=method!='GET')
            if not proven:
                session=self._session()
                if session is None: raise EngineError('unauthorized','Open Messages from Wizard to reconnect',401)
                if session.get('setup_only'): raise EngineError('owner_unlock_required','Finish setup or unlock with your passphrase first',403)
            if method=='POST':
                if self.headers.get('X-Wizard-Agent-Level')!='1':
                    raise EngineError('level_header_required','Send X-Wizard-Agent-Level: 1',403)
                if self.headers.get('Content-Type','').split(';')[0].strip()!='application/json':
                    raise EngineError('invalid_input','Send JSON {"agent": ..., "level": ...}',400)
                try: body=self._body()
                except EngineError as e: raise EngineError('invalid_input',e.message,400) from None
                if not isinstance(body,dict) or set(body)!={'agent','level'} or not isinstance(body['agent'],str) or not isinstance(body['level'],str):
                    raise EngineError('invalid_input','Send JSON {"agent": ..., "level": ...}',400)
                from wizard_agents import WizardAgentError
                try: row=self.service.wizard_agents.set_level(body['agent'],body['level'])
                except WizardAgentError as e: raise EngineError(e.code,e.message,e.status) from None
                self.service.agent_access.record('OWNER','/agents','%s → %s (Connected accounts)'%(row['label'],row['label_level']))
            elif method!='GET':
                raise EngineError('method_not_allowed','Use GET or POST',405)
            return 200,agent_levels_listing(self.service.wizard_agents.list(),self._chat_accounts())
        except EngineError as e:
            self.close_connection=True
            return e.status,{'error':e.message,'code':e.code}
    AGENT_SEND_LOCKED=('vault_locked','owner_unlock_required','locked')
    def _agent_send(self,method):
        """Issue 877 ask 1: the shell's share-and-send sheet sends a message the owner approved there, in the background,
        from the owner's own account on that chat's network; Messenger need not be open anywhere. Body:
        {chat_id, text, request_id, as_agent?: {name, owner}, channel_id?}. Same owner boundary as the switches and
        agent-levels routes: the Wizard's owner proof on a trusted install, else the owner's view session; never a
        bearer, the gateway grant or MCP. It needs the box's own Origin, JSON and X-Wizard-Send: 1 (a cross-site page
        cannot send that without a CORS preflight we never answer), standing in for the CSRF token the shell does not
        hold. The request id is the send's own id: a retry answers the first send and never sends twice.
        Answers {state: sent|queued, message_id} or {state: failed, error: locked|not_allowed|not_found|invalid|
        network_error, message}. A send with no request id is refused (invalid). Issue 889: {chat_id, text, preview: true,
        as_agent?, channel_id?} sends nothing and answers {state: preview, text, network, network_label, channel_id}:
        the exact words that would go out on the channel this send would use (a Wizard chat: the words, labelled by the
        signed agent field; a bridged chat: "From <agent>", a blank line, the words)."""
        try:
            if self.headers.get('Authorization') or self.headers.get('X-Wizard-Grant'):
                raise EngineError('not_allowed','Only the owner can send from the share sheet',403)
            if method!='POST': raise EngineError('method_not_allowed','Use POST /api/agent-send',405)
            proven=False
            if self.service.trusted_owner.enabled:
                self._trusted_owner(); proven=True
            self._origin(required=True)
            if not proven:
                session=self._session()
                if session is None: raise EngineError('unauthorized','Open Messages from Wizard to reconnect',401)
                if session.get('setup_only'): raise EngineError('owner_unlock_required','Finish setup or unlock with your passphrase first',403)
            if self.headers.get('X-Wizard-Send')!='1':
                raise EngineError('not_allowed','Send X-Wizard-Send: 1',403)
            if self.headers.get('Content-Type','').split(';')[0].strip()!='application/json':
                raise EngineError('invalid_input','Send JSON {"chat_id", "text", "request_id"}',400)
            body=self._body()
            if not isinstance(body,dict) or not isinstance(body.get('chat_id'),str) or not isinstance(body.get('text'),str):
                raise EngineError('invalid_input','Send JSON {"chat_id", "text", "request_id"}',400)
            unified=self.service.unified
            if unified is None: raise EngineError('not_configured','Unified inbox is not enabled',503)
            payload={'text':body['text'],'client_id':body.get('request_id'),'as_agent':body.get('as_agent')}
            if isinstance(body.get('channel_id'),str): payload['identity_id']=body['channel_id']
            if body.get('preview') is True:
                # Issue 889: the sheet's check call. Answered before any send step and never sends: the exact words
                # that would go out on the channel this send uses, and that channel's name.
                return 200,dict(unified.agent_preview(body['chat_id'],payload),ok=True)
            if not isinstance(body.get('request_id'),str) or not body['request_id']:
                raise EngineError('invalid_client_id','Send JSON {"chat_id", "text", "request_id"}',400)
            # The owner approved these exact words in the sheet: no second translation review.
            result=unified.send(body['chat_id'],payload,review=False)
            unified.shared_to(body['chat_id'],body['request_id'],result.get('event_id'))  # issue 990: share suggestions
            self.service.agent_access.record('OWNER','/agent-send','sent from the share sheet'+(' as '+str((body.get('as_agent') or {}).get('name'))[:40] if body.get('as_agent') else ''))
            return 200,{'ok':True,'state':result.get('state'),'message_id':result.get('event_id')}
        except EngineError as e:
            self.close_connection=True
            code=('locked' if e.code in self.AGENT_SEND_LOCKED else 'not_allowed' if e.status in (401,403) else
                  'not_found' if e.status==404 else 'invalid' if e.status in (400,413) else 'network_error' if e.status>=500 else e.code)
            return e.status,{'ok':False,'state':'failed','error':code,'code':e.code,'message':e.message}
    def _chat_accounts(self):
        unified=self.service.unified
        try: profiles=unified.own_profiles() if unified is not None and hasattr(unified,'own_profiles') else []
        except Exception: profiles=[]  # a bridge that is down only hides its account
        return chat_accounts(profiles)
    def _boot(self,method):
        """Issue 484: GET /api/view/boot answers the first open's sequential reads in one round trip: trusted-owner,
        session, status, identity and, once the account is ready, the people and groups lists. Each step runs through
        this handler's own _dispatch for that step's path, with this request's headers, so every step meets exactly the
        checks its own call would (owner proof, session, setup-only limits, origin) and the answer holds nothing the
        separate calls would not. The view replays each step's status and body as that call's answer, so every gate
        (locked, setup, enrollment, restarting) keeps its own screen. It stops where the view would stop asking.
        Owner browser only: a bearer or the gateway's grant never gets a boot answer."""
        if method!='GET': raise EngineError('not_found','No such view route',404)
        if self.headers.get('Authorization') or self.headers.get('X-Wizard-Grant'):
            raise EngineError('owner_only','Owner browser access is required',403)
        if parse_qs(urlsplit(self.path).query): raise EngineError('invalid_request','The boot answer takes no query',400)
        self._origin()  # another site's page never gets a boot answer, not even its refusals
        original,answers,cookie=self.path,{},None
        self._boot_step=True
        try:
            for step in BOOT_STEPS:
                self.path=step; self.pending_cookie=None
                try: status,data=self._dispatch('GET')
                except EngineError as e: status,data=e.status,{'ok':False,'error':{'code':e.code,'message':e.message}}
                except Exception: status,data=500,{'ok':False,'error':{'code':'internal_error','message':'Messages could not complete the request'}}
                if status is None: break  # never a streamed answer on these routes; stop rather than guess
                if self.pending_cookie:
                    cookie=self.pending_cookie; self._boot_token=self._cookie_token
                answers[step[1:]]={'status':status,'body':data}
                if not boot_continues(step,status,data): break
        finally:
            self.path=original; self._boot_step=False; self._boot_token=None
        self.pending_cookie=cookie
        # The lists make this answer tens of KB, a tenth of that gzip-encoded. Compressing it next to the session's
        # CSRF token is safe here (no BREACH-style guessing): _origin above refuses any cross-site request and the
        # session cookie is SameSite=Strict, so another site can never make the browser repeat it to measure sizes.
        body=json.dumps({'ok':True,'result':{'answers':answers}},ensure_ascii=False).encode()
        extra=[('Vary','Accept-Encoding')]
        if len(body)>=1024 and accepts_gzip(self.headers.get('Accept-Encoding')):
            body=gzip.compress(body,6,mtime=0); extra.append(('Content-Encoding','gzip'))
        try: self._headers(200,body,'application/json; charset=utf-8',None,'no-store',extra)
        except (BrokenPipeError,ConnectionResetError): pass
        return None,None
    def _own_accounts(self,method):
        """Another Wizard app that `uses: [messenger]` (its App Manager grant in X-Wizard-Grant) reads the owner's own
        X and Instagram usernames (wizard-social issue 11). App to app on the box only: a browser, a bearer or a cookie
        is refused, and nothing about chats or messages is in it."""
        if method!='GET':
            raise EngineError('method_not_allowed','Use GET',405)
        if any(self.headers.get(h) for h in ('Origin','Cookie','Authorization','Sec-Fetch-Site')):
            raise EngineError('origin_forbidden','Only Wizard apps on this box may ask',403)
        if not self.service.app_grants.caller(self.headers.get('X-Wizard-Grant')):
            raise EngineError('unauthorized','A Wizard app grant is required',401)
        cached=getattr(self.service,'own_accounts_cache',None)
        if cached and time.time()-cached[0]<60:  # each answer asks every bridge's /whoami: at most once a minute
            return 200,{'ok':True,'accounts':cached[1]}
        unified=getattr(self.service,'unified',None)
        try:
            profiles=unified.own_profiles() if unified and hasattr(unified,'own_profiles') else []
        except Exception:
            profiles=[]
        accounts=own_accounts(profiles)
        self.service.own_accounts_cache=(time.time(),accounts)
        return 200,{'ok':True,'accounts':accounts}
    def _dispatch(self,method):
        if not getattr(self,'_boot_step',False):
            self.pending_cookie=None
            self._trusted_owner_verified=False
        path=urlsplit(self.path).path
        if path=='/consumer/v1/own-accounts':
            return self._own_accounts(method)
        if path in ('/api/switches','/api/view/switches'):
            return self._switches(method)
        if path=='/api/view/switches/feedback':
            return self._switches(method,feedback=True)
        if path=='/api/agent-send':
            return self._agent_send(method)
        if self.service.remote_required or bool(self.service.remote_authority.endpoint):
            from remote_authority import remote_required_gate
            remote_required_gate(method, path)
        self._agent_gate(method,path)
        if path in ('/api/inbox','/api/inbox/wait','/api/inbox/act'):
            return self._inbox(method,path)
        if path=='/api/unread':
            return self._unread(method)
        if path=='/api/view/private-seen':
            return self._private_seen(method)
        if path=='/api/agent-levels':
            return self._agent_levels(method)
        if self.service.trusted_owner.enabled and self.headers.get('Authorization') and path in ('/api/view/session','/api/view/unlock','/api/view/trusted-owner'):
            raise EngineError('owner_only','Owner browser access is required',403)
        if self.service.trusted_owner.enabled and not self.headers.get('Authorization') and path.startswith('/api/') and not self._media_ticket():
            self._trusted_owner()
        if path=='/api/view/boot':
            return self._boot(method)
        if path=='/api/view/passphrase-lock':
            return self._passphrase_lock(method)
        if path=='/api/view/about' and method=='GET':
            self._authorize()
            return 200,{'ok':True,'result':app_about()}
        if path=='/api/view/relays':
            return self._relays(method)
        if path=='/api/view/media-server':
            return self._media_server(method)
        if path=='/api/view/trusted-owner' and method=='GET':
            if not self.headers.get('Authorization') and box_mode(self.service) and self._box_setup_now() and not box_locked(self.service):
                # Issue 667: the view takes the same keyless path as on a trusted Wizard; the box made and keeps the key.
                return 200,{'ok':True,'result':{'enabled':True,'remembered':True,'box':True}}
            self._trusted_owner()
            return 200,{'ok':True,'result':{'enabled':True,'remembered':self.service.trusted_owner.path.exists()}}
        if path == '/api/view/voice-original' or path.startswith('/api/view/voice-original/'):
            # Not an agent tool or bearer capability. Keep the normal owner session, proof and CSRF boundary.
            if self.headers.get('Authorization'):
                raise EngineError('owner_only', 'Recording recovery is owner-only', 403)
            self._authorize()
            data_root = getattr(self.service.engine, 'data', None)
            if not data_root:
                raise EngineError('not_configured', 'Recording archive unavailable', 503)
            import voice_archive
            root = Path(data_root) / 'voice-originals'
            if path == '/api/view/voice-original' and method == 'PUT':
                query = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                if len(urlsplit(self.path).query) > 2048 or any(len(v) != 1 for v in query.values()):
                    raise EngineError('invalid_input', 'Invalid recording metadata', 400)
                metadata = {k: v[0] for k, v in query.items()}
                result = voice_archive.archive(root, self._raw_body(), metadata)
                return 200, {'ok': True, 'result': result}
            if method == 'GET' and path.startswith('/api/view/voice-original/'):
                payload = voice_archive.readback(root, path[len('/api/view/voice-original/'):])
                self._headers(200, payload, 'application/octet-stream')
                return None
            raise EngineError('not_found', 'No such recording route', 404)
        if path.startswith('/api/view/push'):
            # Bearers (including Full access) never possess notification authority.
            if self.headers.get('Authorization'):
                raise EngineError('owner_only', 'Only the owner can manage notifications', 403)
            self._authorize()
            push = self.service.push
            if method == 'GET' and path == '/api/view/push':
                return 200, {'ok': True, 'result': push.config() if push else {'enabled': False}}
            if push is None:
                raise EngineError('not_configured', 'Notifications are not configured', 503)
            if method == 'POST' and path in ('/api/view/push/subscribe', '/api/view/push/unsubscribe'):
                if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                    raise EngineError('invalid_request', 'JSON required', 400)
                try:
                    length = int(self.headers.get('Content-Length', '0'))
                except ValueError:
                    length = 0
                if not 0 < length <= 8192:
                    raise EngineError('too_large', 'Invalid subscription size', 413)
                from push_notifications import OwnerAPI
                from push_notifications.runtime import OWNER
                try:
                    result = OwnerAPI(push.store, lambda _: OWNER).handle(self, path.rsplit('/', 1)[1], self._body())
                except (ValueError, TypeError, PermissionError):
                    raise EngineError('invalid_subscription', 'Invalid notification subscription', 400) from None
                return 200, {'ok': True, 'result': result}
            raise EngineError('not_found', 'No such notification route', 404)
        if path == '/api/view/calls/cloudflare':
            # Issue 445 (switch calls): the owner's Cloudflare link for the guests' door (call_cloudflare.py).
            # GET: its state; POST {token}: check and keep a new API token; POST {zone}: pick the domain; DELETE:
            # remove the door from the account and forget the token. Owner only.
            if self.headers.get('Authorization'):
                raise EngineError('owner_only', 'Only the owner can set up calls', 403)
            self._authorize()
            keeper = self.service.call_cloudflare
            if keeper is None or not self.service.call_door.on(): raise EngineError('calls_off', 'Calls are off', 404)
            import call_cloudflare
            try:
                if method == 'GET': return 200, {'ok': True, 'result': keeper.status()}
                if method == 'DELETE': return 200, {'ok': True, 'result': keeper.forget()}
                if method != 'POST': raise EngineError('not_found', 'No such call route', 404)
                body = self._body()
                if 'zone' in body: return 200, {'ok': True, 'result': keeper.choose(str(body.get('zone') or ''))}
                return 200, {'ok': True, 'result': keeper.connect(body.get('token'))}
            except call_cloudflare.CloudflareError as e:
                raise EngineError(e.code, e.message, 400 if e.status < 500 else 502) from None
        if path == '/api/view/calls':
            # Issue 445 (switch calls): the chat header's call button. Owner only: it starts a call and gets the
            # owner's own way in (call_door.py). The guest link exists once the owner's Cloudflare door does.
            if self.headers.get('Authorization'):
                raise EngineError('owner_only', 'Only the owner can start a call', 403)
            self._authorize()
            if method != 'POST': raise EngineError('not_found', 'No such call route', 404)
            door = self.service.call_door
            if door is None or not door.on(): raise EngineError('calls_off', 'Calls are off', 404)
            body = self._body()
            title = body.get('title') if isinstance(body.get('title'), str) else ''
            import call_door
            try: call = door.start(' '.join(title.split())[:80] or 'Call')
            except call_door.DoorError as e: raise EngineError('call_unavailable', e.message, e.status) from None
            return 200, {'ok': True, 'result': {'call': call['id'], 'open': door.link(call, '', self.service.public_path+'call', owner=True),
                                               'link': door.guest_link(call), 'reach': 'everyone' if door.guest_link(call) else 'tailnet'}}
        if path == '/api/view/authority':
            if self.headers.get('Authorization'):
                raise EngineError('owner_only', 'Independent review configuration is owner-only', 403)
            self._authorize()
            if method != 'GET': raise EngineError('not_found', 'No such authority route', 404)
            state = self.service.remote_authority.state()
            state['required'] = self.service.remote_required or bool(self.service.remote_authority.endpoint)
            return 200, {'ok': True, 'result': state}
        if path == '/api/view/telegram/application':
            # Initial app keys are private owner settings, not agent capabilities.
            if self.headers.get('Authorization'):
                raise EngineError('owner_only', 'Only the owner can set up Telegram from Messages.', 403)
            self._authorize()
            if self.service.remote_required or self.service.remote_authority.endpoint:
                raise EngineError('owner_only', 'Configure Telegram on the trusted owner service.', 403)
            if method != 'POST':
                raise EngineError('not_found', 'No such Telegram setup route', 404)
            data = getattr(self.service.engine, 'data', None)
            if not data or self.service.unified is None:
                raise EngineError('telegram_plumbing_unavailable', 'Telegram is not installed on this Messages app.', 503)
            from telegram_application import configure_application
            body = self._body()
            with self.service.setup_lock:
                result = configure_application(data, body)
            return 200, {'ok': True, 'result': result}
        if path.startswith('/api/view/contacts/'):
            # The view's link to the Contacts app in a sandboxed window (contacts_link.py, wizard-os issue 133).
            # Owner-only: the signed-in browser session with Origin + CSRF on writes. Bearers never.
            if self.headers.get('Authorization'): raise EngineError('owner_only','Only the owner can use Contacts from Messages',403)
            self._authorize()
            link=getattr(self.service,'contacts_link',None)
            if link is None:
                from contacts_link import ContactsLink
                link=self.service.contacts_link=ContactsLink()
            return 200,{'ok':True,'result':link.call(method,path[len('/api/view/contacts/'):],self._body() if method=='POST' else None)}
        if path=='/api/view/agent-access':
            # Owner-only: a browser session with CSRF, never the machine key.
            if self.headers.get('Authorization'): raise EngineError('owner_only','Only the owner can change agent access, from the Messages view',403)
            self._authorize()
            if method=='GET': return 200,{'ok':True,'result':self.service.agent_access.state()}
            if method=='POST': return 200,{'ok':True,'result':self.service.agent_access.configure(self._body())}
            raise EngineError('not_found','No such view route',404)
        if path == '/api/view/agents' or path.startswith('/api/view/agents/'):
            # Owner-only: the signed-in browser session with Origin + CSRF. Bearers never.
            if self.headers.get('Authorization'): raise EngineError('owner_only','Only the owner can manage agents, from the Messages view',403)
            self._authorize()
            return 200,{'ok':True,'result':self._agents(method,path)}
        if path == '/api/drafts' or path.startswith('/api/drafts/'):
            self._authorize()
            if self.service.unified is None:
                raise EngineError('not_configured', 'Unified inbox is not enabled', 503)
            suffix = path.split('/')[3:]
            caller = self._caller()
            raw = self._raw_body() if method == 'PUT' else None
            body = self._body() if method in ('POST', 'DELETE') else {}
            result = self.service.drafts.dispatch(method, suffix, body,
                self.service.unified, owner=not bool(self.headers.get('Authorization')), raw=raw,
                query=parse_qs(urlsplit(self.path).query),
                authority=self.service.remote_authority,
                remote_required=self.service.remote_required or bool(self.service.remote_authority.endpoint),
                # Each key's OWN level decides; Draft-only never reaches preview/send.
                can_send=caller is not None and self._caller_mode(caller) == 'draft_and_send',
                actor=None if caller is None else ({'id': 'agent:' + caller[1]['id'], 'name': caller[1]['name']} if caller[0] == 'agent' else None))
            if isinstance(result, Blob):
                self._blob(result); return None, None
            return 200, {'ok': True, 'result': result}
        if path.startswith('/api/unified/'):
            self._authorize()
            if self.service.unified is None:
                raise EngineError('not_configured','Unified inbox is not enabled',503)
            raw = self._raw_body() if method == 'PUT' else None
            if method == 'GET' and path.startswith('/api/unified/updates'):
                # Long-poll: the socket must outlive the hold.
                self.connection.settimeout(60)
            # Issue 481: a send reads the files the composer already saved to the chat's draft.
            if getattr(self.service, 'drafts', None) is not None:
                self.service.unified.draft_file = self.service.drafts.attachment_file
                self.service.unified.draft_close = self.service.drafts.close_sent  # issue 757
                self.service.unified.draft_agent = self.service.drafts.agent_of  # issue 877
            result = self.service.unified.dispatch(method,path,self._body() if method == 'POST' else {},parse_qs(urlsplit(self.path).query),raw)
            if isinstance(result, Blob):
                self._blob(result); return None, None
            if isinstance(result, Stream):
                self._stream(result); return None, None
            return 200, {'ok':True,'result':result}
        if path=='/api/view/ticket' and method=='POST':
            # Only a trusted API caller/proxy can mint an initial browser capability.
            super()._authorize(machine_only=True); self._body()
            bootstrap=False  # Machine callers cannot issue owner enrollment authority.
            return 200,{'ok':True,'result':{'ticket':self.service.auth.ticket(bootstrap),'expires_in':7*24*3600 if bootstrap else 300}}
        if path.startswith('/api/view/passkey'):
            return self._passkey(method,path)
        if path=='/api/view/unlock' and method=='POST':
            self._origin(required=True); body=self._body(); password=body.get('vault_password')
            # Issue 667: without the owner proof, only the fresh first setup (its setup-only session, before any key is
            # kept) may hand its random vault key to the box. An owner's own passphrase is never stored.
            box_remember=False
            if body.get('remember_wizard') is True and not self.service.trusted_owner.enabled:
                current=self._session()
                if (self.headers.get('Authorization') or first_setup_needs_link(self.service) or self.service.box_key.exists()
                        or not (current and current.get('setup_only') and current.get('owner_enrollment'))
                        or not self._box_setup_door()):
                    raise EngineError('owner_only','Only a new Messages app keeps its key on this Wizard',403)
                box_remember=True
            elif body.get('remember_wizard') is True:
                self._trusted_owner()
            with self.service.setup_lock:
                password=self._typed_unlock(password)
                self.service.auth.verify_password(password,rate_limit=True)
                status=self.service.engine.setup({'action':'unlock','vault_password':password})
                if box_remember:
                    self.service.box_key.remember(password)
                elif body.get('remember_wizard') is True:
                    self.service.trusted_owner.remember(password,self.service.auth.credential)
            token,session=self.service.auth.create(); self.pending_cookie=self._cookie(token)
            return self._session_result(session,status=status)
        if path=='/api/view/session':
            if method=='POST':
                self._origin(required=True)
                ticket=self._body().get('ticket')
                if not isinstance(ticket,str) or not ticket:
                    raise EngineError('invalid_view_ticket','Open Messages from Wizard again',401)
                if self.service.engine.status().get('account_configured',False) or self.service.auth.credential:
                    raise EngineError('session_unlock_required', 'Enter your passphrase to open Messages', 401)
                token,session=self.service.auth.create(ticket,allow_bootstrap=True)
                self.pending_cookie=self._cookie(token)
            elif method=='GET':
                if self.service.trusted_owner.enabled and self._session() is None:
                    # Never create an identity, redeem enrollment or change its passphrase here.
                    self._trusted_owner()
                    with self.service.setup_lock:
                        if not self.service.auth.credential:
                            if self.service.engine.status().get('account_configured',False):
                                raise EngineError('setup_link_required','Finish the existing Messages enrollment first',401)
                            # A fresh install (issue 148): the owner edge's proof is the owner's Wizard sign-in, the
                            # same trust a setup link carries. Give a setup-only session that can only create the
                            # first address. No ticket is minted and nothing is created until the owner submits.
                            token,session=self.service.auth.create(owner_setup=True)
                            self.pending_cookie=self._cookie(token)
                            return self._session_result(session)
                        password=self.service.trusted_owner.password(self.service.auth.credential)
                        if password is None:
                            raise EngineError('session_unlock_required','Unlock once with your existing passphrase and choose Remember this Wizard',401)
                        self.service.auth.verify_password(password)
                        if self.service.engine.status().get('state')!='ready':
                            self.service.engine.setup({'action':'unlock','vault_password':password})
                        token,session=self.service.auth.create()
                        self.pending_cookie=self._cookie(token)
                    return self._session_result(session)
                if not self.headers.get('Authorization') and box_mode(self.service) and self._box_setup_now() and not box_locked(self.service):
                    # Issue 667: the box keeps this Messenger's key. Tailscale is the Wizard's sign-in, so a browser
                    # coming in through Wizard's front door (the tailnet, or the Wizard window on the box) is the owner
                    # and gets its session with no passphrase, on every device. Anything else reaching this port from
                    # inside the box (other apps, bridges, the agent engine, a plain call to the port) is refused
                    # unless it already holds an owner session, exactly as before this change (front_door.py).
                    # Fresh Mac: until a browser first opens it, the Wizard window on the box may come in with no tailnet
                    # identity (before the Mac's Tailscale sign-in, wizard-local-routes app_location sends none), as it
                    # could make the first address before (_box_setup_door). The first full session claims the key.
                    current=self._session()
                    if current is None or current.get('setup_only'):
                        if not self._front_door() and not (not (self.service.box_key.claimed() or self.service.auth.opened()) and self._box_setup_door()):
                            raise EngineError('device_not_signed_in','Open Messages from your Wizard',401)
                        self._origin()
                        with self.service.setup_lock:
                            self._box_unlock()
                            token,session=self.service.auth.create()
                            self.service.box_key.claim()
                            self.pending_cookie=self._cookie(token)
                        return self._session_result(session)
                    if self.service.engine.status().get('state')!='ready':
                        with self.service.setup_lock:
                            self._box_unlock()
                # Nothing to unlock before the first address exists: a setup-only session just keeps going.
                if self.service.trusted_owner.enabled and self.service.auth.credential and self.service.engine.status().get('state')!='ready':
                    with self.service.setup_lock:
                        password=self.service.trusted_owner.password(self.service.auth.credential)
                        if password is None:
                            raise EngineError('session_unlock_required','Unlock with your existing passphrase',401)
                        self.service.auth.verify_password(password)
                        self.service.engine.setup({'action':'unlock','vault_password':password})
                if not self.headers.get('Authorization') and self._session() is None:
                    if self.service.auth.credential:
                        raise EngineError('session_unlock_required','Enter your passphrase to open Messages',401)
                    if not self.service.engine.status().get('account_configured',False):
                        if not first_setup_needs_link(self.service):
                            # A fresh install on a Wizard without the platform owner proof (issue 214): nothing
                            # exists yet, so there is nothing to protect but the first address itself. Give the
                            # same setup-only session a setup link would; the passphrase chosen there (proved
                            # under setup_lock, first one wins) guards everything after it.
                            self._origin()
                            with self.service.setup_lock:
                                if self.service.auth.credential or self.service.engine.status().get('account_configured',False):
                                    raise EngineError('session_unlock_required','Enter your passphrase to open Messages',401)
                                token,session=self.service.auth.create(owner_setup=True)
                                self.pending_cookie=self._cookie(token)
                            return self._session_result(session)
                        # An operator chose setup links (MESSENGER_PROVISION_OWNER_ENROLLMENT): only that link starts setup.
                        raise EngineError('setup_link_required','Ask your Wizard for your Messages setup link',401)
                self._authorize()
                session=self._session()
                if session is None:
                    raise EngineError('session_unlock_required', 'Enter your passphrase to open Messages', 401)
                token=self._session_token()
                if token and not self.headers.get('Authorization') and self.service.auth.renew(token):
                    self.pending_cookie=self._cookie(token)
            else: raise EngineError('not_found','No such view route',404)
            return self._session_result(session)
        if path=='/api/resolve-contact' and method=='POST':
            self._authorize()
            return 200,{'ok':True,'result':messenger_addresses.resolve(self._body().get('address'))}
        if path=='/api/setup' and method=='POST':
            # Issue 667: on a box-kept Wizard only the box makes the address (box_setup); a browser's own key is never
            # the vault's, so a view's create can't strand an address again.
            if not self.headers.get('Authorization') and box_mode(self.service): self._box_setup_now()
            self._authorize(); payload=self._body()
            if payload.get('action')=='import':
                raise EngineError('unsupported_action','Use a new dedicated Messages address in this release',400)
            action=payload.get('action'); password=payload.get('vault_password')
            if action=='unlock' and not self.headers.get('Authorization') and box_locked(self.service):
                with self.service.setup_lock: password=self._typed_unlock(password)
                payload={**payload,'vault_password':password}
            if action=='lock':
                # Locking never proves or records a passphrase.
                with self.service.setup_lock:
                    if self.service.trusted_owner.enabled:
                        self.service.trusted_owner.forget()
                        with self.service.auth.lock:
                            self.service.auth.sessions.clear()
                            self.service.auth._save()
                    return 200,{'ok':True,'result':self.service.engine.setup({'action':'lock'})}
            # Validate before any provider, account or verifier side effect.
            vault_password(password)
            with self.service.setup_lock:
                if self.service.auth.credential:
                    self.service.auth.verify_password(password)
                before=self.service.engine.status().get('state')
                try:
                    result,proved=self.service.engine.setup_with_proof(payload)
                except EngineError:
                    # Serialized: a fresh transition to ready inside this lock was this password's unlock.
                    if before!='ready' and self.service.engine.status().get('state')=='ready':
                        self.service.auth.remember_password(password)
                    raise
                if proved:
                    self.service.auth.remember_password(password)
                elif not self.service.auth.credential:
                    raise EngineError('relock_required','Lock and unlock Messages once to confirm its passphrase',409)
            # Setup-link cookies never become unlocked owner sessions. The owner
            # must prove the newly established passphrase through /view/unlock.
            return 200,{'ok':True,'result':result}
        if path=='/api/identity' and method=='GET':
            self._authorize(); result=self.service.engine.identity()
            if result.get('identity'):
                identity=result['identity']
                identity['nprofile']=messenger_addresses.nprofile_encode(identity['account_id'],self.service.engine.relays)
            return 200,{'ok':True,'result':result}
        return super()._dispatch(method)
    def do_GET(self):
        self._trusted_owner_verified=False
        if self._call_door(): return
        path=urlsplit(self.path).path
        if path == '/push-service-worker.js':
            self.pending_cookie = None
            if self.service.push is None:
                return self._reply(404, {'ok': False})
            return self._headers(200, self.service.push.script(), 'application/javascript; charset=utf-8')
        if path == '/sw.js':
            self.pending_cookie = None
            script = offline_worker(self.service.static_root, getattr(self.service, 'push', None) is not None)
            if script is None: return self._reply(404, {'ok': False})
            return self._headers(200, script, 'application/javascript; charset=utf-8', "default-src 'self'", 'no-cache')
        name=static_name(path)
        if name is None: return self._handle('GET')
        self.pending_cookie=None
        try:
            if path=='/api/spec': self._authorize()
            # A gateway/agent bearer can load public HTML, but NEVER mint an owner cookie.
            if path in ['/','/index.html'] and self.headers.get('Authorization'):
                if not hmac.compare_digest(self.headers['Authorization'].encode(), ('Bearer '+self.service.token).encode()):
                    raise EngineError('unauthorized', 'Invalid capability', 401)
            source=self.service.static_root/name
            if not source.is_file(): raise EngineError('not_found','Messages view is not available',404)
            body,packed,version=static_asset(source)
            mime=mimetypes.guess_type(source.name)[0] or 'application/octet-stream'
            if mime.startswith('text/') or mime in ['application/javascript','application/json']: mime+='; charset=utf-8'
            ancestors="'self'"
            if name=='index.html':
                # Where this Messenger lives on the box's Wizard origins (app.js gatewayTarget): a page opened on the
                # raw app port moves itself there instead of a dead "Couldn't reach Messenger" card. Those origins
                # may frame the page, so a Wizard window still pointing at the raw port runs that redirect too.
                origins=gateway_origins(getattr(self.service,'origins',()))
                gateway=html.escape(json.dumps({'path':self.service.public_path,'origins':origins},separators=(',',':')),quote=True)
                body=body.replace(b'<meta name="referrer"',('<meta name="messenger-gateway" content="'+gateway+'">\n  <meta name="referrer"').encode(),1)
                ancestors=' '.join(["'self'",*origins])
                body=versioned_page(body,self.service.static_root)
                packed=gzip.compress(body,6,mtime=0)
                version=hashlib.sha256(body).hexdigest()[:16]
            csp="default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors "+ancestors
            if path=='/api/spec': return self._headers(200,body,mime,csp)
            # Issue 482: a file asked for under its current key never changes; anything else (index.html, an old key,
            # no key) is checked again every open, answered 304 while it is unchanged.
            asked=parse_qs(urlsplit(self.path).query).get('v',[''])[0]
            cache=IMMUTABLE if name!='index.html' and asked==version else 'no-cache'
            encoded=packed is not None and accepts_gzip(self.headers.get('Accept-Encoding'))
            etag='"'+version+('-gz' if encoded else '')+'"'
            extra=[('ETag',etag)]+([('Vary','Accept-Encoding')] if packed is not None else [])
            match=[t.strip() for t in (self.headers.get('If-None-Match') or '').split(',')]
            if etag in match or 'W/'+etag in match or '*' in match:
                return self._headers(304,b'',mime,csp,cache,extra)
            if encoded: body=packed; extra.append(('Content-Encoding','gzip'))
            self._headers(200,body,mime,csp,cache,extra)
        except EngineError as e: self._reply(e.status,{'ok':False,'error':{'code':e.code,'message':e.message}})
        except (BrokenPipeError,ConnectionResetError): pass
        except OSError: self._reply(500,{'ok':False,'error':{'code':'view_unavailable','message':'Could not load Messages'}})

def keep_unlocked(service, interval=60):
    """Trusted-owner installs have no Messenger password: Wizard sign-in is the lock.
    Open the vault at start (and again if it ever closes) from the remembered envelope, so
    chats, notifications and the inbox mirror work before anyone opens the screen.
    Agent access is still decided only by the owner's agent-access mode."""
    # Issue 667: a Messenger whose key the box keeps (BoxKey, no owner proof) opens its vault the same way, so its
    # chats keep arriving after a restart before the owner's browser comes back. That never opens a session.
    box = getattr(service, 'box_key', None)
    while True:
        try:
            # Issue 667: a fresh box makes its own address at first start, before anyone opens Messenger.
            box_setup(service)
        except Exception:
            pass  # tried again next round and on the next open
        try:
            trusted = service.trusted_owner.enabled and service.trusted_owner.path.exists()
            kept = not service.trusted_owner.enabled and box is not None and box.exists() and not first_setup_needs_link(service)
            if service.auth.credential and (trusted or kept) \
                    and service.engine.status().get('state') != 'ready':
                with service.setup_lock:
                    password = service.trusted_owner.password(service.auth.credential) if trusted else box.password()
                    if password is not None:
                        service.auth.verify_password(password)
                        if service.engine.status().get('state') != 'ready':
                            service.engine.setup({'action': 'unlock', 'vault_password': password})
        except Exception:
            pass  # Never log or clear anything; the browser path can still unlock.
        time.sleep(interval)


def provision_owner_enrollment(service):
    """Trusted local operator hook, deliberately not reachable through HTTP/MCP.

    Enable only for first-run startup. The link is a secret: retrieve it through
    owner-controlled local provisioning, never through the agent bearer API.
    """
    if service.auth.credential or service.engine.status().get('account_configured', False):
        raise ValueError('Owner enrollment is only available before account setup')
    if service.auth.path is None:
        raise ValueError('Owner enrollment requires persistent private data')
    ticket = service.auth.ticket(bootstrap=True)
    target = service.auth.path.parent / 'owner-enrollment.json'
    # Exclusive creation prevents overwriting an owner-provisioned link or symlink.
    with open(target, 'x', opener=lambda p, flags: os.open(p, flags, 0o600)) as output:
        json.dump({'fragment': '#ticket=' + ticket, 'expires_in': 7*24*3600}, output)
        output.flush(); os.fsync(output.fileno())
    return target


if __name__=='__main__':
    os.umask(0o077)
    from remote_authority import OfflineEngine
    engine=(OfflineEngine if os.environ.get('MESSENGER_REMOTE_REQUIRED') == '1' else MarmotEngine)(os.environ.get('MESSENGER_DATA','/data'))
    server=ViewServer(('0.0.0.0',int(os.environ.get('MESSENGER_PORT','8765'))),engine,os.environ.get('MESSENGER_API_TOKEN',''),[x for x in os.environ.get('MESSENGER_ALLOWED_ORIGINS','').split(',') if x])
    if (os.environ.get('MESSENGER_PROVISION_OWNER_ENROLLMENT') == '1'
            and not server.auth.credential
            and not server.engine.status().get('account_configured', False)
            and server.auth.path is not None
            and not (server.auth.path.parent / 'owner-enrollment.json').exists()):
        provision_owner_enrollment(server)
    from owner_unix import start_owner_hop
    owner_hop = start_owner_hop(server)
    if server.trusted_owner.enabled or server.box_key.path is not None:
        threading.Thread(target=keep_unlocked, args=(server,), daemon=True).start()
    if server.call_door is not None:
        # Issue 445: the guests' call-only listener (no published port; only the box's own call tunnel reaches it)
        # and the sweeper that ends empty calls. Both idle while the calls switch is off.
        import call_door
        call_door.start_guests(server.call_door)
        threading.Thread(target=server.call_cloudflare.run, daemon=True, name='call-cloudflare').start()
    def stop(*_):
        threading.Thread(target=server.shutdown,daemon=True).start()
        if owner_hop: threading.Thread(target=owner_hop.shutdown,daemon=True).start()
    signal.signal(signal.SIGTERM,stop); signal.signal(signal.SIGINT,stop)
    try: server.serve_forever()
    finally:
        if owner_hop: owner_hop.server_close()
        server.server_close(); engine.lock()
