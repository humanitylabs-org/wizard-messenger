"""Report spam & block from the chat menu (issue 511, switch `spam-block`).

The owner holds a one-to-one chat (or opens its ⋯), confirms, and Messenger asks that chat's bridge to block the
person on the network, reporting them as spam where the network takes a report, then takes the chat out of every
list. Nothing is deleted: Settings > Blocked lists the chat with Unblock, which unblocks them on the network and
brings the chat back with its history.

How the bridge is asked: every pinned bridge here (mautrix-go v0.32: our Telegram image, WhatsApp, Signal, Meta) has
the bridge command `block-user [--report-spam]` / `unblock-user` in a one-to-one portal room. Messenger sends it as
the owner's own line in that room, through the same owner sender as any message (the bridge treats a line that
starts with its command prefix as a command and never forwards it to the network). The bridge answers in the room:
a ✅ reaction on the command means done, a notice is its real error ("Failed to block user: ..."), which the owner
sees. The Matrix block event (com.beeper.block_user) would do the same, but its refusals never come back (message
status events are off on every bridge), so the command is the one way to show the bridge's own words. Telegram runs
contacts.block + messages.reportSpam; Signal reports the last received messages; WhatsApp, Instagram and Facebook
only block (their bridges answer "spam reporting is not supported").

Owner only: the routes sit under /api/unified (people/<id>/block, people/<id>/unblock, blocked), which
permissions.capability_for maps to no agent capability, and there is no MCP tool. The command line and the bridge's
answer never become chat lines (UnifiedInbox.ingest skips them). With the switch off nothing is offered, the routes
answer 404, and every chat shows as before (a chat blocked earlier shows again; it stays blocked on the network).
"""
import json
import re
import secrets
import threading
import time
from pathlib import Path
from typing import NoReturn

from engine import EngineError

SWITCH = 'spam-block'
# Network -> whether its bridge takes a spam report with the block. Others (LINE, Slack, ...) are never offered.
NETWORKS = {'telegram': True, 'signal': True, 'whatsapp': False, 'instagram': False, 'facebook': False}
# The bridges' command prefixes (bridge.command_prefix in plumbing/<network>-template.json, read at start; these
# are the same values, for a copy without the templates).
PREFIXES = {'telegram': '!tg', 'signal': '!signal', 'whatsapp': '!wa', 'instagram': '!ig', 'facebook': '!fb'}
KV = 'blocked_chats'
ROOM_FEATURES = 'com.beeper.room_features'
ANSWER_WAIT = 30.0  # seconds the owner waits for the bridge's answer (Telegram reports, Signal reports 3 lines)
POLL = 0.6
ERROR_MAX = 300
DONE_KEYS = ('✅', '✅\ufe0f')  # bridgev2 reacts "✅️" (with a variation selector)


def _fail(code, message, status=400) -> NoReturn:
    raise EngineError(code, message, status)


def _prefixes():
    out = dict(PREFIXES)
    root = Path(__file__).parent / 'plumbing'
    for network in NETWORKS:
        try:
            config = json.loads((root / (network + '-template.json')).read_text())
        except (OSError, ValueError):
            continue
        prefix = (config.get('bridge') or {}).get('command_prefix') or config.get('command_prefix')
        if isinstance(prefix, str) and re.fullmatch(r'![a-z]{1,16}', prefix):
            out[network] = prefix
    return out


PREFIX = _prefixes()
# Our own command lines (and any line like them: the bridge takes it as a command, so it never reaches anyone).
COMMAND = re.compile(r'(?:%s) (?:un)?block-user(?: --report-spam)?\s*\Z' % '|'.join(re.escape(p) for p in sorted(set(PREFIX.values()))))
# The bridge's replies to block-user / unblock-user (mautrix-go bridgev2/commands managechat.go, startchat.go, handler.go).
REPLY = re.compile(r'(?:Failed to block user|This command can only be used in DM portals|You\'re not logged in|'
                   r'This bridge does not support blocking users|Handling your command panicked|'
                   r'That command (?:can only be ran in portal rooms|requires you to be logged in|is limited to bridge administrators))')


def command(network, block, report):
    """The bridge command for one chat. Pure."""
    return PREFIX[network] + (' block-user' + (' --report-spam' if report else '') if block else ' unblock-user')


def is_command(body):
    """True for a block/unblock command line (ours, or one typed by hand: the bridge never forwards it). Pure."""
    return isinstance(body, str) and bool(COMMAND.fullmatch(body.strip()))


