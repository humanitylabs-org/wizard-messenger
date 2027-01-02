"""Owner-only Matrix bridgev2 adapters. No account auth or network I/O on import.

Inject an authorized writer for *every* upstream mutation. In strong mode that
writer must be an external owner-controlled sender; same-host root can steal
bridge/Matrix credentials, so this module does not certify isolation.
"""
from dataclasses import dataclass
import json
from pathlib import Path
import re
import time
import threading
from urllib.parse import urlencode
from unified import fail, http
from engine import EngineError
from signed_out_login import SIGN_IN_STATES, live_logins, login_state

# LINE's pinned QR poll can outlive 150s; a short HTTP timeout is not QR expiry.
LOGIN_TIMEOUT = 620
STEP_RESPONSE_WAIT = 0.25


@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    port: int = 0
    flows: tuple = ()
    reason: str = ''

    @property
    def supported(self):
        return bool(self.port)


# Listed in real-world popularity order (Miguel, 16 Dec 2026), not alphabetically: the Accounts sheet shows them in this
# order. Networks that can't work yet ("Soon") always come after the ones you can add.
PROVIDERS = {p.id: p for p in (
    Provider('whatsapp', 'WhatsApp', 29318, ('qr', 'phone')),
    # Browser sign-in networks (bridgev2 'cookies' step): the owner signs in on the real site in Messages' own browser.
    Provider('facebook', 'Facebook Messenger', 29319, ('messenger', 'facebook')),
    Provider('instagram', 'Instagram DMs', 29330, ('instagram', 'android', 'instagram-password')),
    Provider('telegram', 'Telegram', 29317, ('qr', 'phone')),
    Provider('line', 'LINE', 29322, ('dev.highest.matrix.line.qr_login', 'dev.highest.matrix.line.email_login')),
    Provider('signal', 'Signal', 29328, ('qr',)),
    Provider('twitter', 'X', 29327, ('cookies',)),
    Provider('linkedin', 'LinkedIn', 29341, ('cookies',)),
    # Personal email/code flow, plus the browser token & cookie login (what Beeper uses; works with
    # Google/SSO workspaces where the emailed code never comes). 'app' is bot-only and stays off.
    Provider('slack', 'Slack', 29335, ('token', 'email')),
    # Google account pairing (QR was retired by Google): browser sign-in, then tap the matching emoji on the phone.
    Provider('gmessages', 'Google Messages', 29336, ('qr', 'google')),
    Provider('dots', 'ChatGPT Dots', 29349, ('cookies',)),
    Provider('kakaotalk', 'KakaoTalk', reason='No maintained compatible bridge selected; personal-account bridge support is unverified.'),
)}
# WizardOS's own Telegram application (api_id + api_hash), written into the image at build time from the repo's
# WIZARD_TELEGRAM_API_ID / WIZARD_TELEGRAM_API_HASH secrets (image.yml). Telegram needs one per app, like every
# Telegram client ships its own; with it the owner's Connect goes straight to the QR code, no my.telegram.org step.
# A build without it walks the owner through making his own keys (static/connectors.js setupTelegram).
TELEGRAM_APP = Path(__file__).parent / 'plumbing' / 'telegram-app.json'
# A build without WizardOS's keys (Miguel, 16 Dec 2026): Telegram is a normal tile whose Connect walks the owner through
# making his own app keys at my.telegram.org (about 2 minutes), then saves them and goes to Telegram's phone sign-in.
TELEGRAM_KEYS = 'Telegram asks each app for its own key. Messages shows you how to make yours (about 2 minutes).'


def telegram_app_keys(path=TELEGRAM_APP):
    """The image's own Telegram application keys, or None when this build has none."""
    from telegram_application import application_values
    try:
        return application_values(json.loads(Path(path).read_text()))
    except (OSError, ValueError, TypeError, EngineError):
        return None


MATRIX_NETWORKS = frozenset(k for k, p in PROVIDERS.items() if p.supported)
TOKEN = re.compile(r'[A-Za-z0-9_.-]{1,160}\Z')


