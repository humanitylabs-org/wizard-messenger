"""Issue 895: in a Wizard-to-Wizard chat each side sees which kind of AI, if any, reads the other side of the chat.

Three classes, the class first and the provider name after it, never a model name:
  none     "No agent"
  private  "Private · Tinfoil"      (an agent on Tinfoil, or only Messenger's own Tinfoil features for that chat)
  cloud    "Cloud agent · ChatGPT"  (any other agent; "Cloud agent" when the box cannot tell the provider)

Each box works out its own class per chat (web.ViewServer.agent_read, documented in docs/agent-disclosure.md) and
tells the other side inside the chat: an ordinary encrypted chat message (kind 9 inside a kind 445, the carrier of
issue 885's in-chat profile), never a public profile or a relay-visible tag. wnd sends text only (issue 877), so the
class rides as a hidden field in invisible Unicode tag characters (agent_label.hidden) after a plain first line that
other Marmot clients may show: "Wizard agent: No agent". It goes out when the chat is first seen, whenever the class
changes and at most once a day as a refresh. Messenger hides these messages, keeps per chat and per member the newest
one it read (so it survives a restart), and adds one line to the thread whenever the other side's class changes.
Declared, not enforced: no consent gate, nothing is blocked.

State lives in one JSON file beside the engine's data (`agent-disclosure.json`):
  sent   {group: {state, at}}                 what this box last told that chat, and when (seconds)
  seen   {group: {member id: {state, at}}}    the newest declaration each member sent (at = its message time)
  lines  {group: [{id, member, old, new, at}]} one entry per change of the other side, newest last (capped)
  rev    {group: n}                           bumped on every change, so the inbox mirror refreshes an open chat
"""
import json
import os
import threading
import time
from pathlib import Path

import agent_label

FIRST = 'Wizard agent: '
CLASSES = ('none', 'private', 'cloud')
RANK = {'none': 0, 'private': 1, 'cloud': 2}
REFRESH = 24 * 3600
LINES_MAX = 50
# Provider ids an agent may declare (the Agent Service's agent `model.provider`) -> the only words shown.
PROVIDERS = {'anthropic': 'Claude', 'claude': 'Claude', 'openai': 'ChatGPT', 'chatgpt': 'ChatGPT', 'codex': 'ChatGPT',
             'tinfoil': 'Tinfoil', 'google': 'Gemini', 'gemini': 'Gemini', 'xai': 'Grok', 'grok': 'Grok',
             'mistral': 'Mistral', 'openrouter': 'OpenRouter', 'deepseek': 'DeepSeek'}


def provider_label(value):
    """A provider id or label -> the words shown ('' when it is not one we can name; never a model name)."""
    if not isinstance(value, str):
        return ''
    text = value.strip()
    known = PROVIDERS.get(text.lower())
    if known:
        return known
    return text if text in PROVIDERS.values() else ''


def state(cls='none', provider='', until=None):
    """One declaration: {'class', 'provider', 'until'}; anything malformed reads as no agent."""
    cls = cls if cls in CLASSES else 'none'
    provider = provider_label(provider) if cls != 'none' else ''
    if cls == 'private':
        provider = provider or 'Tinfoil'
    until = int(until) if cls != 'none' and isinstance(until, (int, float)) and not isinstance(until, bool) and until > 0 else None
    return {'class': cls, 'provider': provider, 'until': until}


def live(found, now=None):
    """A declaration whose grant has ended reads as no agent, even before the other box says so."""
    if found and found.get('until') and found['until'] <= (now if now is not None else time.time()):
        return state()
    return found


def same(a, b):
    return bool(a) and bool(b) and a.get('class') == b.get('class') and a.get('provider') == b.get('provider') and a.get('until') == b.get('until')


def short(found):
    """Header words without the expiry: "No agent" / "Private · Tinfoil" / "Cloud agent · ChatGPT" / "Cloud agent"."""
    if not found or found.get('class') == 'none':
        return 'No agent'
    if found['class'] == 'private':
        return 'Private · ' + (found.get('provider') or 'Tinfoil')
    return 'Cloud agent · ' + found['provider'] if found.get('provider') else 'Cloud agent'


def message_text(found):
    """The plaintext of one declaration message (the first line is all another Marmot client may show)."""
    found = state(found.get('class'), found.get('provider'), found.get('until'))
    return FIRST + short(found) + agent_label.hidden({'v': 1, 'agent_read': found})


def read(plaintext):
    """The declaration a chat message carries, or None for every other message."""
    if not isinstance(plaintext, str) or not plaintext.startswith(FIRST):
        return None
    field = agent_label.field(plaintext)[1]
    found = field.get('agent_read') if isinstance(field, dict) and field.get('v') == 1 else None
    if not isinstance(found, dict) or found.get('class') not in CLASSES:
        return None
    return state(found.get('class'), found.get('provider'), found.get('until'))


