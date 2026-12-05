"""Tell the owner when a network stops working for their account, and when it works again (issue 544).

Switch `network-warnings` (off by default). Issue 540's BridgeHealth already knows when a network refuses a connected
account (a locked Instagram keeps the bridge CONNECTED while every request fails). With the switch on, Messenger's
background loop calls `check()` about once a minute: for every network BridgeHealth watches, it compares "refused or
not" with what it last told the owner, and on a change posts ONE Notifications item through phone_notify (tagged
app:messenger; a tap opens Messenger):
- it starts: "Instagram is refusing your account. Open Instagram to unlock it, then reconnect in Messenger";
- it works again: "Instagram works again".
What was told is kept in the store (kv `account_alerts`: {network: refused-since}), so a restart never repeats an alert.
With the switch off nothing is posted and that memory is cleared, so turning it on tells the owner about a problem
that is going on right now. The banner in that network's open chats is the view's half (static/unified.js).
"""
from __future__ import annotations

import json
import threading
import time

SWITCH = 'network-warnings'
KV = 'account_alerts'
EVERY = 60


def network_name(network):
    import bridge_health
    return bridge_health.NAMES.get(network, network.capitalize())


def refused_note(network, since):
    name = network_name(network)
    return {'key': 'account:%s:refused:%s' % (network, since), 'chat': None, 'home': True,
            'title': '%s isn\'t working' % name, 'priority': 'high',
            'message': '%s is refusing your account. Open %s to unlock it, then reconnect in Messenger.' % (name, name)}


def back_note(network, at):
    name = network_name(network)
    return {'key': 'account:%s:back:%s' % (network, at), 'chat': None, 'home': True,
            'title': '%s works again' % name, 'priority': 'default',
            'message': 'Messenger can send and receive your %s messages again.' % name}


def told(store):
    try:
        value = json.loads(store.get(KV) or '{}')
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def configured(connectors, network):
    try:
        connectors.config(network)
        return True
    except Exception:
        return False


def check(unified, post=None, now=None):
    """One pass: post an alert for every network whose state changed since the last one told. Returns the notes."""
    connectors = getattr(unified, 'connectors', None)
    health = getattr(connectors, 'account_health', None)
    if health is None:
        return []
    store = unified.store
    if not unified.switch_on(SWITCH):
        if store.get(KV):
            store.put(KV, '')
        return []
    import bridge_health
    if post is None:
        import phone_notify
        post = phone_notify.notifier(unified).add
    before = told(store)
    after, notes = dict(before), []
    for network in bridge_health.PATTERNS:
        if not configured(connectors, network):
            after.pop(network, None)  # disconnected or switched off: nothing to tell about it any more
            continue
        refused = health.refused(network)
        if refused and network not in after:
            after[network] = refused['since']
            notes.append(refused_note(network, refused['since']))
        elif not refused and network in after:
            del after[network]
            notes.append(back_note(network, int(now if now is not None else time.time())))
    if after != before:
        store.put(KV, json.dumps(after, sort_keys=True) if after else '')
    for note in notes:
        post(note)
    return notes


def watch(unified, every=EVERY):
    """Messenger's background loop for this (runs with Messenger closed too)."""
    stop = unified.stop

    def run():
        # The first pass waits too: a test or a restart closing the store right after start never races it.
        while not stop.wait(every):
            try:
                import signin_alerts
                signin_alerts.check(unified)  # issue 637: on for everyone, not behind network-warnings
            except Exception:
                pass
            try:
                check(unified)
            except Exception:
                pass  # a store or bridge hiccup never stops the loop
    thread = threading.Thread(target=run, name='account-alerts', daemon=True)
    thread.start()
    return thread
