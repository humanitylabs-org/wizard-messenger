"""Does a connected account actually work? (issue 540)

A bridge can stay logged in with state_event CONNECTED while the network refuses every request for the account: a
locked or checkpointed Instagram account makes mautrix-meta log "Failed to handle frame ... failed to get thread info
for <thread>: 1357031: The content you requested cannot be displayed right now" for every incoming frame, and nothing
is bridged, but the bridge never changes its state (it only maps 1357001/1357004 to BAD_CREDENTIALS).

Each bridge also writes its warning and error lines (min_level warn since issue 562, json) to BRIDGE_ERROR_LOG in its own data folder
(connector_setup). BridgeHealth reads the new lines of that file and calls a network *refused* once REFUSALS lines
match the network's refusal patterns within WINDOW seconds, on at least two different chats. It stays refused until
one of these says the account works again:
- a newer incoming message from that network reached Messenger (`latest_incoming(network)`, milliseconds);
- the owner signed in again (`signed_in(network)`);
- QUIET seconds passed without another refusal.
Nothing here contacts the network or the bridge, and no message text is read: only the bridge's own error lines.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime

BRIDGE_ERROR_LOG = 'logs/wizard-errors.log'
# A json file writer next to stdout in every bridge's config (zeroconfig: max_size is in MB).
LOG_WRITER = {'type': 'file', 'format': 'json', 'filename': '/data/' + BRIDGE_ERROR_LOG, 'max_size': 1, 'max_backups': 1,
              'compress': False}
WINDOW = 30 * 60
REFUSALS = 5
QUIET = 6 * 3600
TAIL = 256 * 1024  # on the first read, only the newest part of the file matters
READ_MAX = 1024 * 1024

META = re.compile(r'\b1357031\b|checkpoint_required|challenge_required')
PATTERNS = {'instagram': META, 'facebook': META}
NAMES = {'instagram': 'Instagram', 'facebook': 'Facebook'}
TARGET = re.compile(r'\bfor (?:thread )?([0-9]{3,30})\b')


def reason(network):
    name = NAMES.get(network, network.capitalize())
    return '%s is refusing this account. Open %s to unlock it, then reconnect.' % (name, name)


def line_time(entry, fallback):
    value = entry.get('time')
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:  # zerolog writes RFC 3339 with nanoseconds; Python reads at most microseconds
            return datetime.fromisoformat(re.sub(r'(\.\d{6})\d+', r'\1', value).replace('Z', '+00:00')).timestamp()
        except ValueError:
            pass
    return fallback


def refusal(network, line, now):
    """(time, target) when this bridge log line is the network refusing the account, else None."""
    pattern = PATTERNS.get(network)
    if pattern is None:
        return None
    try:
        entry = json.loads(line)
    except ValueError:
        return None
    if not isinstance(entry, dict) or entry.get('level') not in ('error', 'fatal'):
        return None
    text = ' '.join(str(entry.get(k) or '') for k in ('error', 'message'))
    if not pattern.search(text):
        return None
    target = TARGET.search(text)
    return line_time(entry, now), (target.group(1) if target else None)


# Telegram's read position of a whole chat, asked at a start (plumbing/telegram-bridge/reads.patch): it often points at a
# message from before the history this box fetched, which is no lost receipt.
CATCH_UP = ('start', 'dialog sync')
LOST_READ = ('No target message found for read receipt', 'Failed to bridge read receipt')


def lost_read(line):
    """Is this bridge log line a contact's read receipt the bridge could not pass on? (issue 997)"""
    if 'read receipt' not in line:
        return False
    try:
        entry = json.loads(line)
    except ValueError:
        return False
    if not isinstance(entry, dict) or entry.get('message') not in LOST_READ:
        return False
    if entry.get('tg_event') in CATCH_UP:
        return False
    sender = entry.get('remote_sender')
    return isinstance(sender, dict) and not sender.get('is_from_me')  # the owner's own reads are not meant here


class Track:
    def __init__(self):
        self.file = None   # (inode, offset)
        self.recent = []   # [(time, target)] within WINDOW of the newest
        self.since = None  # refused since (s)
        self.last = None   # newest refusal (s)
        self.count = 0
        self.lost_reads = 0  # contacts' read receipts the bridge dropped, in the part of the log read so far
        self.cleared = 0.0  # a sign-in: refusals before this no longer count


class BridgeHealth:
    def __init__(self, root, latest_incoming=None, clock=time.time):
        """root: the data folder holding one folder per bridge (<root>/<network>/BRIDGE_ERROR_LOG)."""
        self.root = str(root)
        self.latest_incoming = latest_incoming
        self.clock = clock
        self.tracks = {}
        self.lock = threading.Lock()

    def path(self, network):
        return os.path.join(self.root, network, BRIDGE_ERROR_LOG)

    def signed_in(self, network):
        with self.lock:
            t = self.tracks.setdefault(network, Track())
            t.cleared, t.recent, t.since, t.last, t.count, t.lost_reads = self.clock(), [], None, None, 0, 0

    def lines(self, network, t):
        try:
            st = os.stat(self.path(network))
        except OSError:
            t.file = None
            return []
        inode, offset = t.file or (None, None)
        skip = False
        if inode is None:
            offset = max(0, st.st_size - TAIL)  # first read: only the newest part, from a line start
            skip = offset > 0
        elif inode != st.st_ino or offset > st.st_size:
            offset = 0  # the bridge rotated or cut the file
        if offset == st.st_size:
            t.file = (st.st_ino, offset)
            return []
        try:
            with open(self.path(network), 'rb') as f:
                f.seek(offset)
                chunk = f.read(READ_MAX)
        except OSError:
            return []
        if skip:
            cut = chunk.find(b'\n') + 1
            chunk, offset = chunk[cut:], offset + cut
        end = chunk.rfind(b'\n')
        if end < 0:
            t.file = (st.st_ino, offset)
            return []
        t.file = (st.st_ino, offset + end + 1)
        return chunk[:end].decode('utf-8', 'replace').splitlines()

    def feed(self, network, t, lines, now):
        for line in lines:
            t.lost_reads += lost_read(line)
            hit = refusal(network, line, now)
            if not hit or hit[0] <= t.cleared:
                continue
            at, target = hit
            t.last = max(t.last or at, at)
            t.recent = [r for r in t.recent if r[0] > at - WINDOW] + [hit]
            if t.since is None and len(t.recent) >= REFUSALS and len({r[1] or r[0] for r in t.recent}) >= 2:
                t.since, t.count = t.recent[0][0], 0
            if t.since is not None:
                t.count += 1

    def lost_reads(self, network):
        """How many read receipts of contacts the bridge says it could not match to a message (issue 997)."""
        with self.lock:
            t = self.tracks.setdefault(network, Track())
            self.feed(network, t, self.lines(network, t), self.clock())
            return t.lost_reads

    def refused(self, network):
        """None while the account works, else {'since', 'last', 'count', 'reason'} (times in seconds)."""
        if network not in PATTERNS:
            return None
        with self.lock:
            now = self.clock()
            t = self.tracks.setdefault(network, Track())
            self.feed(network, t, self.lines(network, t), now)
            if t.since is None:
                return None
            back = now - (t.last or now) > QUIET
            if not back and self.latest_incoming is not None:
                try:
                    newest = self.latest_incoming(network)
                except Exception:  # a store hiccup never hides or invents a warning
                    newest = None
                back = bool(newest) and newest / 1000 > (t.last or 0)
            if back:
                t.since, t.count, t.recent = None, 0, []
                return None
            return {'since': int(t.since), 'last': int(t.last or t.since), 'count': t.count, 'reason': reason(network)}
