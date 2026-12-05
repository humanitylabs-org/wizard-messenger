"""One notification when LINE needs a fresh sign-in (issue 637, bug fix, on for everyone).

When the LINE bridge's saved E2EE keys are out of date (beeper/line bridge state BAD_CREDENTIALS with
`line-e2ee-key-missing` and RELOGIN, also sent again at every bridge start while `ForceFullE2EELogin` is set), new LINE
messages arrive as "[Unable to decrypt LINE message.]" notices. Before this, every one of them was posted to
Notifications as its own message, and nothing told the owner what to do.

Now:
- a locked LINE notice never notifies by itself (phone_notify.incoming hands it here instead);
- Messenger's background loop (account_alerts.watch, about once a minute, also right after a locked notice arrives)
  reads the LINE account's state from the bridge (Connectors.status: connection 'signin'), and the first time it sees
  LINE needing a sign-in it posts ONE Notifications item, "LINE needs you to sign in again", whose tap opens Messenger
  on the LINE sign-in card (`#signin=line`);
- what was told is kept in the store (kv `signin_alerts`: {network: since}), so restarts never repeat it; it is
  forgotten once LINE is connected again, so a later loss of the keys notifies again.
"""
from __future__ import annotations

import json
import threading
import time

KV = 'signin_alerts'
NETWORKS = ('line',)
NAMES = {'line': 'LINE'}


def note(network, since):
    name = NAMES.get(network, network.capitalize())
    return {'key': 'signin:%s:%s' % (network, since), 'chat': None, 'home': True, 'open': 'signin=' + network,
            'title': '%s needs you to sign in again' % name, 'priority': 'high',
            'message': "New %s messages can't be unlocked until you sign in to %s again. Tap to sign in." % (name, name)}


def told(store):
    try:
        value = json.loads(store.get(KV) or '{}')
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _configured(connectors, network):
    try:
        connectors.config(network)
        return True
    except Exception:
        return False


def check(unified, post=None, now=None):
    """One pass over the watched networks: post the sign-in note for a network that newly needs a sign-in, forget it
    once the network is connected again. Returns the notes posted."""
    connectors = getattr(unified, 'connectors', None)
    if connectors is None:
        return []
    store = unified.store
    if post is None:
        import phone_notify
        post = phone_notify.notifier(unified).add
    before = told(store)
    after, notes = dict(before), []
    for network in NETWORKS:
        if not _configured(connectors, network):
            after.pop(network, None)
            continue
        try:
            status = connectors.status(network)
        except Exception:
            continue  # the bridge didn't answer: nothing new is known
        if status.get('connection') == 'signin':
            if network not in after:
                after[network] = int(now if now is not None else time.time())
                notes.append(note(network, after[network]))
        elif status.get('state') == 'connected':
            after.pop(network, None)
    if after != before:
        store.put(KV, json.dumps(after, sort_keys=True) if after else '')
    for n in notes:
        post(n)
    return notes


_soon_lock = threading.Lock()


def check_soon(unified, delay=2.0):
    """A locked LINE message just arrived: look at LINE's state off the sync thread, once per burst."""
    if getattr(unified, '_signin_check_pending', False):
        return
    with _soon_lock:
        if getattr(unified, '_signin_check_pending', False):
            return
        unified._signin_check_pending = True

    def run():
        try:
            if not unified.stop.wait(delay):
                check(unified)
        except Exception:
            pass
        finally:
            unified._signin_check_pending = False
    threading.Thread(target=run, name='signin-alert', daemon=True).start()