def strictest(states):
    """The strictest class present (cloud over private over none), or no agent."""
    best = state()
    for found in states:
        if found and RANK.get(found.get('class'), 0) > RANK[best['class']]:
            best = found
    return best


def own_state(agents, tinfoil_chat=False):
    """This box's declaration for one chat (docs/agent-disclosure.md). agents: every agent that may read Messenger,
    as {level, provider?, until?} (Wizard agents with the provider the gateway declared for them, agent keys, the app
    key). Any agent above No access reads the chats: private only when every such agent is known to run on Tinfoil,
    else cloud, named only when they all declared the same provider (fail honest: plain "Cloud agent"). With no such
    agent, a Catch me up grant for that chat (Messenger's own Tinfoil feature) makes it private; tinfoil_chat is that
    grant ({'until': seconds or None}, or True), and its expiry travels as until."""
    active = [a for a in agents if isinstance(a, dict) and a.get('level') not in (None, 'no_access')]
    if active:
        labels = {provider_label(a.get('provider')) for a in active}
        ends = [a.get('until') for a in active]
        until = max(ends) if all(isinstance(e, (int, float)) and e for e in ends) else None
        if labels == {'Tinfoil'}:
            return state('private', 'Tinfoil', until)
        named = labels - {'Tinfoil'}
        return state('cloud', named.pop() if len(named) == 1 and '' not in labels else '', until)
    if not tinfoil_chat:
        return state()
    return state('private', 'Tinfoil', tinfoil_chat.get('until') if isinstance(tinfoil_chat, dict) else None)


def change_text(name, new):
    name = name or 'Their'
    who = name + "'s agent" if name != 'Their' else 'Their agent'
    if new['class'] == 'none':
        return who + ' stopped reading this chat'
    if new['class'] == 'private':
        return who + ' is now private (' + (new.get('provider') or 'Tinfoil') + ')'
    return who + ' now reads this chat via ' + new['provider'] if new.get('provider') else who + ' now reads this chat (cloud)'


class AgentDisclosure:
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
        data = data if isinstance(data, dict) else {}
        return {k: data[k] if isinstance(data.get(k), dict) else {} for k in ('sent', 'seen', 'lines', 'rev')}

    def _save(self):
        tmp = self.path.with_name(self.path.name + '.tmp')
        tmp.write_text(json.dumps(self.state, sort_keys=True))
        os.replace(tmp, self.path)

    # ---- what this box tells each chat ----
    def needs_send(self, group, current):
        last = self.state['sent'].get(group)
        if not isinstance(last, dict) or not same(last.get('state'), current):
            return True
        return self.clock() - (last.get('at') or 0) >= REFRESH

    def sent(self, group, current):
        with self.lock:
            changed = not same((self.state['sent'].get(group) or {}).get('state'), current)
            self.state['sent'][group] = {'state': current, 'at': int(self.clock())}
            if changed:
                self.state['rev'][group] = self.state['rev'].get(group, 0) + 1
            self._save()

    def last_sent(self, group):
        return (self.state['sent'].get(group) or {}).get('state')

    # ---- what the other side declared ----
    def learn(self, group, member, found, at):
        """Keep the newest declaration `member` sent in `group`. True when it changed what this box shows."""
        if not found or not isinstance(member, str) or not member:
            return False
        at = at if isinstance(at, (int, float)) and not isinstance(at, bool) else 0
        with self.lock:
            chat = self.state['seen'].setdefault(group, {})
            old = chat.get(member)
            if isinstance(old, dict) and (old.get('at') or 0) > at:
                return False  # an older message (a page of history read again)
            chat[member] = {'state': found, 'at': at}
            if isinstance(old, dict) and same(old.get('state'), found):
                self._save()  # the daily refresh: nothing new to show
                return False
            before = old.get('state') if isinstance(old, dict) else None
            if before or found['class'] != 'none':
                lines = self.state['lines'].setdefault(group, [])
                lines.append({'id': '%s:%s:%d' % (group[:16], member[:16], int(at)), 'member': member, 'old': before, 'new': found, 'at': int(at)})
                del lines[:-LINES_MAX]
            self.state['rev'][group] = self.state['rev'].get(group, 0) + 1
            self._save()
            return True

    def rev(self, group):
        return self.state['rev'].get(group, 0)

    def theirs(self, group, own_ids=()):
        """{member id: declaration} for every other member that has declared, with ended grants read as none."""
        now = self.clock()
        chat = self.state['seen'].get(group) or {}
        return {m: live(v.get('state'), now) for m, v in chat.items() if m not in own_ids and isinstance(v, dict) and v.get('state')}

    def notices(self, group, name_of=lambda member: ''):
        """The thread lines: one per change of the other side's class."""
        return [{'id': 'agent-read:' + line['id'], 'kind': 'agent_read', 'text': change_text(name_of(line['member']), line['new']),
                 'created_at': line['at']} for line in self.state['lines'].get(group) or [] if isinstance(line, dict) and line.get('new')]
