"""Owner-only bridge adapter, extending the live shared inbox algorithms.

Extra networks (Slack, LINE, Instagram) reuse the shared send/upload/react paths;
this class adds provider classification, DM naming from the other participant,
own-name learning and silent first-discovery history import.
"""
from unified import *
from connectors import Connectors, MATRIX_NETWORKS, PROVIDERS, room_network, own_ghost
import signed_out_login
from send_again import SendAgain
from unified import dm_label, dm_more, label_kind, label_rank, masked_number, pretty_number, topic_number, MXC
import synapse_postgres
from bridge_health import BridgeHealth
from disconnect import Disconnector

# Cached room_meta written before this version may have dropped a bridged room
# (protocol.id aliases): re-read room state once for those.
META_VERSION = 5  # 4: exact joined-member IDs for identity-safe mention autocomplete; 5: portal + receiver login (762)
# Bridged history (bridgev2 backfill on stock Synapse) arrives through /sync with
# its original timestamps; only recent lines may notify.
LIVE_WINDOW_MS = 15 * 60 * 1000
# Issue 401: one-to-one chats still on a stand-in title are re-read this often (only those, at most a batch a pass).
DM_REPAIR_EVERY = 15 * 60
DM_REPAIR_BATCH = 40
# A one-to-one chat titled with a number is rechecked at most this often (the bridge may learn a name later).
DM_NUMBER_EVERY = 60 * 60
# Bridges that look a contact up by its own id from their local store (GET resolve_identifier/<id>): the ghost's
# localpart without the network prefix. Signal ghosts are @signal_<ACI uuid> (MakeUserID = aci.String()).
# WhatsApp (issue 539): contacts under a privacy ID are ghosts @whatsapp_lid-<digits>; mautrix-whatsapp resolves
# `lid-<digits>` from its own store (LID map + contacts: push name, else the real number), with no call to WhatsApp.
RESOLVE_BY_ID = {'signal': re.compile(r'@signal_([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}):messenger\.internal'),
                 'whatsapp': re.compile(r'@whatsapp_(lid-\d+):messenger\.internal')}


def dm_sources(state, room_name, channel, members, other, own):
    """Which title sources a one-to-one chat has and what kind each is (issue 401's naming report). Only kinds
    (absent, empty, number, raw, standin, own, name) are kept, never a name or a number."""
    topic = next(((e.get('content') or {}).get('topic') for e in state if e.get('type') == 'm.room.topic'), None)
    names = next(((e.get('content') or {}).get('name') for e in state if e.get('type') == 'm.room.name'), None)
    return {'room_name': label_kind(names, own), 'channel': label_kind(channel.get('displayname'), own),
            'peers': [label_kind((e.get('content') or {}).get('displayname'), own) for e in members],
            'others': ['%s:%s' % ((e.get('content') or {}).get('membership') or '?', label_kind((e.get('content') or {}).get('displayname'), own))
                       for e in state if e.get('type') == 'm.room.member' and other(e.get('state_key'))
                       and (e.get('content') or {}).get('membership') != 'join'],
            'topic': 'number' if topic_number(topic) else ('present' if isinstance(topic, str) and topic.strip() else 'absent')}


def contact_label(entry, own, pretty=True):
    """A title from the bridge's own contact entry (provisioning /contacts): its name, else a username, else the
    number (tel:), never a stand-in or the owner's own name."""
    if not isinstance(entry, dict):
        return None
    ids = [i for i in entry.get('identifiers') or [] if isinstance(i, str) and ':' in i]
    found = [entry.get('name')] + [i.split(':', 1)[1] for i in ids if not i.startswith('tel:')] + \
            [i.split(':', 1)[1] for i in ids if i.startswith('tel:')]
    for rank in (2, 1):
        for name in found:
            if label_rank(name, own) == rank:
                return pretty_number(name.strip()) if pretty else name.strip()
    return None


def contact_phone(entry):
    """The number in a bridge contact entry or lookup answer (its tel: identifier), else None (issue 539)."""
    if not isinstance(entry, dict):
        return None
    for ident in entry.get('identifiers') or []:
        if isinstance(ident, str) and ident.startswith('tel:') and label_rank(ident[4:], ()) == 1:
            return pretty_number(ident[4:].strip())
    return None
# WhatsApp fetches a contact's profile photo once, when the bridge first meets them. If that one request
# fails the bridge stores the photo as unknown and does not ask again until something else resyncs that
# contact, so the chat keeps its initials although WhatsApp has a photo (Parinda, 31 Oct 2026). The
# bridge's own `sync contacts` command retries exactly the unknown photos. Messenger asks for it while a
# chat on that network still has no picture: soon after a new one shows up, then backing off, because most
# missing pictures belong to people who hide theirs (the bridge remembers those and does not refetch).
PICTURE_RETRY_COMMANDS = {'whatsapp': 'sync contacts'}
PICTURE_RETRY_FIRST, PICTURE_RETRY_MIN, PICTURE_RETRY_MAX = 600, 6 * 3600, 7 * 86400
# Issue 763: the bridges name contacts with the owner's saved (address-book) name first
# (plumbing/<network>-template.json displayname_template). Contacts the bridge named under an older rule keep that
# name until it resyncs them, so once per rule Messenger asks the bridge to rename all of them with its own
# `sync contacts` (read from its local store). Bump the rule to ask again after the template changes.
NAME_RULE = {'whatsapp': ('763', 'sync contacts')}
# After that resync, the bridge's saved-contact list (provisioning GET /contacts: WhatsApp lists only contacts with
# an address-book name) names each matching chat and its person (also a merged person).
SAVED_NAMES_AFTER = 600
HISTORY_PAGES, HISTORY_PAGE = 5, 100


RECHECK_OUT = 30  # issue 773: seconds between /whoami questions while a login is known signed out


