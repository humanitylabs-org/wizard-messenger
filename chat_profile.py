"""Issue 885: in Wizard-to-Wizard chats the owner's name travels inside the encrypted chat, never in a public profile.

With the `private-profiles` switch on, Messenger stops publishing the name in its Nostr profile (kind 0): the name
stays on this box, and the first time the switch is on the published profile is emptied once (name, display_name,
about, picture). The name goes instead into each Wizard chat as an ordinary encrypted chat message (kind 9 inside a
kind 445), sent when a chat is created or joined and again after a rename. wnd sends text only (issue 877), so the
profile rides as a hidden field in invisible Unicode tag characters (agent_label.hidden), after a plain first line
older clients show: "Wizard profile: James". Messenger hides these messages and keeps, per chat and per member, the
newest name it read, so names survive a restart. An invitation carries the inviter's profile in the group
description, which is part of the encrypted welcome, so the invited person sees who invites them before joining.

Reading works whatever this box's switch says: a peer with the switch on is still named for you.
Messenger has no profile picture of its own today, so only the name travels; `picture` is reserved in the field.

State lives in one JSON file beside the engine's data (`chat-profiles.json`):
  own          the owner's name, kept here (the published profile no longer carries it)
  names        {group: {member id: [name, created_at]}} the newest name each member sent in that chat
  invited_by   {group: name} the name in an invitation's encrypted group description
  made         [group] chats this box made (their description is the owner's own name)
  sent         {group: name} the name this box last sent into that chat
  cleared      true once the switch-on work started (switching off publishes the name again)
  clear_passes how many more times the emptied profile goes out, clear_at not before then (seconds)
  announced    {group: seconds} when the chat got its one system line
"""
import json
import os
import threading
import time
from pathlib import Path

import agent_label

SWITCH = 'private-profiles'
LINE = 'Names and pictures now stay inside this chat'
FIRST = 'Wizard profile: '
NAME_MAX = 80
# The emptied profile is published this many times, this many seconds apart (a relay can refuse one right after
# others; issue 885 run: the second relay took the third try).
CLEAR_PASSES = 6
CLEAR_EVERY = 20


def clean(value):
    return agent_label.clean_name(value, NAME_MAX)


def message_text(name):
    """The plaintext of one in-chat profile message."""
    name = clean(name)
    return FIRST + name + agent_label.hidden({'v': 1, 'profile': {'name': name}})


def read(plaintext):
    """The profile ({'name'}) a chat message carries, or None for every other message."""
    if not isinstance(plaintext, str) or not plaintext.startswith(FIRST):
        return None
    field = agent_label.field(plaintext)[1]
    profile = field.get('profile') if isinstance(field, dict) and field.get('v') == 1 else None
    if not isinstance(profile, dict):
        return None
    name = clean(profile.get('name'))
    return {'name': name} if name else None


def description(name):
    """An invitation's group description: the inviter's profile, inside the encrypted welcome."""
    name = clean(name)
    return message_text(name) if name else None


def short_npub(npub):
    """Until a name arrives: the first 8 and last 4 characters of the address."""
    return npub[:8] + '…' + npub[-4:] if isinstance(npub, str) and len(npub) > 16 else (npub or '')


class ChatProfiles:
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
        state = {'own': clean(data.get('own')), 'cleared': data.get('cleared') is True}
        for key in ('clear_passes', 'clear_at'):
            value = data.get(key)
            state[key] = value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0
        state['made'] = [g for g in data.get('made') or [] if isinstance(g, str)] if isinstance(data.get('made'), list) else []
        for key in ('names', 'invited_by', 'sent', 'announced'):
            value = data.get(key)
            state[key] = value if isinstance(value, dict) else {}
        return state

    def _save(self):
        tmp = self.path.with_name(self.path.name + '.tmp')
        tmp.write_text(json.dumps(self.state, sort_keys=True))
        os.replace(tmp, self.path)

    # ---- the owner's own name ----
    def own(self):
        return self.state['own']

    def set_own(self, name):
        name = clean(name)
        with self.lock:
            if not name or name == self.state['own']:
                return False
            self.state['own'] = name
            self._save()
            return True

    def cleared(self):
        return self.state['cleared']

    def set_cleared(self, value, passes=0):
        with self.lock:
            self.state['cleared'] = bool(value)
            self.state['clear_passes'] = passes
            self.state['clear_at'] = 0
            self._save()

    def clear_due(self):
        return self.state['clear_passes'] > 0 and self.clock() >= self.state['clear_at']

    def clear_done(self):
        with self.lock:
            self.state['clear_passes'] = max(0, self.state['clear_passes'] - 1)
            self.state['clear_at'] = self.clock() + CLEAR_EVERY
            self._save()

    # ---- what this box sent ----
    def needs_send(self, group):
        own = self.state['own']
        return bool(own) and self.state['sent'].get(group) != own

    def sent(self, group, name):
        with self.lock:
            self.state['sent'][group] = name
            self.state['announced'].setdefault(group, int(self.clock()))
            self._save()

    # ---- what others sent ----
    def learn(self, group, member, name, at):
        """Keep the newest name `member` sent in `group`. True when it changed what this box shows."""
        name = clean(name)
        if not name or not isinstance(member, str) or not member:
            return False
        at = at if isinstance(at, (int, float)) and not isinstance(at, bool) else 0
        with self.lock:
            chat = self.state['names'].setdefault(group, {})
            old = chat.get(member)
            if isinstance(old, list) and len(old) == 2 and (old[1] >= at or old[0] == name):
                return False  # an older message, or the same name again
            chat[member] = [name, at]
            self._save()
            return True

    def made(self, group):
        """This box made the chat: its description names the owner, never the other side."""
        with self.lock:
            if group not in self.state['made']:
                self.state['made'].append(group)
                self._save()

    def made_here(self, group):
        return group in self.state['made']

    def learn_invite(self, group, description_text):
        found = read(description_text)
        if not found:
            return False
        with self.lock:
            if self.state['invited_by'].get(group) == found['name']:
                return False
            self.state['invited_by'][group] = found['name']
            self._save()
            return True

    def name(self, group, ids):
        """The newest in-chat name of the member known by any of `ids`, or ''."""
        chat = self.state['names'].get(group) or {}
        best = None
        for ident in ids:
            hit = chat.get(ident)
            if isinstance(hit, list) and len(hit) == 2 and (best is None or hit[1] > best[1]):
                best = hit
        return best[0] if best else ''

    def inviter(self, group):
        return self.state['invited_by'].get(group) or ''

    def notices(self, group):
        """The chat's one system line, from when its name first went into it."""
        at = self.state['announced'].get(group)
        if not isinstance(at, (int, float)):
            return []
        return [{'id': 'private-profiles:%s' % group, 'kind': 'private_profiles', 'text': LINE, 'created_at': int(at)}]
