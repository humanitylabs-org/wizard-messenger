"""Messenger's own feature switches, kept on the box for its owner (wizard.app-switches/1).

The WizardOS Tracker's Try it toggle, Messenger's Settings and the agent all read and set the same state here, so a
switch no longer differs per device. Every switch is off until the owner turns it on. A switch that was approved
(Drafts at top, issue 150; the photo speed switches, issue 468; New group, issue 397; Add contact on Telegram, issue 399; Postgres message store, issue 451; Any emoji as a reaction, issue 471; Hold to select words, issue 591; the Messages list in AI chats' look, issue 640) leaves this list and its behaviour is simply on; a stored value for it is ignored.
"""
import json
import os
import tempfile
import threading
from pathlib import Path

CONTRACT = 'wizard.app-switches/1'

SWITCHES = (
    {'id': 'photo-timings', 'name': 'Photo timings',
     'description': 'Messenger measures how fast photos appear (box ready on arrival, thumbnail, tap to picture, black '
                    'frames) per network and shows the numbers in Settings. Only times and sizes, never content.',
     'default': False,
     'issues': ['humanitylabs-org/wizard-messenger#168']},
    {'id': 'calls', 'name': 'Calls',
     'description': 'Encrypted voice and video calls from your own Wizard. Turning it on starts the call server on '
                    'your box (LiveKit); turning it off stops it again.',
     'default': False,
     'issues': ['humanitylabs-org/wizard-messenger#445']},
    {'id': 'spam-block', 'name': 'Report spam & block',
     'description': 'Hold a one-to-one chat (or open its ⋯) and pick Report spam & block: Messenger blocks them on the '
                    'network, reports them as spam where the network takes a report (Telegram, Signal), and takes the '
                    'chat out of your lists. WhatsApp, Instagram and Facebook say Block & delete. Settings > Blocked '
                    'unblocks them again and brings the chat back.',
     'default': False,
     'issues': ['humanitylabs-org/wizard-messenger#511']},
    {'id': 'human-chats-header', 'name': 'Human chats header',
     'description': 'The chat list is called Human chats and its header is one row: the All / Unread / Medium / Low '
                    'tabs, Search, Filters, your QR codes and ⋯ (which holds Settings), then the '
                    'chats straight away. The new-chat button is a + like in AI chats.',
     'default': False,
     'issues': ['humanitylabs-org/wizard-messenger#514']},
    {'id': 'forward-to-chat', 'name': 'Forward to a person or chat',
     'description': 'Messages get Forward next to Forward to Wizard (hold a message, or Select several): pick one or '
                    'more chats, recent first, add a note if you like, and Send. Each copy arrives as a normal message '
                    'marked Forwarded; photos, videos, voice notes and files go from your Wizard at full quality and '
                    'an album stays one album.',
     'default': False,
     'issues': ['humanitylabs-org/wizard-messenger#521']},
    {'id': 'bottom-tabs', 'name': 'Tabs at the bottom',
     'description': 'On a phone, Human chats\' whole top menu (the All / Unread / Medium / Low tabs, search, filters '
                    'and the other icons) moves to the bottom of the screen, right above Wizard\'s bar, in thumb '
                    'reach, looking exactly as it does at the top. Only the title stays on top. The desktop is '
                    'unchanged.',
     'default': False,
     'issues': ['humanitylabs-org/wizard-messenger#528']},
    {'id': 'network-warnings', 'name': 'Warn when a network stops working',
     'description': 'When a network refuses your connected account (for example Instagram after it locks the '
                    'account), that network\'s chats show a bar saying messages won\'t be delivered, and you get one '
                    'Notifications alert when it starts and one when it works again.',
     'default': False,
     'issues': ['humanitylabs-org/wizard-messenger#544']},
    {'id': 'settings-sheet', 'name': 'Settings in one list',
     'description': 'Settings opens as one sheet in the look of the apps menu: Accounts (one row per network, with '
                    'Connected or a Connect pill), Agent access (what each agent may do) and More (My QR codes, '
                    'Suggested merges, Notifications, Inbox view). Swipe it down to close. The header keeps only '
                    'Search and Settings, so the Messenger title fits on a phone.',
     'default': False,
     'issues': ['humanitylabs-org/wizard-messenger#559']},
    {'id': 'lean-backups', 'name': 'Faster updates',
     'description': 'Messenger tells your Wizard which of its folders only hold copies it can make again (its photo and video '
                    'cache and the chat server\'s thumbnails), so backups leave them out, including the one taken '
                    'before every update. Updates keep Messenger offline for a shorter time and backups get smaller. '
                    'After restoring a backup, older photos load once more from where they came from.',
     'default': False,
     'issues': ['humanitylabs-org/wizard-messenger#563']},
    {'id': 'draft-a-reply', 'name': 'Draft a reply',
     'description': 'A chat\'s ⋯ menu (and holding it in the list) gets Draft a reply: your agent writes one reply '
                    'draft for that chat right away, without keeping drafts ready there from then on. While it works '
                    'the chat says "Agent is drafting…" with Cancel, and the draft lands in the message box like any '
                    'agent draft. Needs an agent with Draft-only access.',
     'default': False,
     'issues': ['humanitylabs-org/wizard-messenger#566']},
    {'id': 'mark-all-read', 'name': 'Mark all read',
     'description': 'The chat list\'s ⋯ menu gets Mark all read whenever something is unread: one tap clears every '
                    'unread chat and group at once, on every network, the same as opening each one. The Unread '
                    'counts and the app badge go to zero, also on your other devices.',
     'default': False,
     'issues': ['humanitylabs-org/wizard-messenger#585']},
    {'id': 'bottom-filter', 'name': 'Filter at the bottom',
     'description': 'On a phone, the bar at the bottom of Messages is All, Unread and Filter instead of All, Unread, '
                    'Medium and Low. Filter opens its list upward from there, with Medium and Low under Priority next '
                    'to your labels, networks and types, and Settings and more at the end. While a filter is on, the '
                    'Filter tab shows its name. The Filter icon leaves the top bar. The desktop is unchanged.',
     'default': False,
     'issues': ['humanitylabs-org/wizard-messenger#646']},
)
_KNOWN = {s['id'] for s in SWITCHES}