# bridgev2 publishes BridgeName.BeeperBridgeType as m.bridge protocol.id, which is
# not always the network name (pinned upstream sources: mautrix/meta igconnector
# "instagramgo", mautrix/slack "slackgo", beeper/line
# "github.com/highesttt/matrix-line-messenger"). Explicit allowlist only.
PROTOCOL_IDS = {
    'telegram': 'telegram',
    'whatsapp': 'whatsapp',
    'signal': 'signal',
    'slack': 'slack', 'slackgo': 'slack',
    'instagram': 'instagram', 'instagramgo': 'instagram',
    'line': 'line', 'github.com/highesttt/matrix-line-messenger': 'line',
    'facebook': 'facebook', 'facebookgo': 'facebook',
    'twitter': 'twitter', 'linkedin': 'linkedin', 'gmessages': 'gmessages',
    'chatgpt-dots': 'dots', 'dots': 'dots',
}
SERVER = 'messenger.internal'


def room_network(state):
    """Reject ambiguous bridge metadata; never classify by display name.

    Every bridge-info event must name an allowlisted protocol and be sent by
    that network's own bridge bot (@<network>bot:messenger.internal)."""
    values = set()
    for e in state:
        if e.get('type') not in ('m.bridge', 'uk.half-shot.bridge'):
            continue
        protocol = (e.get('content') or {}).get('protocol') or {}
        protocol_id = protocol.get('id') if isinstance(protocol, dict) else None
        network = PROTOCOL_IDS.get(protocol_id) if isinstance(protocol_id, str) else None
        if network not in MATRIX_NETWORKS or e.get('sender') != '@%sbot:%s' % (network, SERVER):
            return None
        values.add(network)
    return next(iter(values)) if len(values) == 1 else None


def _escape_localpart(value):
    """mautrix-go id.EncodeUserLocalpart: A-Z -> _a-z, '_' -> '__', other bytes
    outside [a-z0-9._+-] -> =xx (lowercase hex of each UTF-8 byte)."""
    out = []
    for b in str(value).encode('utf-8'):
        c = chr(b)
        if 'A' <= c <= 'Z':
            out.append('_' + c.lower())
        elif c == '_':
            out.append('__')
        elif c in '-.+' or '0' <= c <= '9' or 'a' <= c <= 'z':
            out.append(c)
        else:
            out.append('=%02x' % b)
    return ''.join(out)


def ghost_mxid(network, user_id):
    """Ghost for a remote user ID under appservice.username_template '<net>_{{.}}'."""
    if network not in MATRIX_NETWORKS or not isinstance(user_id, (str, int)) or isinstance(user_id, bool) or str(user_id) == '':
        return None
    return '@%s_%s:%s' % (network, _escape_localpart(user_id), SERVER)


# Issue 562: a signed-in account that isn't CONNECTED is one of three things for the owner, in the bridge's own state
# words (mautrix bridgev2 BridgeState.state_event). A bridge reconnecting by itself is not something to fix.
RECONNECTING_STATES = ('', 'CONNECTING', 'BACKFILLING', 'TRANSIENT_DISCONNECT')
# Issue 572: bridge error codes whose own message is written for another app; Messenger says what the owner does here.
STATE_WORDS = {
    'line-e2ee-key-missing': "LINE can't unlock new messages: its encryption keys on this box are out of date. "
                             'Sign in to LINE again and type the PIN shown here into LINE on your phone.',
}


def _own_words(said):
    """The bridge's message, with directions meant for Beeper (beeper/line says 'Click Reconnect in Beeper') pointed here."""
    said = re.sub(r'\s*Click Reconnect in Beeper to reconnect (\w+)\.', r' Sign in to \1 again.', said)
    return re.sub(r'\bin Beeper\b', 'in Messages', said)


