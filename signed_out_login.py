"""Issue 762: chats whose bridge login is signed out.

A bridgev2 bridge keeps every login it ever had (its user_login table). With split portals each one-on-one chat or
group is one room per login: the room's m.bridge state names the portal (channel.id, the same for one contact on every
login) and the login that owns it (channel.fi.mau.receiver). When an old login is signed out (provisioning /whoami
state BAD_CREDENTIALS or LOGGED_OUT), every send into its rooms fails with "You're not logged into <network>".

So a room owned by a signed-out login is never sent into: the same portal's room on a signed-in login (its twin)
takes the send, forward and Retry, and the signed-out room's chat is filed under the twin's person once, so the owner
opens the live chat. With no twin the composer says the account is signed out, and a send is refused with that line.
"""
from __future__ import annotations

import json
import re

KEY = 'signed_out_logins'
HIDDEN = 'signed_out_hidden'
NOT_LOGGED_IN = re.compile(r"\bnot logged in", re.I)


def words(label):
    return 'This %s account is signed out' % label


def refusal(label):
    return '%s. Sign in to %s again to send here.' % (words(label), label)


def remember(store, found):
    """found: {network: [login ids signed out]} for the networks whose /whoami answered (others keep what was known)."""
    known = logins(store)
    known.update({n: sorted(set(ids)) for n, ids in found.items()})
    value = json.dumps({n: ids for n, ids in sorted(known.items()) if ids})
    if store.get(KEY) != value:
        store.put(KEY, value)


def logins(store):
    try:
        value = json.loads(store.get(KEY) or '{}')
    except ValueError:
        return {}
    if not isinstance(value, dict):
        return {}
    return {n: [i for i in ids if isinstance(i, str)] for n, ids in value.items() if isinstance(ids, list)}


def _meta(unified, room):
    meta = getattr(unified, 'rooms', {}).get(room)
    if meta is None:
        with unified.store.db() as db:
            row = db.execute('SELECT json FROM room_meta WHERE room=?', (room,)).fetchone()
        try:
            meta = json.loads(row[0]) if row else {}
        except ValueError:
            meta = {}
    return meta if isinstance(meta, dict) else {}


def check(unified, identity, gone=None):
    """None when the chat's room belongs to a signed-in login (or nothing says otherwise); else {'twin': identity row
    of the same portal's room on a signed-in login, or None}."""
    network, room = (identity or {}).get('network'), (identity or {}).get('address')
    gone = set(logins(unified.store).get(network) or ()) if gone is None else gone
    if not gone or not isinstance(room, str):
        return None
    meta = _meta(unified, room)
    if meta.get('network') != network or meta.get('receiver') not in gone:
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
            found = check(unified, identity, set(ids))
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
    if NOT_LOGGED_IN.search(said) or check(unified, identity) is not None:
        return words(label)
    said = re.sub(r'\bin Beeper\b', 'in Messages', said).rstrip('.')[:160]
    return '%s did not accept it' % label + (': ' + said if said else '')