VOTES = ('up', 'down')


class UnknownSwitch(KeyError):
    pass


class SwitchStore:
    """switches.json in Messenger's data dir: {"switches": {"<id>": true}, "feedback": {"<id>": {"tried": true,
    "vote": "up"}}}. Without a data dir, memory only. Feedback (issue 202, wizard-os 627) is what the owner did on Try
    new features: turned a switch on at least once, and an optional thumbs up or down. It stays on the box."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.lock = threading.Lock()
        self.memory = {}
        self.memory_feedback = {}
        # Issue 445: what runs when a switch is set (id -> fn(on)), e.g. the calls switch starts or stops LiveKit.
        self.changed = {}

    def _raw(self):
        if self.path is None:
            return {'switches': dict(self.memory), 'feedback': dict(self.memory_feedback)}
        try:
            raw = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}
        return raw if isinstance(raw, dict) else {}

    def _read(self):
        values = self._raw().get('switches')
        if not isinstance(values, dict):
            return {}
        return {k: v for k, v in values.items() if k in _KNOWN and isinstance(v, bool)}

    def _feedback(self):
        values = self._raw().get('feedback')
        if not isinstance(values, dict):
            return {}
        out = {}
        for k, v in values.items():
            if k not in _KNOWN or not isinstance(v, dict):
                continue
            entry = {'tried': v.get('tried') is True}
            if v.get('vote') in VOTES:
                entry['vote'] = v['vote']
            out[k] = entry
        return out

    def _write(self, values, feedback=None):
        feedback = self._feedback() if feedback is None else feedback
        if self.path is None:
            self.memory = dict(values)
            self.memory_feedback = dict(feedback)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix='.switches-', dir=str(self.path.parent))
        try:
            with os.fdopen(fd, 'w') as f:
                json.dump({'switches': values, 'feedback': feedback} if feedback else {'switches': values}, f,
                          sort_keys=True)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def is_on(self, switch_id):
        default = next((s['default'] for s in SWITCHES if s['id'] == switch_id), False)
        return self._read().get(switch_id, default)

    def listing(self):
        # Issue 217 (wizard-os docs/APP_SWITCHES.md, optional feedback fields): each switch also carries `tried` and
        # `vote` (null = no vote), so the shared Try new features section shows thumbs. The top-level `feedback` map
        # stays for Messenger's own section.
        values, feedback = self._read(), self._feedback()
        return {'contract': CONTRACT, 'switches': [
            {'id': s['id'], 'name': s['name'], 'description': s['description'],
             'on': values.get(s['id'], s['default']), 'default': s['default'], 'issues': list(s['issues']),
             'tried': feedback.get(s['id'], {}).get('tried') is True, 'vote': feedback.get(s['id'], {}).get('vote')}
            for s in SWITCHES], 'feedback': feedback}

    def vote(self, switch_id, vote):
        """Thumbs up or down (or None to take it back) for a switch on Try new features."""
        if switch_id not in _KNOWN:
            raise UnknownSwitch(switch_id)
        if vote is not None and vote not in VOTES:
            raise ValueError('vote')
        with self.lock:
            feedback = self._feedback()
            entry = dict(feedback.get(switch_id) or {'tried': False})
            entry.pop('vote', None)
            if vote:
                entry['vote'] = vote
            feedback[switch_id] = entry
            self._write(self._read(), feedback)
        return self.listing()

    def set(self, switch_id, on):
        if switch_id not in _KNOWN:
            raise UnknownSwitch(switch_id)
        with self.lock:
            values = self._read()
            default = next(s['default'] for s in SWITCHES if s['id'] == switch_id)
            if on == default:
                values.pop(switch_id, None)
            else:
                values[switch_id] = on
            feedback = self._feedback()
            if on:
                feedback[switch_id] = {**feedback.get(switch_id, {}), 'tried': True}
            self._write(values, feedback)
            if switch_id in self.changed:
                self.changed[switch_id](values.get(switch_id, default))
        return self.listing()