def login_condition(label, states):
    """{'connection', 'message'} for the owner from the bridge state of each signed-in login (none of them CONNECTED).

    connection: 'signin' (the network signed the account out), 'reconnecting' (the bridge is retrying by itself and
    fetches what it missed once back) or 'not_receiving' (stuck: anything else, e.g. UNKNOWN_ERROR). The message is
    the bridge's own human words when it gave some, cut to one line."""
    states = [s if isinstance(s, dict) else {} for s in states] or [{}]
    events = [str(s.get('state_event') or '') for s in states]
    worst = next((i for i, e in enumerate(events) if e in SIGN_IN_STATES), None)
    if worst is None:
        worst = next((i for i, e in enumerate(events) if e not in RECONNECTING_STATES), 0)
    event, said = events[worst], states[worst].get('message')
    said = _own_words(' '.join(said.split()))[:160] if isinstance(said, str) else ''
    said = STATE_WORDS.get(str(states[worst].get('error') or ''), said)
    if event in SIGN_IN_STATES:
        return {'connection': 'signin', 'message': said or '%s signed this account out. Sign in again.' % label}
    if event in RECONNECTING_STATES:
        why = (said.rstrip('.') + '. ') if said else ''
        return {'connection': 'reconnecting', 'message': '%sReconnecting to %s by itself; messages that came in meanwhile follow once it is back.' % (why, label)}
    why = (': ' + said.rstrip('.')) if said else ''
    return {'connection': 'not_receiving', 'message': 'Not receiving %s messages%s. Sign in again to restart it.' % (label, why)}


def own_ghost(network, login_id):
    """The owner's own ghost from a provisioning /whoami login id.

    Login and user IDs coincide for the pinned whatsapp, meta, telegram, signal and
    LINE connectors; mautrix/slack's MakeUserLoginID keeps case but MakeUserID
    lowercases ("TEAM-USER" -> "team-user")."""
    if not isinstance(login_id, (str, int)) or isinstance(login_id, bool):
        return None
    login_id = str(login_id)
    return ghost_mxid(network, login_id.lower() if network == 'slack' else login_id)


def ghost_network(user):
    """Network of a bridged ghost MXID, or None (bots and foreign servers excluded)."""
    match = re.fullmatch(r'@([a-z]+)_.+:' + re.escape(SERVER), user or '')
    return match.group(1) if match and match.group(1) in MATRIX_NETWORKS else None


SOURCE_TYPES = ('cookie', 'local_storage', 'request_header', 'request_body', 'special')


def cookie_step(params):
    """Sanitized bridgev2 LoginCookiesParams for the owner's paste form."""
    params = params if isinstance(params, dict) else {}
    url = params.get('url') if isinstance(params.get('url'), str) else ''
    out = {'url': url if re.fullmatch(r'https://[A-Za-z0-9.-]+(/[^\s"<>]*)?', url or '') else '', 'fields': []}
    for f in (params.get('fields') or [])[:16]:
        if not isinstance(f, dict) or not isinstance(f.get('id'), str) or not TOKEN.fullmatch(f['id']):
            continue
        sources = []
        for src in (f.get('sources') or [])[:8]:
            if isinstance(src, dict) and src.get('type') in SOURCE_TYPES and isinstance(src.get('name'), str) and len(src['name']) <= 120:
                sources.append({'type': src['type'], 'name': src['name']})
        out['fields'].append({'id': f['id'], 'required': f.get('required') is not False, 'sources': sources})
    return out


