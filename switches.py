"""Messenger's own feature switches, kept on the box for its owner (wizard.app-switches/1).

The WizardOS Tracker's Try it toggle, Messenger's Settings and the agent all read and set the same state here, so a
switch no longer differs per device. Every switch is off until the owner turns it on. A switch that was approved
(Drafts at top, issue 150; the photo speed switches, issue 468; New group, issue 397; Add contact on Telegram, issue 399; Postgres message store, issue 451; Any emoji as a reaction, issue 471; Hold to select words, issue 591; the Messages list in AI chats' look, issue 640; the finished Messages list on the phone, issue 655; Settings in one list, issue 559; Report spam & block, issue 511; Mark all read, issue 585; Warn when a network stops working, issue 544; Draft a reply, issue 566; Network icons in the Messages tile menu, wizard-ux issue 2874; Hold Unread for Mark all read, issue 818; Look up points at the words, issue 837) leaves this list and its behaviour is simply on; a stored value for it is ignored.
The Human chats header (issue 514) and Tabs at the bottom (issue 528) left it too: the Messages list (issues 640, 655)
replaced the list they changed, and issue 711 removed that list at every size.
"""
import json
import os
import tempfile
import threading
import time
from pathlib import Path

CONTRACT = 'wizard.app-switches/1'

