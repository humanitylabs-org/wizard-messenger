"""WhatsApp group invites (issue 700): an invite is a card with Join group, never the bridge's command text.

mautrix-whatsapp (v0.2610.0 pkg/msgconv/wa-misc.go `convertGroupInviteMessage`) bridges a WhatsApp group invite as a
plain text line: the sender's caption, a rule, then 'This invitation to join "<group>" expires at <time>. Reply to this
message with `!wa accept` to accept the invite.' (or, when the invite is broken, '... cannot be accepted.'). The
invite's code lives in the bridge's own database and in the event's `fi.mau.whatsapp.invite` block; the only way in is
the bridge command `accept`, sent as a reply to that invite event (pkg/connector/commands.go `fnAccept`), which answers
with a notice ("Successfully accepted the invite, the portal should be created momentarily" or its error).

Messenger reads the bridge's fixed sentence (so invites stored before this change show as cards too), shows the card
(group, who invited, expiry; expired or broken invites get no button) and the chat list says "👥 Group invite · <group>".
Join sends the command as the owner's own line in that chat, through the same owner sender as any message (the bridge
takes a line that starts with its command prefix as a command and never forwards it to WhatsApp), waits for the
bridge's answer and remembers the invite as joined; neither the command nor the answer becomes a chat line
(UnifiedInbox.ingest skips them). The new group's chat is found by the invite's group jid (the portal's bridge info).
Owner only: the route sits under /api/unified/messages/<id>/invite, which permissions.capability_for maps to no agent
capability, and there is no MCP tool.
"""
import json
import re
import secrets
import threading
import time
from calendar import timegm
from typing import NoReturn
from urllib.parse import quote

from engine import EngineError
from spam_block import PREFIX  # the bridges' command prefixes (issue 511)

KV = 'group_invites'
NETWORKS = ('whatsapp',)
ANSWER_WAIT = 30.0  # seconds the owner waits for the bridge's answer (it joins on WhatsApp first)
GROUP_WAIT = 20.0   # then how long Join waits for the new group's chat to arrive
POLL = 0.6
ERROR_MAX = 300
LABEL = '👥 Group invite'

# The rule mautrix's HTMLToText makes of <hr/>; with no caption the body starts with it (HTMLToText trims).
_SEP = r'\s*(?:\A|\n)[ \t]*(?:-{3,}|_{3,}|\*{3,})[ \t]*\n\s*'
INVITE = re.compile(r'\A(?:(?P<caption>.*?)' + _SEP + r')?This invitation to join "(?P<group>.*)" expires at (?P<expires>[^\n]+?)\. '
                    r'(?:Reply to this message with `?(?P<prefix>![a-z]{1,16}) accept`? to accept the invite|'
                    r'(?P<broken>However, the invite message is broken or unsupported and cannot be accepted))\.\s*\Z', re.S)
STAMP = re.compile(r'\A(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)(?:\.\d+)? ([+-])(\d\d)(\d\d)\b')
# Our own command line (and any line like it: the bridge takes it as a command, so it never reaches anyone).
COMMAND = re.compile(r'![a-z]{1,16} accept\s*\Z')
# The bridge's answers to `accept` (pkg/connector/commands.go fnAccept) and bridgev2's generic command refusals.
DONE = 'Successfully accepted the invite'
# Only the accept-specific ones: a generic refusal ("Not logged in") is skipped while the room is pending().
REPLY = re.compile(r'(?:Successfully accepted the invite|Failed to accept group invite|You must reply to a group invite message|'
                   r'That doesn\'t look like a group invite message|You can\'t accept your own invites)')


def _fail(code, message, status=400) -> NoReturn:
    raise EngineError(code, message, status)


def expires_ms(text):
    """Milliseconds since the epoch for Go's time.Time string ("2026-12-11 04:23:57 +0000 UTC"), else None. Pure."""
    match = STAMP.match((text or '').strip())
    if not match:
        return None
    try:
        base = timegm(time.strptime(match.group(1), '%Y-%m-%d %H:%M:%S'))
    except ValueError:
        return None
    offset = (int(match.group(3)) * 60 + int(match.group(4))) * 60
    return (base - offset if match.group(2) == '+' else base + offset) * 1000


