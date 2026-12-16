"""Issue 845: a merged chat (one person on several networks) replies on the most secure network both sides use.

Order, most secure first (James, 16 Dec 2026): Wizard (Wizard-to-Wizard, end-to-end encrypted), Signal, WhatsApp
(end-to-end by default), Telegram (ordinary chats are not), then every other network in the chat's own order (newest
first). Only live chats count: a chat whose login is signed out on this box, a Wizard chat with no Wizard account, or
a chat with no message either way for 90 days drops below every live one.

The owner's own pick ("Replying on ▾", saved as person.preferred_identity) always wins; replying to a message still
switches to that message's network in the composer. A chat on one network is left as it was.
"""
from __future__ import annotations

import time

import signed_out_login

ORDER = ('messenger', 'signal', 'whatsapp', 'telegram')
QUIET_MS = 90 * 86400 * 1000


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


def default(unified, person, now=None):
    """The identity id a merged person's reply goes to when the owner has not picked one, else None."""
    identities = person.get('identities') or []
    if len(identities) < 2:
        return None
    now = time.time() * 1000 if now is None else now
    last = newest(unified.store, identities)

    def rank(pair):
        n, identity = pair
        net = identity.get('network')
        return (not live(unified, identity, last.get(identity['id']), now), ORDER.index(net) if net in ORDER else len(ORDER), n)

    return min(enumerate(identities), key=rank)[1]['id']


def reply_identity(unified, person):
    """The identity id a send goes to with no identity named: the owner's pick, else default(), else the first."""
    return person.get('preferred_identity') or default(unified, person) or person['identities'][0]['id']