class Connectors:
    def __init__(self, root, owner='@owner:messenger.internal', reader=http,
                 writer=None, ensure_owner=None):
        self.root, self.owner = Path(root), owner
        self.reader, self.writer, self.ensure_owner = reader, writer, ensure_owner
        self.pending = {}
        self.telegram_resume = None
        self._lock = threading.RLock()
        self._jobs = {}
        self._starting = set()
        self.account_health = None  # bridge_health.BridgeHealth, set by ConnectorInbox (issue 540)
        self.peer_reads = None  # read_receipts.PeerReads, set by ConnectorInbox (issue 997)
        self.leaving = None  # disconnect.Disconnector, set by ConnectorInbox (issue 967)
        self.linked = None  # signed_out_login.Linked, set by ConnectorInbox (wizard-os issue 1930)
        self.after_sign_in = None  # set by ConnectorInbox: a finished sign-in re-asks which logins are signed out (issue 773)
        self.telegram_app = TELEGRAM_APP

    def provider(self, network):
        if network not in PROVIDERS:
            fail('unknown_network', 'Unknown network', 404)
        return PROVIDERS[network]

    def config(self, network):
        p = self.provider(network)
        if not p.supported:
            fail('unsupported_network', p.reason, 409)
        try:
            conf = json.loads((self.root / 'connectors.json').read_text())[network]
            token = json.loads((self.root / 'connector-secrets.json').read_text())[network]['provisioning']
            if conf.get('enabled') is not True or not isinstance(token, str) or len(token) < 16:
                raise ValueError()
            # Operator-controlled configuration, never a URL supplied by a request.
            return conf['url'], token
        except (OSError, ValueError, KeyError, TypeError):
            fail('connector_not_configured', p.label + ' is disabled or missing private provisioning configuration', 409)

    def request(self, network, path, method='GET', body=None, txn_id='', query=None, timeout=15):
        base, token = self.config(network)
        # Extra query fields are for reads only (picker search); writes keep the sender's fixed shape.
        query = {**((query or {}) if method == 'GET' else {}), 'user_id': self.owner}
        if txn_id:
            query['txn_id'] = txn_id
        path = '/_matrix/provision/v3' + path + '?' + urlencode(query)
        if method != 'GET':
            if self.writer is None:
                fail('sender_required', 'An authorized owner sender is required for network writes', 403)
            # The sender must enforce actor, approval, destination and intent itself.
            return self.writer(network=network, base=base, path=path,
                               method=method, body=body, token=token,
                               timeout=LOGIN_TIMEOUT if path.startswith('/_matrix/provision/v3/login/step/') else 65)
        return self.reader(base, path, method, body, token, timeout)

    def signed_in(self, network):
        """A finished sign-in: earlier refusals (issue 540) no longer say anything about this account."""
        if self.account_health is not None:
            self.account_health.signed_in(network)
        if callable(self.after_sign_in):
            self.after_sign_in(network)

    def status(self, network):
        p = self.provider(network)
        base = {'network': network, 'label': p.label, 'supported': p.supported,
                'state': 'unsupported' if not p.supported else 'not_configured',
                'message': p.reason, 'flows': [], 'logins': [],
                'capabilities': {'transport': 'matrix' if p.supported else None,
                                 'login_adapter': p.supported,
                                 'writer_configured': self.writer is not None,
                                 'bridge_live': False,
                                 'account_connected': False,
                                 'live_parity_verified': False,
                                 'external_sender_required_for_strong_mode': True}}
        if not p.supported:
            return base
        if network == 'telegram' and not self.telegram_ready():
            # No keys of the owner's and none in this build: a normal tile whose Connect opens the guided key setup
            # (static/connectors.js setupTelegram), never "Soon" and never an error.
            base.update(state='not_configured', needs_keys=True, message=TELEGRAM_KEYS)
            return base
        try:
            self.config(network)
            result = self.request(network, '/whoami')
            logins = live_logins(result.get('logins') or [])
            if self.linked is not None:
                self.linked.keep(network, logins)
            # Existing credentials aren't proof the remote account is connected.
            connected = any(login_state(l) == 'CONNECTED' for l in logins)
            # Issue 540: CONNECTED is the bridge's word; a network refusing every request for the account is not working.
            refused = self.account_health.refused(network) if connected and self.account_health is not None else None
            if refused:
                connected = False
                base.update(message=refused['reason'], refused={'since': refused['since'], 'last': refused['last']})
            base['capabilities'].update(bridge_live=True, account_connected=connected)
            if connected:
                base['connection'] = 'connected'
            elif logins and not refused:
                base.update(login_condition(p.label, [l.get('state') or l for l in logins]))
            base.update(state='connected' if connected else ('degraded' if logins else 'disconnected'),
                        flows=[{'id': f['id'], 'name': f.get('name', f['id'])} for f in result.get('login_flows', []) if f.get('id') in p.flows],
                        logins=[{'id': l.get('id'), 'name': l.get('name'), 'state': (l.get('state') or {}).get('state_event', l.get('state_event'))} for l in logins])
            if logins and self.peer_reads is not None:
                base['read_receipts'] = self.peer_reads.health(network)
        except EngineError as e:
            if e.code != 'connector_not_configured':
                linked = self.linked.logins(network) if self.linked is not None else []
                if linked:  # wizard-os issue 1930: a restarting bridge is not an account that is gone
                    base.update(state='degraded', connection='reconnecting', logins=linked,
                                message='The %s part of Messages is not answering. Messages keeps trying; what came in meanwhile follows once it is back.' % p.label)
                else:
                    base.update(state='unavailable', message='Private bridge unavailable')
        return base

    def signing_in(self, network):
        """Is the owner in the middle of a sign-in to this network?"""
        with self._lock:
            pending = self.pending.get(network)
            return network in self._starting or bool(pending and pending[0] > time.monotonic())

    def telegram_ready(self):
        """Telegram can connect: already set up on this box (the owner's or WizardOS's keys), or this build carries
        WizardOS's keys for Connect to apply."""
        try:
            self.config('telegram')
            return True
        except EngineError:
            return telegram_app_keys(self.telegram_app) is not None

    def enable_telegram(self):
        """Connect on a fresh box: apply WizardOS's own Telegram application keys (the same first-time, retry-safe
        write as the owner's own keys), which starts the dormant bridge. Never replaces keys a box already has."""
        try:
            self.config('telegram')
            return {'enabled': True, 'network': 'telegram'}
        except EngineError:
            pass
        keys = telegram_app_keys(self.telegram_app)
        if keys is None:
            # The owner makes his own keys in the guided setup, which saves them through /api/view/telegram/application.
            fail('telegram_keys_needed', TELEGRAM_KEYS, 409)
        from telegram_application import configure_application
        with self._lock:
            configure_application(self.root.parent, keys)
        return {'enabled': True, 'network': 'telegram'}

    def health(self):
        """Local/dormant status only: does not start workers or contact a bridge."""
        states = {}
        for network, p in PROVIDERS.items():
            try:
                self.config(network)
                states[network] = 'configured_unprobed'
            except EngineError:
                states[network] = 'not_configured' if p.supported else 'unsupported'
        return {'state': 'ok', 'account_authentication_attempted': False, 'providers': states}

    def remember(self, network, result):
        if not isinstance(result, dict) or result.get('type') not in ('user_input', 'display_and_wait', 'complete', 'cookies', 'webauthn', 'client_http'):
            fail('unsupported_login_step', 'This upstream login step requires a newer owner UI', 409)
        # Never persist submitted fields, login tokens or QR provisioning data.
        if result['type'] == 'complete':
            self.pending.pop(network, None)
            self.signed_in(network)
        else:
            values = [result.get(k) for k in ('login_id', 'step_id', 'type')]
            if not all(isinstance(v, str) and TOKEN.fullmatch(v) for v in values):
                fail('invalid_upstream_step', 'Invalid upstream login step', 502)
            txn_id = result.get('txn_id', '')
            if txn_id and (not isinstance(txn_id, str) or not TOKEN.fullmatch(txn_id)):
                fail('invalid_upstream_step', 'Invalid upstream login transaction', 502)
            self.pending[network] = (time.monotonic() + 900, tuple(values), txn_id)
        if network == 'telegram':
            self.telegram_resume = None if result['type'] == 'complete' else (time.monotonic() + 900, dict(result))
        # Only the owner's authenticated, no-store view receives this short-lived data.
        allowed = ('login_id', 'step_id', 'txn_id', 'type', 'instructions', 'user_input', 'display_and_wait')
        if result['type'] == 'cookies':
            # The owner signs in on the real site in his own browser and pastes the named values here.
            # Only the sign-in page and the value names leave the bridge; never its scripts or URL patterns.
            return {**{k: result[k] for k in ('login_id', 'step_id', 'txn_id', 'type', 'instructions') if k in result},
                    'cookies': cookie_step(result.get('cookies'))}
        if result['type'] in ('webauthn', 'client_http'):
            # Do not expose challenge URLs, cookies, scripts or arbitrary HTTP requests.
            return {**{k: result[k] for k in ('login_id', 'step_id', 'txn_id') if k in result},
                    'type': 'challenge', 'challenge': result['type']}
        return {k: result[k] for k in allowed if k in result}

    def advance(self, network, pending, values, fields, txn_id):
        """One upstream submission, short owner HTTP polls; no secret replay.

        Pinned bridgev2 executes the step independently of the HTTP waiter. Keep
        that waiter alive past LINE's phone poll, without holding the browser or
        proxy socket open. Cancellation invalidates locally before remote I/O.
        """
        with self._lock:
            if self.pending.get(network) is not pending:
                fail('invalid_step', 'This login was cancelled or replaced; start again', 409)
            job = self._jobs.get(network)
            if job is None:
                job = {'done': threading.Event(), 'pending': pending}
                self._jobs[network] = job
                fields = dict(fields)
                def run():
                    try:
                        job['result'] = self.request(network, '/login/step/' + '/'.join(values), 'POST', fields, txn_id)
                    except EngineError as error:
                        job['error'] = (error.code, error.message, error.status)
                    except Exception:
                        job['error'] = ('connector_failed', 'Private bridge login failed; start again', 502)
                    finally:
                        fields.clear()
                        job['done'].set()
                threading.Thread(target=run, daemon=True, name='connector-login').start()
            elif job['pending'] is not pending:
                fail('invalid_step', 'This login step was replaced; start again', 409)
        job['done'].wait(STEP_RESPONSE_WAIT)
        with self._lock:
            if self.pending.get(network) is not pending:
                fail('invalid_step', 'This login was cancelled or replaced; start again', 409)
            if not job['done'].is_set():
                return {'type': 'pending', 'login_id': values[0], 'step_id': values[1],
                        'step_type': values[2], 'txn_id': txn_id}
            if self._jobs.get(network) is not job:
                fail('invalid_step', 'This login step was already consumed', 409)
            if 'error' in job:
                # Keep only the terminal error until cancel/restart, so a browser
                # retry cannot accidentally submit credentials to a failed process.
                fail(*job['error'])
            self._jobs.pop(network, None)
            return self.remember(network, job['result'])

    # Browser sign-in (browser_signin.py) needs the bridge's full cookies step (page script, URL pattern),
    # which never leaves the server: these return (raw, sanitized) and keep the usual pending bookkeeping.
    def raw_start(self, network, flow):
        p = self.provider(network)
        if flow not in p.flows:
            fail('invalid_flow', 'Unsupported login flow')
        self.config(network)
        previous = self.pending.get(network)
        if previous:
            try:
                self.dispatch('POST', [network, 'cancel'], {'login_id': previous[1][0]})
            except EngineError:
                pass
        if self.ensure_owner:
            self.ensure_owner()
        raw = self.request(network, '/login/start/' + flow, 'POST', {})
        with self._lock:
            return raw, self.remember(network, raw)

    def raw_step(self, network, fields):
        pending = self.pending.get(network)
        if not pending or pending[0] < time.monotonic() or pending[1][2] != 'cookies':
            fail('invalid_step', 'This login has ended; start again', 409)
        raw = self.request(network, '/login/step/' + '/'.join(pending[1]), 'POST', dict(fields), pending[2])
        with self._lock:
            if self.pending.get(network) is not pending:
                fail('invalid_step', 'This login was cancelled or replaced; start again', 409)
            return raw, self.remember(network, raw)

    def enable(self, network):
        if network == 'telegram':
            return self.enable_telegram()
        if not self.provider(network).supported:
            fail('invalid_network', 'This network is not available yet', 409)
        from unified_setup import write
        with self._lock:
            try:
                path = self.root / 'connectors.json'
                configs = json.loads(path.read_text())
                folder = self.root.parent / network
                if not (folder / 'config.yaml').is_file() or network not in configs:
                    raise ValueError()
                if network == 'line':
                    token = json.loads((self.root / 'connector-secrets.json').read_text())[network]['provisioning']
                    if not isinstance(token, str) or len(token) < 16 or not configs[network].get('url'):
                        raise ValueError()
                configs[network]['enabled'] = True
                write(path, configs)
                (folder / 'configured').touch(mode=0o600)
            except (OSError, ValueError, KeyError, TypeError):
                fail('connector_not_configured', 'Bridge installation is incomplete', 409)
        return {'enabled': True, 'network': network}

    def dispatch(self, method, suffix, payload):
        """Mount AFTER existing owner auth, CSRF/origin and agent-mode checks.

        GET /api/unified/connectors; GET .../<network>/status;
        POST .../<network>/{start,step,cancel,disconnect}.
        """
        if suffix == [] and method == 'GET':
            providers = [self.status(n) for n in PROVIDERS]
            if self.telegram_resume and self.telegram_resume[0] > time.monotonic():
                next(p for p in providers if p['network'] == 'telegram')['pending_login'] = self.telegram_resume[1]
            return {'providers': providers}
        if len(suffix) != 2:
            fail('not_found', 'Unknown connector route', 404)
        network, action = suffix
        p = self.provider(network)
        if method == 'GET' and action == 'status':
            return self.status(network)
        if method != 'POST':
            fail('not_found', 'Unknown connector route', 404)
        if not isinstance(payload, dict):
            fail('invalid_input', 'Expected an object')
        if action == 'enable':
            if self.writer is None:
                fail('sender_required', 'An authorized owner sender is required', 403)
            return self.enable(network)
        # Gate before owner bootstrap, which itself may mutate Matrix.
        self.config(network)
        if self.writer is None:
            fail('sender_required', 'An authorized owner sender is required for network writes', 403)
        if action == 'start':
            flow = payload.get('flow')
            if not isinstance(flow, str) or flow not in p.flows:
                fail('invalid_flow', 'Unsupported login flow')
            if self.leaving is not None:
                self.leaving.ready_for_sign_in(network)
            with self._lock:
                if network in self._starting:
                    fail('login_in_progress', 'A login is already starting. Wait before trying again.', 409)
                self._starting.add(network)
                previous = self.pending.get(network)
            try:
                if previous:
                    # A refresh can lose the browser's process ID. Retire that
                    # exact process before creating another, never orphan it.
                    try:
                        self.dispatch('POST', [network, 'cancel'], {'login_id': previous[1][0]})
                    except EngineError as error:
                        if error.code not in ('login_expired', 'login_cancelled'):
                            raise
                if self.ensure_owner:
                    self.ensure_owner()
                result = self.request(network, '/login/start/' + flow, 'POST', {})
                with self._lock:
                    return self.remember(network, result)
            finally:
                with self._lock:
                    self._starting.discard(network)
        if action == 'step':
            values = tuple(payload.get(k) for k in ('login_id', 'step_id', 'type'))
            pending = self.pending.get(network)
            if pending and pending[0] < time.monotonic():
                fail('login_expired', 'This login has expired. Start a new login.', 409)
            if not pending or pending[1] != values:
                fail('invalid_step', 'Start or resume the current owner login first', 409)
            if values[2] not in ('user_input', 'display_and_wait', 'cookies'):
                fail('unsupported_login_challenge', 'This verification requires a secure browser integration not available here. Finish verification in the provider app, then start again.', 409)
            fields = payload.get('fields', {})
            if not isinstance(fields, dict) or len(fields) > 16 or not all(isinstance(k, str) and TOKEN.fullmatch(k) and isinstance(v, str) and len(v) <= 16384 for k, v in fields.items()):
                fail('invalid_step', 'Invalid login input')
            txn_id = pending[2]
            if txn_id and payload.get('txn_id') != txn_id:
                fail('invalid_step', 'Login transaction changed; use the current step', 409)
            return self.advance(network, pending, values, fields, txn_id)
        if action == 'cancel':
            if network == 'telegram':
                self.telegram_resume = None
            pending = self.pending.get(network)
            if not pending or payload.get('login_id') != pending[1][0]:
                fail('invalid_step', 'No matching login', 409)
            with self._lock:
                if self.pending.get(network) is not pending:
                    fail('invalid_step', 'This login was replaced', 409)
                self.pending.pop(network, None)
                self._jobs.pop(network, None)
            return self.request(network, '/login/cancel/' + pending[1][0], 'POST', {})
        if action == 'disconnect':
            with self._lock:
                self.pending.pop(network, None)
                self._jobs.pop(network, None)
            return self.leaving.disconnect(network)
        fail('not_found', 'Unknown connector route', 404)
