"""Issue 762: chats whose bridge login is signed out.

A bridgev2 bridge keeps every login it ever had (its user_login table). With split portals each one-on-one chat or
group is one room per login: the room's m.bridge state names the portal (channel.id, the same for one contact on every
login) and the login that owns it (channel.fi.mau.receiver). When an old login is signed out (provisioning /whoami
state BAD_CREDENTIALS or LOGGED_OUT), every send into its rooms fails with "You're not logged into <network>".

So a room owned by a signed-out login is never sent into: the same portal's room on a signed-in login (its twin)
takes the send, forward and Retry, and the signed-out room's chat is filed under the twin's person once, so the owner
opens the live chat. With no twin the composer says the account is signed out, and a send is refused with that line.

Issue 773: signing in again to the same account keeps its login id (LINE: the account's mid, WhatsApp: the number,
Telegram: the user id), so the bridge's /whoami soon says CONNECTED for it. The box asks /whoami only every few
minutes, so before a chat is refused the bridge is asked again (at most every RECHECK seconds per network, and at
once after a sign-in in Messages): a login that is signed in again never leaves its chats blocked.
"""
from __future__ import annotations

import json
import re
import time

KEY = 'signed_out_logins'
LINKED = 'linked:'
SIGN_IN_STATES = ('BAD_CREDENTIALS', 'LOGGED_OUT')  # mautrix bridgev2: the network ended this login
# mautrix-whatsapp's codes for a linked device that is gone (handlewhatsapp.go).
ENDED_FOR_GOOD = {'whatsapp': ('wa-logged-out', 'wa-main-device-gone', 'wa-unknown-logout', 'wa-not-logged-in')}
HIDDEN = 'signed_out_hidden'
NOT_LOGGED_IN = re.compile(r"\bnot logged in", re.I)
RECHECK = 3  # seconds between two fresh /whoami questions for one network before refusing (issue 773)


def words(label):
    return 'This %s account is signed out' % label


def refusal(label):
    return '%s. Sign in to %s again to send here.' % (words(label), label)


def login_state(login):
    """The bridge's state word for one login of a /whoami answer ('' before it said any)."""
    state = login.get('state') if isinstance(login.get('state'), dict) else login
    return str(state.get('state_event') or '')


def live_logins(logins):
    """The logins the network did not end, or all of them when it ended every one. A bridge keeps an ended login beside
    the account that is linked now, and it must not speak for that account (wizard-os issue 1930)."""
    return [l for l in logins if login_state(l) not in SIGN_IN_STATES] or logins


def ended_ids(store, network, logins):
    """The login ids whose chats can't be sent into, from one /whoami answer: the logins the network signed out, and the
    ones the bridge no longer has although chats of theirs are here (a removed sign-in, wizard-os issue 1930)."""
    listed = {str(l['id']): login_state(l) for l in logins if isinstance(l, dict) and isinstance(l.get('id'), (str, int))}
    ended = {i for i, state in listed.items() if state in SIGN_IN_STATES}
    if listed:
        with store.db() as db:
            owners = {r[0] for r in db.execute("SELECT DISTINCT json_extract(json,'$.receiver') FROM room_meta "
                                               "WHERE json_extract(json,'$.network')=?", (network,))}
        ended |= {i for i in owners if isinstance(i, str) and i} - set(listed)
    return sorted(ended)


def removable(network, logins):
    """Sign-ins the network ended for good beside one that works: nothing brings them back but a new sign-in, which
    makes its own. (A temporary ban is BAD_CREDENTIALS too, and passes.)"""
    if not any(login_state(l) == 'CONNECTED' for l in logins):
        return []
    return [str(l['id']) for l in logins if login_state(l) in SIGN_IN_STATES
            and isinstance(l.get('state'), dict) and l['state'].get('error') in ENDED_FOR_GOOD.get(network, ())]


class Linked:
    """The logins each network last had, so a bridge that is restarting is not taken for an account that is gone."""
    def __init__(self, store):
        self.store = store

    def keep(self, network, logins):
        live = [{'id': l.get('id'), 'name': l.get('name')} for l in logins if login_state(l) not in SIGN_IN_STATES]
        value = json.dumps(live) if live else ''
        if (self.store.get(LINKED + network) or '') != value:
            self.store.put(LINKED + network, value)

    def logins(self, network):
        return json.loads(self.store.get(LINKED + network) or '[]')


def remember(store, found):
    """found: {network: [login ids signed out]} for the networks whose /whoami answered (others keep what was known).
    Returns {network: login ids that were signed out or signed in since} (empty: nothing changed)."""
    before = logins(store)
    known = dict(before)
    known.update({n: sorted(set(ids)) for n, ids in found.items()})
    value = json.dumps({n: ids for n, ids in sorted(known.items()) if ids})
    if store.get(KEY) != value:
        store.put(KEY, value)
    changed = {n: set(known.get(n) or ()) ^ set(before.get(n) or ()) for n in found}
    return {n: ids for n, ids in changed.items() if ids}