class ConnectorInbox(UnifiedInbox):
    def __init__(self, data, engine, sender=None):
        self._picture_skip = set()
        self.management_rooms = {}
        self.reads_retry_at = 0.0  # issue 997: when catch_up_reads may ask the homeserver again
        self.signed_out_checked = {}  # issue 773: network -> when learn_me last asked a signed-out login's bridge
        super().__init__(data, engine)
        self.importing = set()
        self.import_slots = threading.Semaphore(2)
        # Issue 451: once Synapse runs on Postgres, a new chat brings up to 1000 messages.
        more = synapse_postgres.history(data) if data else None
        self.history_pages = more['import_pages'] if more else HISTORY_PAGES
        self.history_sync = False  # tests: import inline
        self.sender = sender
        self.connectors = Connectors(self.root, self.owner, writer=sender,
                                     ensure_owner=self.matrix_token)
        # Issue 540: each bridge's folder sits next to unified/; its error lines say when the network refuses the account.
        self.connectors.account_health = BridgeHealth(Path(self.root).parent, self.store.latest_incoming)
        # Issue 997: each account's row says when a read receipt was last heard.
        self.peer_reads.bridge_lost = self.connectors.account_health.lost_reads
        self.connectors.peer_reads = self.peer_reads
        # Issue 773: a finished sign-in makes the next signed-out check ask the bridge at once.
        self.connectors.after_sign_in = self.signed_in_again
        self.disconnector = Disconnector(self)  # issue 967
        self.connectors.leaving = self.disconnector
        self.connectors.linked = signed_out_login.Linked(self.store)
        self.send_again = SendAgain(self)  # wizard-os issue 1930

    def start(self):
        super().start()
        self.disconnector.start()  # a disconnect that a restart cut short
        self.send_again.start()

    def mx(self, path, method='GET', body=None, timeout=15):
        if method == 'GET':
            # No implicit registration from a read. Bootstrap is owner-only.
            token = self.store.get('matrix_token')
            if not token:
                fail('owner_bootstrap_required', 'Owner must initialize the private Matrix account', 409)
            return http(self.matrix, '/_matrix/client/v3' + path, method, body, token, timeout)
        if self.sender is None:
            fail('sender_required', 'An authorized owner sender is required for network writes', 403)
        return self.sender(network='matrix', base=self.matrix,
                           path='/_matrix/client/v3' + path, method=method,
                           body=body, token=self.store.get('matrix_token'), timeout=timeout)

    def matrix_token(self):
        # Register/login is also a write; do not bypass the isolated sender.
        token = self.store.get('matrix_token')
        if not token:
            if self.sender is not None and hasattr(self.sender, 'bootstrap'):
                return self.sender.bootstrap(self)
            fail('owner_bootstrap_required', 'Initialize Matrix on the owner-controlled sender and provision its read capability separately', 409)
        return token

    def trusted_inviter(self, sender):
        if not sender.endswith(':messenger.internal'):
            return False
        for network in MATRIX_NETWORKS:
            try:
                self.connectors.config(network)
            except EngineError:
                continue
            if sender.startswith('@' + network + '_') or sender == '@' + network + 'bot:messenger.internal':
                return True
        return False

    def dispatch(self, method, path, payload, query=None, raw=None):
        parts = [unquote(p) for p in path.split('?')[0].strip('/').split('/')]
        if parts[:4] == ['api', 'unified', 'connectors', 'browser']:
            # Owner-only live sign-in in the Wizard Browser (no agent capability maps here).
            if getattr(self, 'browser_signin', None) is None:
                from browser_signin import BrowserSignIn
                self.browser_signin = BrowserSignIn(self.connectors)
            return self.browser_signin.dispatch(method, parts[4:], payload, query or {})
        if parts[:3] == ['api', 'unified', 'connectors']:
            return self.connectors.dispatch(method, parts[3:], payload)
        if parts[:3] == ['api', 'unified', 'telegram']:
            result = self.connectors.dispatch(method, ['telegram'] + parts[3:], payload)
            if method == 'GET' and parts[3:] == ['status']:
                pending = self.connectors.telegram_resume
                result['pending_login'] = pending[1] if pending and pending[0] > time.monotonic() else None
            return result
        return super().dispatch(method, path, payload, query, raw)

    def telegram_status(self):
        # General status is available to a machine key: never include pending QR
        # provisioning data, even when the owner is currently linking a device.
        status = self.connectors.status('telegram')
        # Keep Telegram profile fields used by live My QR codes suggestions.
        if status['state'] not in ('not_configured', 'unavailable'):
            try:
                status['logins'] = self.connectors.request('telegram', '/whoami').get('logins') or []
            except EngineError:
                pass
        return status

    def provision(self, path, method='GET', body=None, query=None, timeout=15):
        # Preserve the legacy Telegram routes, but all writes use the sender.
        return self.connectors.request('telegram', path, method, body, query=query, timeout=timeout)

    def room_meta(self, room, data):
        """Room kind/label/member names, cached; full state is fetched only for new rooms or state changes."""
        meta = self.rooms.get(room)
        if meta is None:
            with self.store.db() as db:
                row = db.execute('SELECT json FROM room_meta WHERE room=?', (room,)).fetchone()
            meta = json.loads(row[0]) if row else None
        events = (data.get('state', {}).get('events') or []) + [e for e in data.get('timeline', {}).get('events', []) if 'state_key' in e]
        fresh = meta is not None and 'network' in meta and (meta['network'] or meta.get('v', 0) >= META_VERSION) and (not meta['network'] or meta.get('v', 0) >= META_VERSION)
        if fresh and not any(e.get('type') in self.META_TYPES for e in events):
            self.rooms[room] = meta
            return meta
        prior = meta or {}
        state = self.mx(self.room(room) + '/state')
        info = next((e['content'] for e in state if e['type'] in ('m.bridge', 'uk.half-shot.bridge')), None)
        network = room_network(state)
        meta = {'network': network, 'telegram': network == 'telegram', 'v': META_VERSION}
        if meta['network']:
            channel = info.get('channel', {})
            bot = '@' + network + 'bot:messenger.internal'
            joined = [e for e in state if e['type'] == 'm.room.member' and e.get('content', {}).get('membership') == 'join']
            # The owner's own ghost (no double puppeting yet) is not another participant.
            other = lambda user: user not in (self.owner, bot) and not self.is_me(user)
            members = [e for e in joined if other(e.get('state_key'))]
            # bridgev2 emits room_type in bridge info; fallback counts real participants.
            room_type = info.get('com.beeper.room_type.v2') or channel.get('fi.mau.' + network + '.type') or info.get('com.beeper.room_type')
            meta['space'] = any(e['type'] == 'm.room.create' and e.get('content', {}).get('type') == 'm.space' for e in state) or room_type in ('space', 'personal_filtering_space')
            meta['kind'] = 'person' if room_type in ('dm', 'private') or (room_type is None and len(members) == 1) else 'group'
            meta['room_type'] = room_type if isinstance(room_type, str) else None
            meta['joined'] = [e.get('state_key') for e in joined]
            meta['names'] = {e.get('state_key'): (e.get('content') or {}).get('displayname') for e in state if e['type'] == 'm.room.member' and (e.get('content') or {}).get('displayname')}
            if network == 'whatsapp' and isinstance(channel.get('id'), str):
                meta['channel_id'] = channel['id']  # the portal jid: tells the Status Broadcast chat apart
            # Issue 762: the portal and the login that owns this room (a signed-out login's room is never sent into).
            meta['portal'] = channel.get('id') if isinstance(channel.get('id'), str) else ''
            meta['receiver'] = channel.get('fi.mau.receiver') if isinstance(channel.get('fi.mau.receiver'), str) else ''
            # Profile pictures the bridges already copy in (mxc URIs stay on the box; the view gets them through a proxy).
            meta['avatars'] = {e.get('state_key'): (e.get('content') or {}).get('avatar_url') for e in joined if MXC.fullmatch((e.get('content') or {}).get('avatar_url') or '')}
            room_pic = next(((e.get('content') or {}).get('url') for e in state if e['type'] == 'm.room.avatar'), None)
            if not (isinstance(room_pic, str) and MXC.fullmatch(room_pic)):
                room_pic = None
            if meta['kind'] == 'person' and not room_pic and len(members) == 1:
                room_pic = meta['avatars'].get(members[0].get('state_key'))
            meta['avatar'] = room_pic
            label = next((e['content'].get('name') for e in state if e['type'] == 'm.room.name'), None) or channel.get('displayname')
            # A DM is titled by the other participant (name, else number), never the owner (issue 401: one rule).
            own = self.store.own_names()
            peer = self.peer_name(network, members) if meta['kind'] == 'person' else None
            if meta['kind'] == 'person' and not peer and prior.get('kind') == 'person' and isinstance(prior.get('peer_name'), str):
                peer = prior['peer_name']  # named by the bridge's contact entry or lookup earlier (see better_name)
            if peer:
                meta['peer_name'] = peer
                own = own - {peer}
            if meta['kind'] == 'person' and isinstance(prior.get('peer_phone'), str):
                meta['peer_phone'] = prior['peer_phone']  # the number the bridge gave earlier (issue 539)
            meta['label'] = dm_label(meta['kind'], label, [(e.get('content') or {}).get('displayname') for e in members],
                                     own, PROVIDERS[network].label + ' conversation', dm_more(state, other))
            if meta['kind'] == 'person':
                meta['sources'] = dm_sources(state, label, channel, members, other, own)
        old = self.rooms.get(room)
        if old is None:
            with self.store.db() as db:
                row = db.execute('SELECT json FROM room_meta WHERE room=?', (room,)).fetchone()
            old = json.loads(row[0]) if row else None
        self.unmask_senders(room, (old or {}).get('names'), meta.get('names'))
        with self.store.db() as db:
            db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', (room, json.dumps(meta, ensure_ascii=False)))
            # A picture that arrives (or changes) later must reach an Inbox that is already open: bump the
            # chat so the list long-poll repaints it with the new picture tag, even with no new message.
            touched = old is not None and any(old.get(k) != meta.get(k) for k in ('avatar', 'avatars', 'names', 'joined')) and \
                db.execute('UPDATE identity SET seq=? WHERE address=?', (self.store.next_seq(), room)).rowcount
        self.rooms[room] = meta
        if touched:
            self.store.changed()
        return meta

    def ingest(self, identity, meta, event, *, live=False):
        # Backfilled history keeps its original timestamp: it never notifies.
        stamp = event.get('origin_server_ts', 0)
        live = live and stamp >= time.time() * 1000 - LIVE_WINDOW_MS
        super().ingest(identity, meta, event, live=live)
        if event.get('type') in ('m.room.message', 'm.sticker') and not self.is_me(event.get('sender', '')):
            self.store.mark_history_read(identity['id'], stamp)

    def own_profiles(self):
        """The owner's own login on every connected bridge (provisioning /whoami, read-only)."""
        out = []
        for network in sorted(MATRIX_NETWORKS):
            try:
                self.connectors.config(network)
                logins = self.connectors.request(network, '/whoami').get('logins') or []
            except Exception:
                continue
            out += [(network, l) for l in logins if isinstance(l, dict)]
        return out

    def learn_me(self):
        """Own ghosts and names from every connected bridge's provisioning /whoami (read-only).

        Bridges double-puppet the owner when they can; anything sent from the
        owner's phone before that (or when it fails) arrives from their own
        ghost @<network>_<escaped login id>. Those lines are the owner's."""
        if time.time() - self.mine_checked < 300:
            # Issue 773: while a login is known signed out, ask its bridge again every RECHECK_OUT seconds (a sign-in
            # that did not go through Messages, or one whose CONNECTED came after the sign-in finished).
            for network in sorted(signed_out_login.logins(self.store)):
                if time.time() - self.signed_out_checked.get(network, 0) >= RECHECK_OUT:
                    self.signed_out_checked[network] = time.time()
                    try:
                        self.recheck_signed_out(network)
                    except Exception:
                        pass
            return
        self.mine_checked = time.time()
        found, signed_out = set(), {}
        for network in sorted(MATRIX_NETWORKS):
            try:
                self.connectors.config(network)
                whoami = self.connectors.request(network, '/whoami')
                logins = whoami.get('logins') or []
            except EngineError:
                continue
            except Exception:
                continue
            if isinstance(whoami.get('management_room'), str) and whoami['management_room'].startswith('!'):
                self.management_rooms[network] = whoami['management_room']
            names = set()
            # Issue 762: logins the network signed out (an old WhatsApp number): their rooms are never sent into.
            signed_out[network] = signed_out_login.ended_ids(self.store, network, logins)
            self.connectors.linked.keep(network, logins)
            self.remove_ended(network, logins)
            for login in logins:
                if not isinstance(login, dict):
                    continue
                ghost = own_ghost(network, login.get('id'))
                if ghost:
                    found.add(ghost)
                profile = login.get('profile') if isinstance(login.get('profile'), dict) else {}
                names.update(v for v in (login.get('name'), profile.get('name'), profile.get('username')) if isinstance(v, str))
            self.store.remember_own_names(network, names)
        self.signed_out_changed(signed_out_login.remember(self.store, signed_out))
        self.signed_out_checked.update((network, time.time()) for network in signed_out)
        if found - self.mine:
            self.mine |= found
            self.store.put('own_ghosts', json.dumps(sorted(self.mine)))
        for ghost in sorted(self.mine):
            if not self.store.get('own_fixed:' + ghost):
                self.store.claim_own(ghost)
                self.store.put('own_fixed:' + ghost, '1')
        self.retry_pictures()
        self.resync_names()

    def remove_ended(self, network, logins):
        """wizard-os issue 1930: a sign-in the network ended for good leaves the bridge once another one works. Its chats
        stay, and keep saying that account is signed out (signed_out_login.ended_ids)."""
        if self.connectors.signing_in(network):  # the owner may be signing in to that very account again
            return
        for login_id in signed_out_login.removable(network, logins):
            try:
                self.connectors.request(network, '/logout/' + quote(login_id, safe=''), 'POST', {})
                print('messenger: removed a %s sign-in the network had ended' % network, flush=True)
            except EngineError as error:  # the next check tries again
                print('messenger: ended %s sign-in not removed: %s' % (network, error.code), flush=True)

    def recheck_signed_out(self, network):
        """Issue 773: ask one bridge again which of its logins are signed out (before a chat is refused). A login
        signed in again since learn_me's last check leaves the list, and open chats redraw."""
        self.connectors.config(network)
        logins = self.connectors.request(network, '/whoami', timeout=5).get('logins') or []
        self.remove_ended(network, logins)
        return self.signed_out_changed(signed_out_login.remember(
            self.store, {network: signed_out_login.ended_ids(self.store, network, logins)}))

    def signed_in_again(self, network, waits=(1, 2, 4, 8, 15, 30)):
        """Issue 773: a sign-in finished in Messages. The next refusal asks the bridge at once, and the bridge is asked
        again for the next minute (its CONNECTED comes once the new session is up), so open chats get their box back."""
        signed_out_login.asked(self, network)
        if network not in signed_out_login.logins(self.store):
            return

        def watch():
            for wait in waits:
                time.sleep(wait)
                try:
                    if network not in signed_out_login.logins(self.store):
                        return
                    self.recheck_signed_out(network)
                except Exception:  # an unreachable bridge (or a closed inbox) leaves what was known
                    pass
        threading.Thread(target=watch, name='signed-in-again', daemon=True).start()

    def signed_out_changed(self, changed):
        """Issue 773: chats whose login was signed out or in again redraw (change feed)."""
        if not changed:
            return False
        try:
            signed_out_login.touch(self, changed)
        finally:
            self.notify()
        return True

    def resync_names(self, now=None):
        """Issue 763: once per NAME_RULE, ask the bridge to rename every contact with the current template."""
        now = time.time() if now is None else now
        for network, (rule, command) in NAME_RULE.items():
            room = self.management_rooms.get(network)
            if not room or self.sender is None:
                continue
            key = 'name_rule:' + network
            try:
                state = json.loads(self.store.get(key) or '{}')
            except ValueError:
                state = {}
            if state.get('rule') == rule:
                continue
            sent = self.__dict__.get('contacts_synced', {}).get(network)
            if not (sent is not None and 0 <= now - sent < 60):  # a picture retry just asked for the same resync
                try:
                    self.mx(self.room(room) + '/send/m.room.message/wizard-names-' + str(int(now * 1000)), 'PUT',
                            {'msgtype': 'm.text', 'body': command})
                except Exception as error:  # the next pass tries again
                    print('name resync %s: failed %s' % (network, type(error).__name__), flush=True)
                    continue
            self.store.put(key, json.dumps({'rule': rule, 'at': now}))
            print('name resync %s: asked the bridge to rename its contacts (rule %s)' % (network, rule), flush=True)

    def apply_saved_names(self, now=None):
        """Issue 763: each one-to-one chat with a contact the owner saved in their address book takes that saved name,
        and so does its person, from the bridge's own saved-contact list (read-only), once the bridge renamed its
        contacts under the current rule (resync_names). A name the owner set by hand is never touched."""
        now = time.time() if now is None else now
        for network, (rule, _) in NAME_RULE.items():
            try:
                state = json.loads(self.store.get('name_rule:' + network) or '{}')
            except ValueError:
                state = {}
            if state.get('rule') != rule or now - state.get('at', now) < SAVED_NAMES_AFTER:
                continue
            try:
                self.connectors.config(network)
                listed = self.connectors.request(network, '/contacts', timeout=20).get('contacts')
            except Exception:
                continue
            with self.store.db() as db:
                rows = db.execute("SELECT i.address,r.json FROM identity i JOIN room_meta r ON r.room=i.address "
                                  "WHERE i.network=? AND i.kind='person'", (network,)).fetchall()
            rooms, by_peer = {r[0] for r in rows}, {}
            for room, raw in rows:
                try:
                    peers = self.bridge_peers(network, json.loads(raw))
                except ValueError:
                    continue
                if len(peers) == 1:
                    by_peer.setdefault(next(iter(peers)), set()).add(room)
            names = {}
            for entry in listed if isinstance(listed, list) else []:
                if not isinstance(entry, dict) or not isinstance(entry.get('name'), str):
                    continue
                room = entry.get('dm_room_mxid')
                found = {room} & rooms if isinstance(room, str) else by_peer.get(entry.get('mxid'), set())
                for room in found:
                    names[room] = entry['name']
            if names and self.store.apply_saved_names(network, names):
                print('saved names %s: retitled chats from %d saved contacts' % (network, len(names)), flush=True)

    def rooms_without_picture(self, network):
        """Inbox chats on a network whose bridge has not given us a picture (spaces and hidden rooms excluded)."""
        out = []
        with self.store.db() as db:
            rows = db.execute('SELECT r.room,r.json FROM room_meta r JOIN identity i ON i.address=r.room WHERE i.network=?', (network,)).fetchall()
        for room, raw in rows:
            try:
                meta = json.loads(raw)
            except ValueError:
                continue
            if meta.get('network') == network and not meta.get('space') and not meta.get('avatar'):
                out.append(room)
        return sorted(set(out))

    def retry_pictures(self, now=None):
        """Ask a bridge to refetch the profile photos it failed to get (see PICTURE_RETRY_COMMANDS)."""
        now = time.time() if now is None else now
        for network, command in PICTURE_RETRY_COMMANDS.items():
            room = self.management_rooms.get(network)
            if not room or self.sender is None:
                continue
            key = 'picture_retry:' + network
            try:
                state = json.loads(self.store.get(key) or '{}')
            except ValueError:
                state = {}
            missing = self.rooms_without_picture(network)
            if not missing:
                if state:
                    self.store.put(key, '')
                continue
            new = bool(set(missing) - set(state.get('rooms') or []))
            wait = PICTURE_RETRY_FIRST if new else state.get('wait', PICTURE_RETRY_MIN)
            if now - state.get('at', 0) < wait:
                continue
            try:
                self.mx(self.room(room) + '/send/m.room.message/wizard-pictures-' + str(int(now * 1000)), 'PUT',
                        {'msgtype': 'm.text', 'body': command})
            except Exception as error:  # the next pass tries again
                print('picture retry %s: failed %s' % (network, type(error).__name__), flush=True)
                continue
            self.__dict__.setdefault('contacts_synced', {})[network] = now
            self.store.put(key, json.dumps({'at': now, 'rooms': missing,
                                            'wait': PICTURE_RETRY_MIN if new else min(wait * 2, PICTURE_RETRY_MAX)}))
            print('picture retry %s: %d chats without a picture' % (network, len(missing)), flush=True)

    def matrix_upload(self, data, filename, mime):
        if self.sender is None:
            fail('sender_required', 'An authorized owner sender is required for uploads', 403)
        return self.sender(network='matrix', base=self.matrix,
                           path='/_matrix/media/v3/upload?' + urlencode({'filename': filename}),
                           method='POST', body=data, token=self.matrix_token(),
                           content_type=mime, timeout=600 if isinstance(data, FileBody) else 60)

    def refresh_pictures(self, batch=25):
        """Backfill versioned room metadata in bounded sync batches, including quiet groups.

        The old picture-only marker may already be set on v3 rooms with avatars;
        use a distinct marker so those rooms also acquire exact joined-member IDs.
        """
        marker = 'meta_members_v%d' % META_VERSION
        if self.store.get(marker):
            return
        try:
            with self.store.db() as db:
                rooms = [r[0] for r in db.execute(
                    "SELECT i.address FROM identity i LEFT JOIN room_meta m ON m.room=i.address "
                    "WHERE i.network NOT IN ('messenger','private') AND (m.json IS NULL OR m.json NOT LIKE '%\"avatars\"%' "
                    "OR COALESCE(json_extract(m.json,'$.v'),0) < ?) "
                    "AND i.address NOT IN (SELECT value FROM json_each(?)) LIMIT ?", (META_VERSION, json.dumps(sorted(self._picture_skip)), batch))]
        except Exception:
            return
        if not rooms:
            self.store.put(marker, '1')
            return
        for room in rooms:
            self.rooms.pop(room, None)
            try:
                self.room_meta(room, {})  # META_VERSION bump makes it re-read state; the old row stays if that fails
            except Exception:
                pass
            with self.store.db() as db:
                if not db.execute("SELECT 1 FROM room_meta WHERE room=? AND json LIKE '%\"avatars\"%' "
                                  "AND COALESCE(json_extract(json,'$.v'),0)>=?", (room, META_VERSION)).fetchone():
                    self._picture_skip.add(room)
        self.store.changed()

    def refresh_status_rooms(self):
        """Once: re-read the bridge info of WhatsApp chats titled like the Status Broadcast chat whose cached meta
        predates the portal id, so that chat is recognised by id (status@broadcast) rather than by its title."""
        marker = 'meta_status_channel_v1'
        if self.store.get(marker):
            return
        try:
            with self.store.db() as db:
                rooms = [r[0] for r in db.execute(
                    "SELECT i.address FROM identity i LEFT JOIN room_meta m ON m.room=i.address "
                    "WHERE i.network='whatsapp' AND i.label=? AND (m.json IS NULL OR m.json NOT LIKE '%\"channel_id\"%')", (STATUS_TITLE,))]
            for room in rooms:
                with self.store.db() as db:
                    row = db.execute('SELECT json FROM room_meta WHERE room=?', (room,)).fetchone()
                # An outdated cached copy makes room_meta re-read state; the stored row stays if that fails.
                self.rooms[room] = dict(json.loads(row[0]) if row else {}, v=0)
                try:
                    self.room_meta(room, {})
                except Exception:
                    self.rooms.pop(room, None)
                    raise
        except Exception:
            return  # retried after the next sync; the title still identifies the chat meanwhile
        self.store.put(marker, '1')
        self.store.changed()

    def refresh_dm_labels(self):
        """Issue 401: one-to-one chats still titled with a stand-in ('Signal conversation', 'Unknown user', a raw id)
        or with a number. After every start, then every DM_REPAIR_EVERY seconds, re-read those chats and retitle them
        from the room (name, peer, invited peer, topic number), the bridge's own contact entry or, on Signal, the
        bridge's lookup of the contact in its own store (which also renames the contact on the bridge), without waiting
        for a new message. A number never replaces a name. A chat titled with a number is rechecked at most every
        DM_NUMBER_EVERY seconds. A DM an older sync filed as a group becomes a one-to-one chat once the bridge says
        dm, and a list title left on a stand-in or a number takes its chat's name. Each chat that is still on a
        stand-in or a number gets one log line saying which sources exist and what kind each is: never a name or a
        number."""
        now = time.time()
        if now - getattr(self, 'dm_labels_checked', 0) < DM_REPAIR_EVERY:
            return
        self.dm_labels_checked = now
        tried = self.__dict__.setdefault('dm_number_tried', {})
        try:
            self.apply_saved_names(now)
        except Exception as error:
            print('messenger: saved names failed: %s' % type(error).__name__, flush=True)
        try:
            self.store.repair_person_titles()
            own = self.store.own_names()
            with self.store.db() as db:
                rows = [dict(r) for r in db.execute(
                    "SELECT i.id,i.network,i.address,i.label,i.kind,r.json AS meta FROM identity i "
                    "LEFT JOIN room_meta r ON r.room=i.address WHERE i.network NOT IN ('messenger','private')")]
            stuck = []
            for row in rows:
                if row['network'] not in MATRIX_NETWORKS:
                    continue
                try:
                    cached = json.loads(row['meta']) if row['meta'] else {}
                except ValueError:
                    cached = {}
                if cached.get('space'):
                    continue
                rank = label_rank(row['label'], own - {cached.get('peer_name')})
                if row['kind'] == 'person' and rank == 0:
                    stuck.append((0, row, cached))
                elif row['kind'] == 'person' and rank == 1 and now - tried.get(row['address'], 0) >= DM_NUMBER_EVERY:
                    stuck.append((1, row, cached))  # a number: the bridge may know a name by now
                elif row['kind'] == 'group' and ('room_type' not in cached or cached.get('room_type') in ('dm', 'private')):
                    stuck.append((2, row, cached))  # maybe a DM an older sync filed as a group; a real group is read once
            stuck.sort(key=lambda item: (item[0], tried.get(item[1]['address'], 0)))  # stand-ins first, then numbers
            contacts = {}
            for _, row, cached in stuck[:DM_REPAIR_BATCH]:
                room = row['address']
                if row['kind'] == 'person' and label_rank(row['label'], own - {cached.get('peer_name')}) == 1:
                    tried[room] = now
                self.rooms[room] = dict(cached, v=0)  # an outdated copy re-reads state
                try:
                    meta = self.room_meta(room, {})
                except Exception:
                    self.rooms.pop(room, None)
                    continue
                if meta.get('network') != row['network'] or meta.get('space'):
                    continue
                kind, label = meta.get('kind'), meta.get('label')
                if row['kind'] == 'group' and kind == 'person' and meta.get('room_type') in ('dm', 'private'):
                    self.store.set_identity_kind(row['id'], 'person')
                elif row['kind'] == 'group':
                    continue  # a real group keeps today's behaviour
                entry = looked = None
                here = own - {meta.get('peer_name')}
                if label_rank(label, here) < 2:
                    entry = self.bridge_contact(row['network'], room, meta, contacts)
                    label, here = self.better_name(row['network'], room, meta, label, here, own, entry)
                if label_rank(label, here) < 2 and row['network'] in RESOLVE_BY_ID:
                    looked = self.bridge_lookup(row['network'], meta)
                    label, here = self.better_name(row['network'], room, meta, label, here, own, looked, asked=True)
                self.store.identity(row['network'], room, label, 'person')
                if label_rank(label, here) < 2:
                    self.report_dm_label(row['network'], room, meta, entry, contacts.get(row['network']),
                                         'stuck' if label_rank(label, here) == 0 else 'number', looked, here)
            if stuck:
                self.store.repair_person_titles()
                self.store.changed()
            self.refresh_masked_members(now)
        except Exception as error:
            print('messenger: dm-label repair failed: %s' % type(error).__name__, flush=True)

    def unmask_senders(self, room, before, after):
        """Issue 539: messages stored while a contact was only known by a masked number ('+152****7550') take the name
        or number the contact has now, in this chat."""
        if not isinstance(before, dict) or not isinstance(after, dict):
            return 0
        moved = 0
        for user, was in before.items():
            now = after.get(user)
            if masked_number(was) and isinstance(now, str) and not masked_number(now) and label_rank(now, ()) >= 1:
                with self.store.db() as db:
                    count = db.execute('UPDATE message SET sender=? WHERE sender=? AND identity_id IN '
                                       '(SELECT id FROM identity WHERE address=?)', (now.strip(), was, room)).rowcount
                    if count:
                        db.execute('UPDATE identity SET seq=? WHERE address=?', (self.store.next_seq(), room))
                moved += count
        if moved:
            self.store.changed()
        return moved

    def refresh_masked_members(self, now):
        """Issue 539: WhatsApp contacts under a privacy ID that a chat (one-to-one or a group) still knows only by a
        masked number. Ask mautrix-whatsapp to look each one up in its own store (push name, else the real number from
        its LID map). That renames the contact on the bridge, and here this pass renames the member in every chat it
        is in, plus the sender of its earlier messages. Each contact is asked at most every DM_NUMBER_EVERY seconds."""
        pattern = RESOLVE_BY_ID['whatsapp']
        tried = self.__dict__.setdefault('masked_tried', {})
        rooms = {}
        with self.store.db() as db:
            rows = db.execute("SELECT room,json FROM room_meta WHERE json LIKE '%\"network\": \"whatsapp\"%'").fetchall()
        for room, raw in rows:
            try:
                meta = json.loads(raw)
            except ValueError:
                continue
            for user, name in (meta.get('names') or {}).items():
                if isinstance(user, str) and pattern.fullmatch(user) and masked_number(name) and not self.is_me(user):
                    rooms.setdefault(user, []).append(room)
        due = sorted((u for u in rooms if now - tried.get(u, 0) >= DM_NUMBER_EVERY), key=lambda u: tried.get(u, 0))
        for user in due[:DM_REPAIR_BATCH]:
            tried[user] = now
            try:
                found = self.connectors.request('whatsapp', '/resolve_identifier/' + quote(pattern.fullmatch(user).group(1), safe=''),
                                                timeout=20)
            except Exception:
                continue
            if not isinstance(found, dict) or found.get('mxid') not in (None, user):
                continue
            name = contact_label(found, (), pretty=False)  # as the bridge names the member, so later syncs agree
            if label_rank(name, ()) < 1:
                continue
            for room in rooms[user]:
                with self.store.db() as db:
                    row = db.execute('SELECT json FROM room_meta WHERE room=?', (room,)).fetchone()
                meta = json.loads(row[0]) if row else None
                if not meta or not masked_number((meta.get('names') or {}).get(user)):
                    continue
                before = dict(meta['names'])
                meta['names'][user] = name
                if meta.get('kind') == 'person' and contact_phone(found):
                    meta['peer_phone'] = contact_phone(found)
                with self.store.db() as db:
                    db.execute('UPDATE room_meta SET json=? WHERE room=?', (json.dumps(meta, ensure_ascii=False), room))
                if room in self.rooms:
                    self.rooms[room] = meta
                self.unmask_senders(room, before, meta['names'])

    def better_name(self, network, room, meta, label, here, own, answer, asked=False):
        """A title from the bridge's contact entry or lookup when it ranks above `label` (issue 401). The answer is
        about a different, known account when the owner's own ghost on this network is known and the answer's
        ghost is not it (a lookup is only ever asked about the chat's one other member): its name is that person's
        even when it is spelled like one of the owner's names (round 4), and is then kept as this chat's contact
        name. Returns (label, the owner's names that still count as 'me' in this chat)."""
        if not isinstance(answer, dict):
            return label, here
        mxid = answer.get('mxid')
        phone = contact_phone(answer)
        if phone and meta.get('kind') == 'person' and meta.get('peer_phone') != phone and \
                (asked or answer.get('dm_room_mxid') == room or mxid in self.bridge_peers(network, meta)):
            meta['peer_phone'] = phone  # issue 539: the number finds the chat in search, also once a name titles it
            self.rooms[room] = meta
            with self.store.db() as db:
                db.execute('UPDATE room_meta SET json=? WHERE room=?', (json.dumps(meta, ensure_ascii=False), room))
        other = self.knows_own(network) and (isinstance(mxid, str) and mxid.startswith('@%s_' % network) and not self.is_me(mxid)
                                             or asked and not mxid)
        found = contact_label(answer, set() if other else here)
        if label_rank(found, set() if other else here) <= label_rank(label, here):
            return label, here
        if other and found in here:
            meta['peer_name'] = found
            self.rooms[room] = meta
            with self.store.db() as db:
                db.execute('UPDATE room_meta SET json=? WHERE room=?', (json.dumps(meta, ensure_ascii=False), room))
            here = own - {found}
        return found, here

    def knows_own(self, network):
        """True once the box knows the owner's own account (ghost) on this network, so that any other member is
        somebody else."""
        prefix = '@%s_' % network
        return any(isinstance(g, str) and g.startswith(prefix) for g in self.mine)

    def peer_name(self, network, members):
        """Issue 401, round 4: the name of a one-to-one chat's one other joined member when that member is a known,
        different account (the owner's own ghost on this network is known and it is not that). Such a name is the
        other person's even when it is spelled like one of the owner's names (a namesake, the owner's second
        account, a contact saved under the same name), so the owner-name rule must not throw it away."""
        if len(members) != 1 or not self.knows_own(network):
            return None
        user = members[0].get('state_key')
        name = (members[0].get('content') or {}).get('displayname')
        if not isinstance(user, str) or not user.startswith('@%s_' % network) or self.is_me(user):
            return None
        return name.strip() if label_rank(name, ()) == 2 else None

    def bridge_peers(self, network, meta):
        people = set(meta.get('joined') or []) | set(meta.get('names') or {})
        bot = '@' + network + 'bot:messenger.internal'
        return {p for p in people if isinstance(p, str) and p not in (self.owner, bot) and not self.is_me(p)}

    def bridge_contact(self, network, room, meta, contacts):
        """The bridge's own contact entry for a one-to-one chat (provisioning GET /contacts, read-only, once a pass)."""
        if network not in contacts:
            try:
                listed = self.connectors.request(network, '/contacts', timeout=20).get('contacts')
                contacts[network] = [c for c in listed if isinstance(c, dict)] if isinstance(listed, list) else []
            except Exception:
                contacts[network] = None
        people = self.bridge_peers(network, meta)
        for entry in contacts[network] or []:
            if entry.get('dm_room_mxid') == room:
                return entry
        found = [e for e in contacts[network] or [] if e.get('mxid') in people]
        return found[0] if len(found) == 1 else None

    def bridge_lookup(self, network, meta):
        """Issue 401: ask the bridge to look the chat's one peer up by its own id (GET resolve_identifier/<id>). On
        Signal that reads the bridge's local contact store only (no lookup on Signal's servers), names the contact
        with the bridge's name template (nickname, phone-book name, profile name, number) and renames the contact on
        the bridge too. Returns the answer, 'none' when the chat has no single peer, or 'unavailable'."""
        ids = [m.group(1) for m in map(RESOLVE_BY_ID[network].fullmatch, sorted(self.bridge_peers(network, meta))) if m]
        if len(ids) != 1:
            return 'none'
        try:
            found = self.connectors.request(network, '/resolve_identifier/' + quote(ids[0], safe=''), timeout=20)
        except Exception:
            return 'unavailable'
        return found if isinstance(found, dict) else 'unavailable'

    def report_dm_label(self, network, room, meta, entry, listed, state='stuck', looked=None, own=()):
        """One privacy-safe log line per chat still on a stand-in title or a number (issue 401), repeated only when it
        changes."""
        sources = meta.get('sources') or {}
        # Kinds with the owner-name check, like every other source on the line ('own' = spelled like an owner name).
        contact = 'unavailable' if listed is None else ('none' if entry is None else
                                                        label_kind(contact_label(entry, ()) or entry.get('name'), own))
        lookup = looked if isinstance(looked, str) or looked is None else label_kind(looked.get('name'), own)
        line = ('network=%s room=%s room_type=%s room_name=%s channel=%s peers=[%s] others=[%s] topic=%s contact=%s'
                % (network, hashlib.sha256(room.encode()).hexdigest()[:8], meta.get('room_type') or 'none',
                   sources.get('room_name', '?'), sources.get('channel', '?'), ','.join(sources.get('peers') or []),
                   ','.join(sources.get('others') or []), sources.get('topic', '?'), contact))
        if network in RESOLVE_BY_ID:
            line += ' lookup=%s' % (lookup or 'skipped')
        reported = self.__dict__.setdefault('dm_label_reports', {})
        if reported.get(room) != (state, line):
            reported[room] = (state, line)
            print('messenger: dm-label %s %s' % (state, line), flush=True)

    def rescan_dropped(self):
        """Once per META_VERSION: rooms an older release cached as non-bridged (LINE,
        Instagram) only reappear in an incremental /sync when they get new activity.
        Re-read every joined room's state once and import those chats now."""
        marker = 'meta_rescan_v%d' % META_VERSION
        if self.store.get(marker):
            return
        try:
            rooms = self.mx('/joined_rooms').get('joined_rooms') or []
            with self.store.db() as db:
                known = {r[0] for r in db.execute('SELECT address FROM identity')}
            for room in rooms:
                if not isinstance(room, str) or room in known:
                    continue
                meta = self.room_meta(room, {})
                if not meta.get('network') or meta.get('space'):
                    continue
                identity = self.store.identity(meta['network'], room, meta['label'], meta['kind'])
                self.import_history(identity, meta)
        except Exception:
            return  # retried after the next sync; never blocks live delivery
        self.store.put(marker, '1')

    def import_history(self, identity, meta):
        """First sight of a bridged room (e.g. one dropped by older metadata rules):
        import what the homeserver already holds, silently (live=False)."""
        room = identity['address']
        key = 'history_imported:' + room
        if self.store.get(key) or room in self.importing:
            return
        self.importing.add(room)

        def run():
            try:
                with self.import_slots:
                    self._import_pages(identity, meta, room)
                self.store.put(key, '1')
            except Exception:
                pass
            finally:
                self.importing.discard(room)
        if self.history_sync:
            run()
        else:
            threading.Thread(target=run, name='history-import', daemon=True).start()

    def _import_pages(self, identity, meta, room):
                token = None
                for _ in range(getattr(self, 'history_pages', HISTORY_PAGES)):
                    query = {'dir': 'b', 'limit': HISTORY_PAGE}
                    if token:
                        query['from'] = token
                    page = self.mx(self.room(room) + '/messages?' + urlencode(query))
                    for event in reversed(page.get('chunk', [])):
                        if event.get('type') in ('m.room.message', 'm.sticker', 'm.reaction', 'm.room.redaction'):
                            self.ingest(identity, meta, event, live=False)
                    token = page.get('end')
                    if not token or not page.get('chunk'):
                        break

    def catch_up_reads(self):
        """Issue 997: once per box, every read receipt the homeserver already holds. It never sends one twice, so the
        contacts' reads an older Messenger left out (or that came while the update started) stayed on one check."""
        if self.store.get('peer_reads_caught_up') or time.monotonic() < self.reads_retry_at:
            return
        self.reads_retry_at = time.monotonic() + 600
        nothing = {'types': []}
        only = {'presence': nothing, 'account_data': nothing,
                'room': {'timeline': nothing, 'state': nothing, 'account_data': nothing, 'ephemeral': {'types': ['m.receipt']}}}
        try:
            result = self.mx('/sync?' + urlencode({'timeout': 0, 'filter': json.dumps(only)}), timeout=60)
        except EngineError as error:
            print('messenger: older read receipts not read yet: %s' % error.message, flush=True)
            return
        for room, data in result.get('rooms', {}).get('join', {}).items():
            receipts = [e for e in data.get('ephemeral', {}).get('events', []) if e.get('type') == 'm.receipt']
            if not receipts:
                continue
            meta = self.room_meta(room, {})
            if not meta.get('network') or meta.get('space') or self.disconnector.covers(meta['network'], room):
                continue
            identity = self.store.identity(meta['network'], room, meta['label'], meta['kind'])
            # A group holds one receipt per member: only a one-to-one chat may ask for messages it has no row for.
            self.peer_receipts(identity, receipts, live=identity['kind'] == 'person')
        self.store.put('peer_reads_caught_up', '1')

    def sync(self, timeout_ms=0):
        if not self.sync_lock.acquire(blocking=False):
            return {'state': 'syncing'}
        try:
            self.store.expire_unanswered()  # issue 541: sends their bridge never answered are Not delivered
            self.learn_me()
            since = self.store.get('sync_token')
            query = {'timeout': timeout_ms if since else 0, 'filter': json.dumps({'room': {'timeline': {'limit': 100}}})}
            if since:
                query['since'] = since
            result = self.mx('/sync?' + urlencode(query), timeout=timeout_ms / 1000 + 15)
            for room, invited in result.get('rooms', {}).get('invite', {}).items():
                events = invited.get('invite_state', {}).get('events', [])
                # Never auto-join arbitrary invitations: bridge bot/ghost namespace only.
                if any(e.get('type') == 'm.room.member' and e.get('state_key') == self.owner and self.trusted_inviter(e.get('sender', '')) for e in events):
                    self.mx('/join/' + quote(room, safe=''), 'POST', {})
            for room in result.get('rooms', {}).get('leave', {}):
                # A bridged chat that was removed (e.g. on disconnect) leaves no stale card behind.
                if any([self.store.forget(network, room) for network in MATRIX_NETWORKS]):
                    self.store.next_seq()
                    self.notify()
            for room, data in result.get('rooms', {}).get('join', {}).items():
                meta = self.room_meta(room, data)
                if not meta.get('network') or meta.get('space') or self.disconnector.covers(meta['network'], room):
                    continue
                identity = self.store.identity(meta['network'], room, meta['label'], meta['kind'])
                self.fill_gap(identity, meta, data, since)
                for event in data.get('timeline', {}).get('events', []):
                    # ingest() also refuses to notify for backfilled (old-timestamp) lines.
                    self.ingest(identity, meta, event, live=bool(since))
                self.import_history(identity, meta)
                self.ephemeral(identity, data.get('ephemeral', {}).get('events', []), live=bool(since))
            self.store.put('sync_token', result['next_batch'])
            self.store.put('sync_error', '')
            self.catch_up_reads()
            self.rescan_dropped()
            self.refresh_pictures()
            self.refresh_status_rooms()
            self.refresh_dm_labels()
            self.repair_rows()
            try:
                signed_out_login.hide(self)  # issue 762: a signed-out login's chat opens as the contact's live chat
            except Exception as error:
                print('messenger: signed-out chats not filed: %s' % type(error).__name__, flush=True)
            return {'state': 'ready'}
        except EngineError as error:
            self.store.put('sync_error', error.message)
            return {'state': 'unavailable', 'error': error.message}
        finally:
            self.sync_lock.release()