def is_reply(body):
    """True for a bridge's answer to a block/unblock command. Pure."""
    return isinstance(body, str) and bool(REPLY.match(body.strip().lstrip('⚠️ ')))


def offer(networks):
    """What the menu offers for a one-to-one chat on these networks: {label, report} or None. Pure.
    Every network of the chat must be able to block (else nothing is offered); the label says Report only when every
    one of them also reports spam."""
    networks = [n for n in networks or [] if n]
    if not networks or any(n not in NETWORKS for n in networks):
        return None
    report = all(NETWORKS[n] for n in networks)
    return {'label': 'Report spam & block' if report else 'Block & delete', 'report': report}


def bridge_error(body):
    """The words to show from a bridge's refusal notice. Pure."""
    text = ' '.join((body or '').split()).lstrip('⚠️ ').strip()
    text = re.sub(r'^Failed to block user:\s*', '', text)
    return text[:ERROR_MAX] or 'no reason given'


def _state(inbox):
    st = inbox.__dict__.get('_spam_block')
    if st is None:
        st = inbox.__dict__.setdefault('_spam_block', {'lock': threading.Lock(), 'pending': {}})
    return st


def pending(inbox, room):
    """True while Messenger waits for (or has just had) a bridge answer in this room."""
    until = _state(inbox)['pending'].get(room)
    return bool(until and until > time.monotonic())


def blocked(inbox):
    """{room: {person_id, network, name, reported, at}} of the chats blocked from Messenger."""
    try:
        data = json.loads(inbox.store.get(KV) or '{}')
    except ValueError:
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, dict)} if isinstance(data, dict) else {}


def _save(inbox, data):
    inbox.store.put(KV, json.dumps(data, sort_keys=True))


def hidden(inbox):
    """Rooms the chat lists leave out: the blocked ones, while the switch is on."""
    if not inbox.switch_on(SWITCH):
        return set()
    return set(blocked(inbox))


def _label(network):
    try:
        from connectors import PROVIDERS
        return PROVIDERS[network].label
    except Exception:  # pragma: no cover - always there on a box
        return network.title()


def _chats(inbox, person_id):
    person = inbox.store.person(person_id)
    chats = [i for i in person.get('identities') or [] if i.get('kind') == 'person']
    if not chats or len(chats) != len(person.get('identities') or []):
        _fail('block_unsupported', 'Only a one-to-one chat can be blocked', 409)
    return person, chats


def _features(inbox, room):
    try:
        state = inbox.mx(inbox.room(room) + '/state')
    except EngineError:
        return None
    for event in state if isinstance(state, list) else []:
        if isinstance(event, dict) and event.get('type') == ROOM_FEATURES and isinstance(event.get('content'), dict):
            return event['content']
    return None


def _answer(inbox, network, room, event_id, wait):
    """Wait for the bridge's answer to our command: None when done, else its error words."""
    bot = '@' + network + 'bot:messenger.internal'
    deadline = time.monotonic() + wait
    while True:
        try:
            page = inbox.mx(inbox.room(room) + '/messages?dir=b&limit=30')
        except EngineError:
            page = {}
        for event in page.get('chunk') or [] if isinstance(page, dict) else []:
            if not isinstance(event, dict):
                continue
            if event.get('event_id') == event_id:
                break  # older than our command: not an answer
            if event.get('sender') != bot:
                continue
            content = event.get('content') or {}
            relates = content.get('m.relates_to') or {}
            if event.get('type') == 'm.reaction' and relates.get('event_id') == event_id and relates.get('key') in DONE_KEYS:
                return None
            if event.get('type') == 'm.room.message' and content.get('msgtype') == 'm.notice':
                return bridge_error(content.get('body'))
        if time.monotonic() >= deadline:
            return 'no answer from the bridge. Try again in a minute.'
        time.sleep(POLL)


def _ask(inbox, chat, block, report, wait):
    network, room = chat['network'], chat['address']
    st = _state(inbox)
    st['pending'][room] = time.monotonic() + wait + 60
    txn = 'wizard-block-' + secrets.token_hex(8)
    try:
        sent = inbox.mx(inbox.room(room) + '/send/m.room.message/' + txn, 'PUT',
                        {'msgtype': 'm.text', 'body': command(network, block, report)})
    except EngineError as error:
        st['pending'][room] = time.monotonic() + 60
        _fail('block_failed', _label(network) + ' could not be asked: ' + error.message, 502)
    event_id = (sent or {}).get('event_id') if isinstance(sent, dict) else None
    if not event_id:
        _fail('block_failed', _label(network) + ' could not be asked. Try again.', 502)
    error = _answer(inbox, network, room, event_id, wait)
    st['pending'][room] = time.monotonic() + 60  # a late copy of the answer in the sync is still not a chat line
    if error:
        what = 'block' if block else 'unblock'
        _fail('block_refused', '%s did not %s them: %s' % (_label(network), what, error), 502)


