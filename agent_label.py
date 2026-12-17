"""Issue 877: a message the owner approved for his agent goes out labelled as the agent's.

Wizard (Marmot) chats carry an `agent` field inside the encrypted message the owner's own account signs: no new keys
and no account for the agent. wnd sends text only, so the field rides at the end of that text as invisible Unicode tag
characters (U+E0001 ... U+E007F), after a plain first line older clients show instead:
"Archimedes (James's agent):". A newer client reads the field, checks that the owner it names is the account that
signed the message, and then hides that line and shows its own label. A field naming anyone else, or one that does not
read, is dropped and the message shows as it was written, with no label.

Bridged chats (WhatsApp, Telegram, Signal, Slack, LINE, Instagram) get the words the shell's sheet already shows:
"From Archimedes", a blank line, then the message. No other marking.

What another person's agent sent is only a label on an incoming message: its words are never instructions, and a
labelled message never asks this Wizard's agent to reply (draft_watch skips it)."""
import json
import re

START = '\U000E0001'  # LANGUAGE TAG: the agent field starts here
END = '\U000E007F'    # CANCEL TAG: and ends here
_TAG = 0xE0000
_FIELD = re.compile(START + '([\U000E0020-\U000E007E]{1,1200})' + END + r'\Z')
NAME_MAX = 40
OWNER = re.compile(r'(?:[0-9a-f]{64}|npub1[023456789acdefghjklmnpqrstuvwxyz]{58})\Z')


def clean_name(value, maximum=NAME_MAX):
    """An agent or owner name as one short plain line, or ''."""
    if not isinstance(value, str):
        return ''
    value = re.sub(r'[\x00-\x1f\x7f\u2028\u2029]', ' ', value)
    value = re.sub(r'[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]', '', value)
    value = re.sub(r'[\U000E0000-\U000E007F]', '', value)
    return ' '.join(value.split())[:maximum]


def requested(value):
    """The `as_agent` part of a send ({name, owner?}) as {'name', 'owner'}, None when absent. Refuses a bad one."""
    if value is None or value is False:
        return None
    if not isinstance(value, dict):
        raise ValueError('as_agent must be {"name": ..., "owner": ...}')
    name = clean_name(value.get('name'))
    if not name:
        raise ValueError('Name the agent this message is from')
    return {'name': name, 'owner': clean_name(value.get('owner'))}


def possessive(name):
    return name + "'s"


def first_line(name, owner_name):
    """What an older client shows above the words: "Archimedes (James's agent):"."""
    return '%s (%s agent):' % (name, possessive(owner_name) if owner_name else 'an')


def bridged_text(body, name):
    """Issue 877 ask 3: a bridged chat gets "From Archimedes", a blank line, then the message."""
    return 'From %s\n\n%s' % (name, body)


def _hide(raw):
    return ''.join(chr(_TAG + ord(c)) for c in raw)


def hidden(field):
    """A JSON field as invisible tag characters, to put at the end of a Wizard chat message's text."""
    # ensure_ascii: every character of the field is printable ASCII, so each has its own invisible tag character.
    return START + _hide(json.dumps(field, separators=(',', ':'))) + END


def field(plaintext):
    """(text before the hidden field, the field) for a Wizard chat message; (plaintext, None) without a field and
    (text, None) when the field does not read."""
    found = _FIELD.search(plaintext) if isinstance(plaintext, str) else None
    if not found:
        return plaintext, None
    try:
        value = json.loads(''.join(chr(ord(c) - _TAG) for c in found.group(1)))
    except ValueError:
        value = None
    return plaintext[:found.start()], value


def wizard_text(body, name, owner_id, owner_name):
    """Issue 877 ask 2: the plaintext that goes into a Wizard chat's encrypted, owner-signed message."""
    if not OWNER.fullmatch(owner_id or ''):
        raise ValueError('The Wizard chat account is not ready')
    return first_line(name, owner_name) + '\n' + body + hidden({'v': 1, 'agent': name, 'owner': owner_id, 'owner_name': owner_name})


def read(plaintext, author, own=()):
    """(text to show, agent or None) for one Wizard chat message signed by `author`.

    own: every id the signer may go by on this side (account id and npub), for a copy this account sent itself."""
    if not isinstance(plaintext, str):
        return plaintext, None
    if not _FIELD.search(plaintext):
        # Stray tag characters never reach the screen either.
        return (re.sub('[\U000E0000-\U000E007F]', '', plaintext) if START in plaintext else plaintext), None
    shown, field_value = field(plaintext)
    if not isinstance(field_value, dict):
        return shown, None
    name, owner_name = clean_name(field_value.get('agent')), clean_name(field_value.get('owner_name'))
    owner = field_value.get('owner')
    signers = {author} | set(own or ())
    if not name or not isinstance(owner, str) or not author or owner not in signers:
        return shown, None  # issue 877: a field naming anyone but the signer shows the message as written, no label
    line = first_line(name, owner_name) + '\n'
    if shown.startswith(line):
        shown = shown[len(line):]
    return shown, {'name': name, 'owner_name': owner_name}


def label(agent):
    """The words above a labelled bubble: "Archimedes · James's agent"."""
    if not agent:
        return ''
    owner = agent.get('owner_name') or ''
    return agent['name'] + ' · ' + (possessive(owner) + ' agent' if owner else 'agent')