SWITCHES = (
    {'id': 'photo-timings', 'name': 'Photo timings',
     'description': 'Messages measures how fast photos appear (box ready on arrival, thumbnail, tap to picture, black '
                    'frames) per network and shows the numbers in Settings. Only times and sizes, never content.',
     'default': False,
     'issues': ['humanitylabs-org/wizard-messenger#168']},
    {'id': 'calls', 'name': 'Calls',
     'description': 'Encrypted voice and video calls from your own Wizard. Turning it on starts the call server on '
                    'your box (LiveKit); turning it off stops it again.',
     'default': False,
     'issues': ['humanitylabs-org/wizard-messenger#445']},
    {'id': 'forward-to-chat', 'name': 'Forward to a person or chat',
     'description': 'Messages get Forward next to Forward to Wizard (hold a message, or Select several): pick one or '
                    'more chats, recent first, add a note if you like, and Send. Each copy arrives as a normal message '
                    'marked Forwarded; photos, videos, voice notes and files go from your Wizard at full quality and '
                    'an album stays one album.',
     'default': False,
     'issues': ['humanitylabs-org/wizard-messenger#521']},
    {'id': 'lean-backups', 'name': 'Faster updates',
     'description': 'Messages tells your Wizard which of its folders only hold copies it can make again (its photo and video '
                    'cache and the chat server\'s thumbnails), so backups leave them out, including the one taken '
                    'before every update. Updates keep Messages offline for a shorter time and backups get smaller. '
                    'After restoring a backup, older photos load once more from where they came from.',
     'default': False,
     'issues': ['humanitylabs-org/wizard-messenger#563']},
    {'id': 'delivered-ticks', 'name': 'Delivered ticks',
     'description': 'Your sent messages show a grey ✓✓ once they reached the other person\'s phone, before the bright '
                    '✓✓ once they read it, the way WhatsApp does. Works in one-to-one chats on networks that report '
                    'delivery (WhatsApp, Signal, Google Messages); elsewhere it stays ✓ until read.',
     'default': False,
     'issues': ['humanitylabs-org/wizard-messenger#721']},
    {'id': 'file-previews', 'name': 'File previews',
     'description': 'A file in a chat shows a small picture of what it is above its name: the first page of a PDF, or '
                    'the picture itself for an image sent as a file. Your Wizard draws it once and keeps it; tapping '
                    'the file opens it as before.',
     'default': False,
     'issues': ['humanitylabs-org/wizard-messenger#769']},
    {'id': 'signin-link', 'name': 'Sign in from a signed-out chat',
     'description': 'When a chat\'s account is signed out, "Sign in to LINE again" (or WhatsApp, Telegram...) in the '
                    'line in place of the message box becomes a link: tap it and that network\'s sign-in opens.',
     'default': False,
     'issues': ['humanitylabs-org/wizard-messenger#774']},
    # Issue 792 (wizard-os DECISIONS no. 118): a cloud switch. It sends personal data off the box, so it stays off until
    # the owner flips it himself, the flip is recorded, and nothing else (a default, an update, a stored value with no
    # record) ever turns it on. Never approve it on for everyone.
    {'id': 'tidy-transcripts', 'name': 'Tidy voice-note transcripts',
     'description': 'When you tap Transcribe on a voice note, its text goes once to Tinfoil, which adds paragraphs, '
                    'punctuation and capitals without changing a word. Off: the transcript is saved exactly as it was '
                    'heard and nothing leaves your Wizard.',
     'default': False,
     'cloud': {'sends': 'the transcript of a voice note you tap Transcribe on',
               'to': 'Tinfoil, through the Wizard Tinfoil app, which verifies Tinfoil\'s secure enclave first'},
     'issues': ['humanitylabs-org/wizard-messenger#792']},
    # Issue 807: the owner's own tabs beside All and Unread (inbox_tabs.py keeps them on the box).
    {'id': 'filter-tabs', 'name': 'Your own tabs next to Unread',
     'description': 'A + at the end of the All · Unread bar saves the filter you have on (for example WhatsApp and '
                    'Unread, a label, Medium or Groups) as your own tab there, up to three. One tap shows it again; '
                    'hold it (or right-click) to rename, move or remove it. Your tabs are kept on your Wizard, so '
                    'every device shows them.',
     'default': False,
     'issues': ['humanitylabs-org/wizard-messenger#807']},
    # Issue 812: Copy image in a photo message's menu (static/unified.js copyImage).
    {'id': 'copy-image', 'name': 'Copy image',
     'description': 'Hold a photo (or right-click it) and the menu offers Copy image next to Save: the picture goes to '
                    'your clipboard, ready to paste into another chat, a document or Wizard\'s Chats. In an album it '
                    'copies the photo you held.',
     'default': False,
     'issues': ['humanitylabs-org/wizard-messenger#812']},
    # Issue 855: Telegram GIFs and stickers in every chat (unified.py pick_form / pick_elsewhere / send_marmot_pick).
    {'id': 'gifs-everywhere', 'name': 'GIFs and stickers in every chat',
     'description': 'GIFs and Stickers in the smiley picker of every chat, not only Telegram: WhatsApp, Signal, Instagram, Facebook, X, LINE, LinkedIn, Slack, Google Messages and Wizard chats. They are your own Telegram saved GIFs, GIF search and sticker packs; your Wizard sends the file itself in the form that network takes (a looping GIF, a sticker, or a picture). Without Telegram connected the tabs say how to get them.',
     'default': False, 'reason': 'experimental',
     'issues': ['humanitylabs-org/wizard-messenger#855']},
)
_KNOWN = {s['id'] for s in SWITCHES}
CLOUD = {s['id'] for s in SWITCHES if s.get('cloud')}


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
        self.memory_flips = {}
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

    def _flips(self):
        """Issue 792: who turned each cloud switch on and when ({"<id>": {"by": ..., "at": <unix seconds>}})."""
        values = self.memory_flips if self.path is None else self._raw().get('owner_flips')
        if not isinstance(values, dict):
            return {}
        return {k: {'by': v['by'], 'at': v['at']} for k, v in values.items()
                if k in CLOUD and isinstance(v, dict) and isinstance(v.get('by'), str) and v['by']
                and isinstance(v.get('at'), int) and not isinstance(v.get('at'), bool)}

    def _write(self, values, feedback=None, flips=None):
        feedback = self._feedback() if feedback is None else feedback
        flips = self._flips() if flips is None else flips
        if self.path is None:
            self.memory = dict(values)
            self.memory_feedback = dict(feedback)
            self.memory_flips = dict(flips)
            return
        data = {'switches': values}
        if feedback:
            data['feedback'] = feedback
        if flips:
            data['owner_flips'] = flips
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix='.switches-', dir=str(self.path.parent))
        try:
            with os.fdopen(fd, 'w') as f:
                json.dump(data, f, sort_keys=True)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def _values(self):
        """Stored values; a cloud switch counts as on only with the owner's recorded flip (DECISIONS no. 118)."""
        values, flips = self._read(), self._flips()
        for k in CLOUD:
            if values.get(k) and k not in flips:
                values.pop(k)
        return values

    def is_on(self, switch_id):
        default = next((s['default'] for s in SWITCHES if s['id'] == switch_id), False)
        return self._values().get(switch_id, default)

    def listing(self):
        # Issue 217 (wizard-os docs/APP_SWITCHES.md, optional feedback fields): each switch also carries `tried` and
        # `vote` (null = no vote), so the shared Try new features section shows thumbs. The top-level `feedback` map
        # stays for Messenger's own section.
        # Issue 792: a cloud switch also carries `cloud` ({sends, to}) and, while on, `owner_flip` ({by, at}).
        values, feedback, flips = self._values(), self._feedback(), self._flips()
        out = []
        for s in SWITCHES:
            entry = {'id': s['id'], 'name': s['name'], 'description': s['description'],
                     'on': values.get(s['id'], s['default']), 'default': s['default'], 'issues': list(s['issues']),
                     'tried': feedback.get(s['id'], {}).get('tried') is True,
                     'vote': feedback.get(s['id'], {}).get('vote')}
            if s.get('reason'):  # issue 818 (wizard-os DECISIONS no. 119): why the switch exists
                entry['reason'] = s['reason']
            if s.get('cloud'):
                entry['cloud'] = dict(s['cloud'])
                if entry['on']:
                    entry['owner_flip'] = dict(flips[s['id']])
            out.append(entry)
        return {'contract': CONTRACT, 'switches': out, 'feedback': feedback}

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

    def set(self, switch_id, on, by=None):
        """`by` names the owner who flipped it (issue 792): a cloud switch turns on only with it, and the flip is
        recorded with the time. Only the owner-only switches POST passes it."""
        if switch_id not in _KNOWN:
            raise UnknownSwitch(switch_id)
        if on and switch_id in CLOUD and not (isinstance(by, str) and by):
            raise PermissionError('a cloud switch is turned on only by its owner')
        with self.lock:
            values = self._values()
            flips = self._flips()
            default = next(s['default'] for s in SWITCHES if s['id'] == switch_id)
            if on == default:
                values.pop(switch_id, None)
            else:
                values[switch_id] = on
            if switch_id in CLOUD:
                flips.pop(switch_id, None)
                if on:
                    flips[switch_id] = {'by': by, 'at': int(time.time())}
            feedback = self._feedback()
            if on:
                feedback[switch_id] = {**feedback.get(switch_id, {}), 'tried': True}
            self._write(values, feedback, flips)
            if switch_id in self.changed:
                self.changed[switch_id](values.get(switch_id, default))
        return self.listing()
