"""Issue 845: a merged chat (one person on several networks) replies on the most secure network both sides use.

Order, most secure first (James, 16 Dec 2026): Wizard (Wizard-to-Wizard, end-to-end encrypted), Signal, WhatsApp
(end-to-end by default), Telegram (ordinary chats are not), then every other network in the chat's own order (newest
first). Only live chats count: a chat whose login is signed out on this box, a Wizard chat with no Wizard account, or
a chat with no message either way for 90 days drops below every live one.

Issue 858 (James, 16 Dec 2026): a live conversation pulls the reply to where you last talked. In order:
1. Replying to a message still switches to that message's network in the composer (unchanged).
2. Live: the newest message in the merged chat, either way, is under LIVE_MS old: reply on its network.
3. The owner's own pick ("Replying on ▾", person.preferred_identity) made after that newest message wins over 2 until
   a newer message arrives (person.preferred_at is when it was picked).
4. Quiet (newest message LIVE_MS or older): the owner's pick if set, else the most secure live network (default()).
5. A newest message on a network signed out on this box never wins 2; it falls through to 4.
A chat on one network is left as it was.
"""
from __future__ import annotations

import time

import signed_out_login

ORDER = ('messenger', 'signal', 'whatsapp', 'telegram')
QUIET_MS = 90 * 86400 * 1000
LIVE_MS = 3 * 86400 * 1000  # issue 858: how long the network you last talked on stays the reply's default


def newest(store, identities):
    """{identity id: newest message timestamp (ms), either way}; one indexed lookup per chat."""
    with store.db() as db:
        return {i['id']: (db.execute('SELECT MAX(timestamp) FROM message WHERE identity_id=?', (i['id'],)).fetchone()[0] or 0)
                for i in identities}


def live(unified, identity, last, now):
    if now - (last or 0) > QUIET_MS:
        return False
    if identity.get('network') == 'messenger':
        try:
            return unified.engine.status().get('account_configured') is not False
        except Exception:
            return True
    try:
        return signed_out_login.check(unified, identity, ask=False) is None
    except Exception:
        return True


def default(unified, person, now=None, last=None):
    """The identity id a merged person's reply goes to when the owner has not picked one, else None."""
    identities = person.get('identities') or []
    if len(identities) < 2:
        return None
    now = time.time() * 1000 if now is None else now
    last = newest(unified.store, identities) if last is None else last

    def rank(pair):
        n, identity = pair
        net = identity.get('network')
        return (not live(unified, identity, last.get(identity['id']), now), ORDER.index(net) if net in ORDER else len(ORDER), n)

    return min(enumerate(identities), key=rank)[1]['id']


def choose(unified, person, now=None):
    """(identity id a send with no identity named goes to, the newest message's timestamp in ms); rules 2-5 above."""
    identities = person.get('identities') or []
    if not identities:
        return None, 0
    if len(identities) < 2:
        return person.get('preferred_identity') or identities[0]['id'], 0
    now = time.time() * 1000 if now is None else now
    last = newest(unified.store, identities)
    top = max(identities, key=lambda i: last.get(i['id']) or 0)
    ts = last.get(top['id']) or 0
    picked = person.get('preferred_identity')
    if ts and now - ts < LIVE_MS and not (picked and (person.get('preferred_at') or 0) >= ts) and live(unified, top, ts, now):
        return top['id'], ts
    return picked or default(unified, person, now, last) or identities[0]['id'], ts


def reply_identity(unified, person):
    """The identity id a send goes to with no identity named (see choose())."""
    return choose(unified, person)[0]
