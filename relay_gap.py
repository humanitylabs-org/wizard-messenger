"""Issue 883: Wizard-to-Wizard messages expire from the relays 30 days after they were sent (NIP-40, engine patch
0003-relay-expiry). This box keeps its own history; what it can no longer get is anything sent while it was away for
longer than that. This small record on the box notices that gap, times invitations, and remembers which chat a fresh
invitation replaced, so a chat never goes silently empty.

State lives in one JSON file beside the engine's data (`relay-expiry.json`):
  last_alive     when this Wizard last ran with its messaging unlocked (seconds)
  gaps           [{from, to}] each stretch longer than RELAY_EXPIRY_SECONDS it was not running
  invites_seen   {group: first time this box listed that incoming invitation}
  invites_sent   {group: {at}} when this box sent that invitation, until the other side writes (joining sends
                 nothing, so an invitation with no answer for 30 days is all this side can know)
  replaced       {old unreadable group: the group of the fresh invitation that replaced it in the list}
"""
import json
import os
import threading
import time
from pathlib import Path

# The same fixed value as the engine patch: one window for everyone, never a setting.
RELAY_EXPIRY_SECONDS = 30 * 24 * 60 * 60
GAP_LINE = 'Messages from the time this Wizard was off for more than 30 days could not be fetched'
INVITE_EXPIRED = 'Invitation expired'
# How often a running box writes its heartbeat; far below the window, so a gap is never missed.
ALIVE_EVERY = 300
KEEP_GAPS = 20


def away_line(name):
    return 'You were away too long. Ask %s to add you again' % (name or 'them')


class RelayGap:
    def __init__(self, path, clock=time.time):
        self.path = Path(path)
        self.clock = clock
        self.lock = threading.Lock()
        self.state = self._load()

    def _load(self):
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        last = data.get('last_alive')
        state = {'last_alive': last if isinstance(last, (int, float)) and not isinstance(last, bool) else None,
                 'gaps': [g for g in data.get('gaps') or [] if isinstance(g, dict)
                          and all(isinstance(g.get(k), (int, float)) for k in ('from', 'to'))][-KEEP_GAPS:]}
        for key in ('invites_seen', 'invites_sent', 'replaced'):
            value = data.get(key)
            state[key] = value if isinstance(value, dict) else {}
        return state

    def _save(self):
        tmp = self.path.with_name(self.path.name + '.tmp')
        tmp.write_text(json.dumps(self.state, sort_keys=True))
        os.replace(tmp, self.path)

    def alive(self, now=None):
        """The box is running with its chats readable. A first beat after a long absence records the gap."""
        now = self.clock() if now is None else now
        with self.lock:
            last = self.state['last_alive']
            gap = last is not None and now - last > RELAY_EXPIRY_SECONDS
            if gap:
                self.state['gaps'] = (self.state['gaps'] + [{'from': int(last), 'to': int(now)}])[-KEEP_GAPS:]
            if gap or last is None or now - last >= ALIVE_EVERY or now < last:
                self.state['last_alive'] = int(now)
                self._save()
            return gap

    def gaps(self):
        with self.lock:
            return [dict(g) for g in self.state['gaps']]

    def recently_back(self, now=None):
        """Back from a long absence within the last 30 days: a chat that turns unreadable now is put down to it.
        Long after that, an unreadable chat has some other cause and stays hidden as before."""
        now = self.clock() if now is None else now
        return any(now - g['to'] <= RELAY_EXPIRY_SECONDS for g in self.gaps())

    def notices(self, rows):
        """System lines for one page of a chat: a gap shows in a chat that already had messages before it. What was
        lost is what was sent between going away and 30 days before coming back (the relays still had the rest), so
        the line sits where the fetched history starts again."""
        stamps = [seconds(r.get('created_at')) for r in rows]
        stamps = [s for s in stamps if s]
        if not stamps:
            return []
        oldest = min(stamps)
        lines = []
        for g in self.gaps():
            at = max(g['from'], g['to'] - RELAY_EXPIRY_SECONDS)
            if oldest < at:
                lines.append({'id': 'relay-gap:%d' % g['to'], 'kind': 'relay_gap', 'text': GAP_LINE, 'created_at': at})
        return lines

    def invite_seen(self, group, now=None):
        """When this box first listed an incoming invitation; it shows as expired 30 days on."""
        now = int(self.clock() if now is None else now)
        with self.lock:
            seen = self.state['invites_seen'].get(group)
            if not isinstance(seen, (int, float)):
                seen = self.state['invites_seen'][group] = now
                self._save()
            return now - seen > RELAY_EXPIRY_SECONDS

    def forget_invite(self, group):
        with self.lock:
            if self.state['invites_seen'].pop(group, None) is not None:
                self._save()

    def invite_sent(self, group, now=None):
        now = int(self.clock() if now is None else now)
        with self.lock:
            self.state['invites_sent'][group] = {'at': now}
            self._save()

    def answered(self, group):
        """The other side wrote in this chat: its invitation was accepted, so it never shows as expired."""
        with self.lock:
            if self.state['invites_sent'].pop(group, None) is not None:
                self._save()

    def invite_expired(self, group, now=None):
        now = self.clock() if now is None else now
        with self.lock:
            sent = self.state['invites_sent'].get(group)
        at = sent.get('at') if isinstance(sent, dict) else None
        return isinstance(at, (int, float)) and now - at > RELAY_EXPIRY_SECONDS

    def replace(self, old, new, hide):
        """A fresh invitation went out for `old`: it stops asking to be sent again, and leaves the list if `hide`."""
        with self.lock:
            if hide:
                self.state['replaced'][old] = new
            self.state['invites_sent'].pop(old, None)
            self._save()

    def replaced(self, group):
        with self.lock:
            return group in self.state['replaced']


def seconds(value):
    """A timeline stamp (seconds, milliseconds or an ISO string) in whole seconds; 0 when unknown."""
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return int(value / 1000) if value > 1e12 else int(value)
    if isinstance(value, str):
        if value.isdigit():
            return seconds(int(value))
        try:
            from datetime import datetime
            return int(datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp())
        except ValueError:
            return 0
    return 0