def parse(body):
    """{group, caption, expires (ms or None), broken} for a bridged WhatsApp group invite line, else None. Pure."""
    if not isinstance(body, str) or 'This invitation to join "' not in body:
        return None
    match = INVITE.match(body.strip())
    if not match:
        return None
    return {'group': match.group('group').strip()[:200], 'caption': (match.group('caption') or '').strip(),
            'expires': expires_ms(match.group('expires')), 'broken': bool(match.group('broken'))}


def snippet(body):
    """The chat-list / notification line for an invite ("👥 Group invite · Book club"), else None. Pure."""
    invite = parse(body)
    if not invite:
        return None
    return LABEL + (' · ' + invite['group'] if invite['group'] else '')


def is_command(body):
    """True for an accept command line (ours, or one typed by hand: the bridge never forwards it). Pure."""
    return isinstance(body, str) and bool(COMMAND.fullmatch(body.strip()))


def is_reply(body):
    """True for a bridge's answer to an accept command. Pure."""
    return isinstance(body, str) and bool(REPLY.match(body.strip().lstrip('⚠️ ')))


def bridge_error(body):
    text = ' '.join((body or '').split()).lstrip('⚠️ ').strip()
    text = re.sub(r'^Failed to accept group invite:\s*', '', text)
    return text[:ERROR_MAX] or 'no reason given'


def _state(inbox):
    st = inbox.__dict__.get('_group_invite')
    if st is None:
        st = inbox.__dict__.setdefault('_group_invite', {'lock': threading.Lock(), 'pending': {}})
    return st


def pending(inbox, room):
    """True while Messenger waits for (or has just had) the bridge's answer in this room."""
    until = _state(inbox)['pending'].get(room)
    return bool(until and until > time.monotonic())


def states(store):
    """{message_id: {state: 'joined'|'ignored', at, jid?}}."""
    try:
        data = json.loads(store.get(KV) or '{}')
    except ValueError:
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, dict)} if isinstance(data, dict) else {}


def _save(store, data):
    store.put(KV, json.dumps(data, sort_keys=True))


def group_chat(store, jid, name=None):
    """The person id of the WhatsApp group chat for this jid (by the portal's bridge info), else None."""
    if not isinstance(jid, str) or not jid:
        return None
    with store.db() as db:
        rows = db.execute("SELECT i.person_id,m.json FROM identity i JOIN room_meta m ON m.room=i.address "
                          "WHERE i.network='whatsapp' AND i.kind='group' AND m.json LIKE ?", ('%' + jid + '%',)).fetchall()
    for person_id, raw in rows:
        try:
            if json.loads(raw).get('channel_id') == jid:
                return person_id
        except (ValueError, AttributeError):
            continue
    return None


def view_row(row, known, store, now_ms=None):
    """Turn a decorated timeline row that is an invite into its card: row['invite'], the caption as the text. In place."""
    if row.get('msgtype') != 'm.text' or row.get('deleted') or row.get('outgoing'):
        return
    invite = parse(row.get('original'))
    if not invite:
        return
    now_ms = time.time() * 1000 if now_ms is None else now_ms
    mark = known.get(row.get('id')) or {}
    card = {'group': invite['group'], 'expires': invite['expires'], 'broken': invite['broken'],
            'expired': bool(invite['expires'] and invite['expires'] <= now_ms), 'state': mark.get('state') or 'open'}
    if card['state'] == 'joined':
        card['chat'] = group_chat(store, mark.get('jid'))
    row['invite'], row['original'], row['translated'] = card, invite['caption'], None


def _row(inbox, message_id):
    with inbox.store.db() as db:
        row = db.execute('SELECT m.id,m.original,m.outgoing,m.deleted,m.msgtype,i.network,i.address FROM message m '
                         'JOIN identity i ON i.id=m.identity_id WHERE m.id=?', (message_id,)).fetchone()
    if not row:
        _fail('not_found', 'No such message', 404)
    invite = parse(row['original']) if row['msgtype'] == 'm.text' and not row['deleted'] and not row['outgoing'] else None
    if not invite or row['network'] not in NETWORKS:
        _fail('not_an_invite', 'That message is not a group invite', 409)
    return row, invite


def _answer(inbox, room, event_id, wait):
    """Wait for the bridge's answer to our command: None when it joined, else its error words."""
    bot = '@whatsappbot:messenger.internal'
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
            content = event.get('content') or {}
            if event.get('sender') == bot and event.get('type') == 'm.room.message' and content.get('msgtype') == 'm.notice':
                body = content.get('body') or ''
                return None if body.strip().startswith(DONE) else bridge_error(body)
        if time.monotonic() >= deadline:
            return 'no answer from WhatsApp. Try again in a minute.'
        time.sleep(POLL)