def touch(unified, changed):
    """Issue 773: the chats of logins that were signed out or in again go out in the change feed, so an open chat
    redraws its message box."""
    with unified.store.db() as db:
        rows = [r[0] for network, ids in changed.items() for r in db.execute(
            "SELECT i.id FROM identity i JOIN room_meta m ON m.room=i.address WHERE i.network=? "
            "AND json_extract(m.json,'$.receiver') IN (SELECT value FROM json_each(?))", (network, json.dumps(sorted(ids))))]
    for identity_id in rows:
        unified.store.touch_identity(identity_id)
    return len(rows)


def logins(store):
    try:
        value = json.loads(store.get(KEY) or '{}')
    except ValueError:
        return {}
    if not isinstance(value, dict):
        return {}
    return {n: [i for i in ids if isinstance(i, str)] for n, ids in value.items() if isinstance(ids, list)}


def room_meta(unified, room):
    meta = getattr(unified, 'rooms', {}).get(room)
    if meta is None:
        with unified.store.db() as db:
            row = db.execute('SELECT json FROM room_meta WHERE room=?', (room,)).fetchone()
        try:
            meta = json.loads(row[0]) if row else {}
        except ValueError:
            meta = {}
    return meta if isinstance(meta, dict) else {}


def asked(unified, network=None):
    """Forget when the bridges were last asked (a finished sign-in): the next refusal asks again at once."""
    stamps = unified.__dict__.setdefault('_signed_out_asked', {})
    stamps.clear() if network is None else stamps.pop(network, None)


def ask_again(unified, network):
    """Issue 773: before refusing, ask the network's bridge which logins are signed out now (throttled per network).
    Returns the signed-out login ids then known."""
    recheck = getattr(unified, 'recheck_signed_out', None)
    stamps = unified.__dict__.setdefault('_signed_out_asked', {})
    now = time.monotonic()
    if callable(recheck) and now - stamps.get(network, now - RECHECK) >= RECHECK:
        stamps[network] = now
        try:
            recheck(network)
        except Exception:  # an unreachable bridge leaves what was known
            pass
    return set(logins(unified.store).get(network) or ())


def check(unified, identity, gone=None, ask=True):
    """None when the chat's room belongs to a signed-in login (or nothing says otherwise); else {'twin': identity row
    of the same portal's room on a signed-in login, or None}. ask: a room that looks signed out first asks the bridge
    again (issue 773), so a login signed in again since the last check is not refused."""
    network, room = (identity or {}).get('network'), (identity or {}).get('address')
    fixed = gone is not None
    gone = set(logins(unified.store).get(network) or ()) if gone is None else gone
    if not gone or not isinstance(room, str):
        return None
    meta = room_meta(unified, room)
    if meta.get('network') != network or meta.get('receiver') not in gone:
        return None
    if ask and not fixed:
        gone = ask_again(unified, network)
        if meta.get('receiver') not in gone:
            return None
    portal = meta.get('portal')
    if not isinstance(portal, str) or not portal:
        return {'twin': None}
    with unified.store.db() as db:
        rows = db.execute("SELECT i.*, m.json AS meta FROM room_meta m JOIN identity i ON i.address=m.room AND i.network=? "
                          "WHERE json_extract(m.json,'$.portal')=? AND m.room<>? ORDER BY i.last_used DESC",
                          (network, portal, room)).fetchall()
    for row in rows:
        try:
            other = json.loads(row['meta'])
        except ValueError:
            continue
        receiver = other.get('receiver')
        if other.get('network') == network and isinstance(receiver, str) and receiver and receiver not in gone \
                and not other.get('space') and row['kind'] == identity.get('kind', row['kind']):
            twin = dict(row)
            twin.pop('meta', None)
            return {'twin': twin}
    return {'twin': None}


def hide(unified):
    """File each signed-out room's chat under its twin's person, once per chat (the owner may split it again)."""
    known = logins(unified.store)
    if not known:
        return 0
    try:
        done = set(json.loads(unified.store.get(HIDDEN) or '[]'))
    except ValueError:
        done = set()
    moved = 0
    for network, ids in known.items():
        with unified.store.db() as db:
            rows = [dict(r) for r in db.execute(
                "SELECT i.* FROM identity i JOIN room_meta m ON m.room=i.address WHERE i.network=? "
                "AND json_extract(m.json,'$.receiver') IN (SELECT value FROM json_each(?))", (network, json.dumps(ids))).fetchall()]
        for identity in rows:
            if identity['id'] in done:
                continue
            found = check(unified, identity, set(ids), ask=False)
            twin = (found or {}).get('twin')
            if not twin:
                continue
            if twin['person_id'] != identity['person_id']:
                unified.store.attach_identity(identity['id'], twin['person_id'])
                moved += 1
            done.add(identity['id'])
    if moved or done:
        unified.store.put(HIDDEN, json.dumps(sorted(done)[-5000:]))
    return moved


def reason(unified, identity, content, label):
    """The words for a send the bridge refused (its com.beeper.message_send_status)."""
    said = content.get('message') if isinstance(content.get('message'), str) else ''
    said = ' '.join(said.split())
    if NOT_LOGGED_IN.search(said) or check(unified, identity, ask=False) is not None:
        return words(label)
    said = re.sub(r'\bin Beeper\b', 'in Messages', said).rstrip('.')[:160]
    return '%s did not accept it' % label + (': ' + said if said else '')