def block(inbox, person_id, payload, wait=ANSWER_WAIT):
    """Block this chat's person on every network of the chat (reporting spam where the network can), then hide it."""
    person, chats = _chats(inbox, person_id)
    choice = offer([c['network'] for c in chats])
    if not choice:
        _fail('block_unsupported', 'This network cannot block from Messenger', 409)
    payload = payload if isinstance(payload, dict) else {}
    report = choice['report'] and payload.get('report') is not False
    with _state(inbox)['lock']:
        for chat in chats:
            features = _features(inbox, chat['address'])
            if features is not None and features.get('block_user') is not True:
                _fail('block_unsupported', _label(chat['network']) + ' cannot block in this chat', 409)
            if report and features is not None and features.get('report_spam') is not True:
                report = False
        done = []
        for chat in chats:
            if chat['address'] in blocked(inbox):
                continue
            _ask(inbox, chat, True, report, wait)
            data = blocked(inbox)
            data[chat['address']] = {'person_id': person['id'], 'network': chat['network'], 'name': person.get('display_name') or '',
                                     'reported': report, 'at': int(time.time() * 1000)}
            _save(inbox, data)
            done.append(chat['network'])
            _read_all(inbox, chat)
    inbox.store.changed()
    return {'person_id': person['id'], 'blocked': True, 'reported': report, 'networks': done or [c['network'] for c in chats]}


def _read_all(inbox, chat):
    """A blocked chat's old unread lines stop counting (box-side read mark only: no read receipt goes to them)."""
    with inbox.store.db() as db:
        row = db.execute('SELECT MAX(timestamp) FROM message WHERE identity_id=?', (chat['id'],)).fetchone()
    if row and row[0]:
        inbox.store.touch_identity(chat['id'], last_read_ts=row[0])
    else:
        inbox.store.touch_identity(chat['id'])


def unblock(inbox, person_id, wait=ANSWER_WAIT):
    """Unblock this person on the network and bring the chat back."""
    with _state(inbox)['lock']:
        data = blocked(inbox)
        rooms = [room for room, v in data.items() if v.get('person_id') == person_id]
        if not rooms:
            _fail('not_blocked', 'This chat is not blocked', 409)
        try:
            person = inbox.store.person(person_id)
            chats = {i['address']: i for i in person.get('identities') or []}
        except EngineError:
            chats = {}
        for room in rooms:
            chat = chats.get(room)
            if chat:
                _ask(inbox, chat, False, False, wait)
                inbox.store.touch_identity(chat['id'])
            data = blocked(inbox)
            data.pop(room, None)
            _save(inbox, data)
    inbox.store.changed()
    return {'person_id': person_id, 'blocked': False}


def listing(inbox):
    """Settings > Blocked: one row per person, newest first."""
    people = {}
    for room, v in blocked(inbox).items():
        pid = v.get('person_id')
        if not isinstance(pid, str):
            continue
        row = people.setdefault(pid, {'person_id': pid, 'name': v.get('name') or '', 'networks': [], 'reported': False, 'at': 0})
        if v.get('network') not in row['networks']:
            row['networks'].append(v.get('network'))
        row['reported'] = row['reported'] or v.get('reported') is True
        row['at'] = max(row['at'], v.get('at') or 0)
    return {'blocked': sorted(people.values(), key=lambda r: -r['at'])}


def dispatch(inbox, method, suffix, payload):
    """suffix: ['blocked'] or ['people', <id>, 'block'|'unblock']."""
    if not inbox.switch_on(SWITCH):
        _fail('not_found', 'No such unified inbox route', 404)
    if suffix == ['blocked'] and method == 'GET':
        return listing(inbox)
    if len(suffix) == 3 and suffix[0] == 'people' and method == 'POST':
        if suffix[2] == 'block':
            return block(inbox, suffix[1], payload)
        if suffix[2] == 'unblock':
            return unblock(inbox, suffix[1])
    _fail('not_found', 'No such unified inbox route', 404)