def _jid(inbox, room, message_id):
    """The invite's group jid from the bridge's fi.mau.whatsapp.invite block (None when the event can't be read)."""
    try:
        event = inbox.mx(inbox.room(room) + '/event/' + quote(message_id, safe=''))
    except EngineError:
        return None
    meta = ((event or {}).get('content') or {}).get('fi.mau.whatsapp.invite') if isinstance(event, dict) else None
    jid = meta.get('jid') if isinstance(meta, dict) else None
    return jid if isinstance(jid, str) and jid.endswith('@g.us') else None


def join(inbox, message_id, wait=ANSWER_WAIT, group_wait=GROUP_WAIT):
    """Accept the invite on WhatsApp, remember it, and give the new group's chat once it has arrived."""
    row, invite = _row(inbox, message_id)
    if invite['broken']:
        _fail('invite_broken', 'WhatsApp sent this invite in a form that can\'t be accepted here. Open it in WhatsApp on your phone.', 409)
    if invite['expires'] and invite['expires'] <= time.time() * 1000:
        _fail('invite_expired', 'This invite has expired. Ask for a new one.', 409)
    room = row['address']
    st = _state(inbox)
    with st['lock']:
        mark = states(inbox.store).get(message_id) or {}
        if mark.get('state') != 'joined':
            st['pending'][room] = time.monotonic() + wait + 60
            txn = 'wizard-invite-' + secrets.token_hex(8)
            try:
                sent = inbox.mx(inbox.room(room) + '/send/m.room.message/' + txn, 'PUT',
                                {'msgtype': 'm.text', 'body': PREFIX.get(row['network'], '!wa') + ' accept', 'm.relates_to': {'m.in_reply_to': {'event_id': message_id}}})
            except EngineError as error:
                st['pending'][room] = time.monotonic() + 60
                _fail('invite_failed', 'WhatsApp could not be asked: ' + error.message, 502)
            event_id = (sent or {}).get('event_id') if isinstance(sent, dict) else None
            if not event_id:
                _fail('invite_failed', 'WhatsApp could not be asked. Try again.', 502)
            error = _answer(inbox, room, event_id, wait)
            st['pending'][room] = time.monotonic() + 60  # a late copy of the answer in the sync is still not a chat line
            if error:
                _fail('invite_refused', 'WhatsApp did not let you join: ' + error, 502)
            mark = {'state': 'joined', 'at': int(time.time() * 1000), 'group': invite['group']}
            jid = _jid(inbox, room, message_id)
            if jid:
                mark['jid'] = jid
            data = states(inbox.store)
            data[message_id] = mark
            _save(inbox.store, data)
            inbox.store.changed()
    chat, deadline = group_chat(inbox.store, mark.get('jid')), time.monotonic() + group_wait
    while not chat and mark.get('jid') and time.monotonic() < deadline:
        time.sleep(POLL)
        chat = group_chat(inbox.store, mark.get('jid'))
    return {'id': message_id, 'state': 'joined', 'group': invite['group'], 'chat': chat}


def ignore(inbox, message_id, undo=False):
    """Fold the card to Ignored (nothing goes to WhatsApp), or bring it back."""
    _row(inbox, message_id)
    with _state(inbox)['lock']:
        data = states(inbox.store)
        if (data.get(message_id) or {}).get('state') == 'joined':
            _fail('invite_joined', 'You already joined this group', 409)
        if undo:
            data.pop(message_id, None)
        else:
            data[message_id] = {'state': 'ignored', 'at': int(time.time() * 1000)}
        _save(inbox.store, data)
    inbox.store.changed()
    return {'id': message_id, 'state': 'open' if undo else 'ignored'}


def dispatch(inbox, message_id, payload):
    """POST /api/unified/messages/<id>/invite {action: join|ignore|unignore}."""
    action = (payload or {}).get('action') if isinstance(payload, dict) else None
    if action == 'join':
        return join(inbox, message_id)
    if action in ('ignore', 'unignore'):
        return ignore(inbox, message_id, undo=action == 'unignore')
    _fail('invalid_action', 'Unknown invite action')
