"""Do the other side's read receipts reach Messages? (issue 997)

A sent message that stays on one check looks the same whether nobody read it, the network never says so, or the receipt
got lost on the way. This keeps, per network, when a contact's receipt was last heard and how many named a message that
Messages or the bridge could not find. Numbers and times only: no names, no chats, no message text.
"""
import json
import threading
import time

KEY = 'peer_reads'
# Slack's API has no "read by the other side" at all, and ChatGPT Dots talks to an AI that reads nothing later.
NEVER = frozenset({'slack', 'dots'})


class PeerReads:
    def __init__(self, store, bridge_lost=None):
        """bridge_lost(network): receipts the bridge itself could not match to a message (bridge_health)."""
        self.store = store
        self.bridge_lost = bridge_lost
        self.lock = threading.Lock()

    def _all(self):
        try:
            value = json.loads(self.store.get(KEY) or '{}')
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}

    def heard(self, network, at, matched):
        """One receipt of a contact. at: when the homeserver got it (ms), or None; matched: its message was found."""
        at = int(at / 1000) if isinstance(at, (int, float)) and at > 0 else int(time.time())
        with self.lock:
            stats = self._all()
            entry = stats.setdefault(network, {'last': 0, 'unmatched': 0})
            before = dict(entry)
            entry['last'] = max(entry['last'], at)
            entry['unmatched'] += 0 if matched else 1
            if entry != before:
                self.store.put(KEY, json.dumps(stats))

    def forget(self, network):
        """The network was disconnected: a later account starts at none heard."""
        with self.lock:
            stats = self._all()
            if stats.pop(network, None) is not None:
                self.store.put(KEY, json.dumps(stats))

    def health(self, network):
        """{'sends', 'last' (seconds, 0 = none heard yet), 'unmatched'} for the account's row in Settings."""
        if network in NEVER:
            return {'sends': False, 'last': 0, 'unmatched': 0}
        entry = self._all().get(network) or {}
        lost = self.bridge_lost(network) if self.bridge_lost else 0
        # Receipts from before this was counted left only the time of the newest message that was read.
        last = entry.get('last') or self.store.newest_peer_read(network) // 1000
        return {'sends': True, 'last': last, 'unmatched': entry.get('unmatched', 0) + lost}
