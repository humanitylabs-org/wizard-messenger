"""Wizard OS inbox feed: one item per chat the Messenger badge counts as unread.

GET  /api/inbox      -> {"inbox": 1, "items": [...], "version": "...", "watch": "api/inbox/wait"}
                        read-only, one query, no side effects.
GET  /api/inbox/wait?v=<version>
                     -> long poll: the feed (changed: true) as soon as it differs from <version>, else after
                        ~25 s {"inbox": 1, "changed": false, "version": <version>}. While it waits it does no
                        DB work: it sleeps on the same in-process condition that wakes the Messenger view's own
                        long poll (UnifiedInbox.cond, notified by every store write), and re-reads the feed
                        (one ~1 ms query, shared by all waiters per store seq) only after a write.
POST /api/inbox/act  -> {"ok": true, ...}             'read' or 'reply' (owner's explicit action).

The feed mirrors the app badge (static/unified.js syncBadge): chats with unread
incoming messages, never muted, Medium or Low priority ones. Reading the chat anywhere
(opening it, Mark as read, this feed's 'read') moves last_read_ts past the
newest incoming message, so the item drops out by itself.
"""
import hashlib
import json
import re
import time

from engine import EngineError

KEY = re.compile(r'chat:([A-Za-z0-9_-]{1,64})\Z')
ITEMS_MAX = 200
TEXT_MAX = 2000
REPLY_MAX = 16384
ACTIONS = [
    {'id': 'reply', 'label': 'Reply', 'input': True},
    {'id': 'draft', 'label': 'Draft me a reply',
     'ask': 'Draft a reply to this Messenger chat for me to review in Messenger. Do not send it.'},
    {'id': 'read', 'label': 'Mark as read'},
]
# Same labels the Inbox rows show (snippet() in static/unified.js).
LABELS = {'m.image': '📷 Photo', 'm.video': '🎬 Video', 'm.audio': '🎵 Audio', 'm.file': '📎 File',
          'm.sticker': 'Sticker', 'm.location': '📍 Location'}
MD_LINK = re.compile(r'\[([^\]\n]{1,300})\]\((https?://[^)\s]+)\)')
STORY = re.compile(r'^>\s*(Replied|Reacted) to @(.+?)[\'’]s story', re.S)

UNREAD_SQL = '''
SELECT * FROM (
  SELECT i.person_id, i.id AS identity_id, p.display_name, i.kind, m.original, m.msgtype, m.media, m.sender, m.timestamp,
         COUNT(*) OVER (PARTITION BY i.person_id) AS n,
         ROW_NUMBER() OVER (PARTITION BY i.person_id ORDER BY m.timestamp DESC, m.id DESC) AS rn
  FROM identity i
  JOIN person p ON p.id = i.person_id
  JOIN message m ON m.identity_id = i.id AND m.timestamp > i.last_read_ts
  WHERE m.outgoing = 0 AND m.deleted = 0 AND p.muted = 0 AND p.low_priority = 0 AND p.medium_priority = 0
    AND i.kind IN ('person', 'group')
) WHERE rn = 1 ORDER BY timestamp DESC LIMIT ?
'''


def _plain(value):
    value = MD_LINK.sub(lambda m: m.group(1), value or '')
    value = re.sub(r'^>\s?', '', value, flags=re.M)
    return re.sub(r'\s*\n+\s*', ' ', value).strip()


def preview(row):
    """Plain-text line for the newest unread message (no HTML)."""
    original = row['original'] or ''
    story = STORY.match(original)
    if story:
        return ('❤️ ' if story.group(1) == 'Reacted' else '↩︎ ') + story.group(1) + ' to your story'
    try:
        media = json.loads(row['media']) if row['media'] else {}
    except ValueError:
        media = {}
    from unified import media_label, unavailable_label, unavailable_media
    status = bool(row['status_chat']) if 'status_chat' in row.keys() else False  # the WhatsApp Status Broadcast chat
    gone = row['msgtype'] == 'm.text' and unavailable_media(original, row['timestamp'] if 'timestamp' in row.keys() else None, status)
    if gone:
        original = gone[1]
    import group_invite
    invite = row['msgtype'] == 'm.text' and not gone and group_invite.snippet(original)
    if invite:
        original = ''  # issue 700: a group invite, never the bridge's accept instructions
    body = _plain(original)
    label = invite or (unavailable_label(gone[0]) if gone else media_label(row['msgtype'], media))
    if label:
        body = label + (' · ' + body if body and body != label else '')
    if row['kind'] == 'group' and row['sender']:
        body = row['sender'] + ': ' + body
    return body


def items(store):
    with store.db() as db:
        rows = db.execute(UNREAD_SQL, (ITEMS_MAX,)).fetchall()
        status = store.status_identities(db)
    out = []
    for row in rows:
        line = preview(dict(row, status_chat=row['identity_id'] in status))
        if row['n'] > 1:
            line = '%d new · %s' % (row['n'], line)
        out.append({
            'key': 'chat:' + row['person_id'],
            'title': (row['display_name'] or 'Chat').strip()[:200] or 'Chat',
            'text': line[:TEXT_MAX],
            'time': int(row['timestamp'] // 1000),
            'priority': 3,
            'open': '#chat=' + row['person_id'],
            'actions': ACTIONS,
        })
    return {'inbox': 1, 'items': out}


WATCH = 'api/inbox/wait'
HOLD_MAX = 25.0
WAITERS_MAX = 6      # one per open shell (phone, desktop, a spare tab); separate from the view's own long polls
SETTLE = 0.15        # a new message is several writes (message, identity, translation): check once after them


def version(feed_items):
    """Opaque etag of what the feed shows: changes exactly when an item appears, leaves or changes."""
    raw = json.dumps(feed_items, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()[:20]


def feed(unified):
    """The feed with its version and change signal. Cached per store seq, so several waiters woken by one
    write share one query, and a GET right after a wait costs nothing."""
    store = unified.store
    seq = getattr(store, 'seq', None)
    cached = vars(unified).get('_inbox_feed')
    if cached is not None and isinstance(seq, int) and cached[0] == seq:
        return cached[1]
    out = items(store)
    out['version'] = version(out['items'])
    out['watch'] = WATCH
    if isinstance(seq, int):
        unified._inbox_feed = (seq, out)
    return out


def wait(unified, since, hold=HOLD_MAX):
    """Long poll for the shell: return the feed once its version differs from `since`, or a small
    'unchanged' answer after `hold` seconds. Wakes on UnifiedInbox.cond (the view's change signal)."""
    try:
        hold = max(0.0, min(float(hold), HOLD_MAX))
    except (TypeError, ValueError):
        raise EngineError('invalid_input', 'Invalid hold', 400)
    since = since if isinstance(since, str) else ''
    if len(since) > 64:
        raise EngineError('invalid_input', 'Invalid version', 400)
    current = feed(unified)
    if current['version'] != since:
        return dict(current, changed=True)
    cond, stop = unified.cond, unified.stop
    deadline = time.monotonic() + hold
    with cond:
        if getattr(unified, 'inbox_waiters', 0) >= WAITERS_MAX:
            raise EngineError('busy', 'Too many open inbox watchers', 429)
        unified.inbox_waiters = getattr(unified, 'inbox_waiters', 0) + 1
    try:
        seen = unified.store.seq
        while not stop.is_set():
            with cond:
                while unified.store.seq == seen and not stop.is_set():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    cond.wait(remaining)
            if unified.store.seq == seen or stop.is_set():
                break  # timed out (or shutting down) with nothing new
            stop.wait(min(SETTLE, max(0.0, deadline - time.monotonic())))
            seen = unified.store.seq
            current = feed(unified)
            if current['version'] != since:
                return dict(current, changed=True)
            # A write that changes nothing the feed shows (outgoing, muted chat, typing receipt): keep waiting.
    finally:
        with cond:
            unified.inbox_waiters -= 1
    return {'inbox': 1, 'changed': False, 'version': since, 'watch': WATCH}


def _newest_incoming(store, person_id):
    with store.db() as db:
        row = db.execute('SELECT MAX(m.timestamp) FROM message m JOIN identity i ON i.id=m.identity_id '
                         'WHERE i.person_id=? AND m.outgoing=0', (person_id,)).fetchone()
    return row[0] if row and row[0] is not None else None


def act(unified, payload):
    """Run one owner action. Uses the very routes the Messenger view calls."""
    key, action = payload.get('key'), payload.get('action')
    if set(payload) - {'key', 'action', 'text'}:
        raise EngineError('invalid_input', 'Unknown fields', 400)
    match = KEY.fullmatch(key) if isinstance(key, str) else None
    if not match:
        raise EngineError('invalid_key', 'Unknown inbox item', 400)
    if action not in ('read', 'reply'):
        raise EngineError('unsupported_action', 'That action is not available here', 400)
    person_id = match.group(1)
    unified.store.person(person_id)  # 404 when the chat is gone
    base = '/api/unified/people/' + person_id
    result: dict = {'ok': True}
    if action == 'reply':
        text = payload.get('text')
        if not isinstance(text, str) or not text.strip() or len(text) > REPLY_MAX:
            raise EngineError('invalid_input', 'Type a reply first', 400)
        text = text.strip()
        newest = _newest_incoming(unified.store, person_id) or 0
        # A retried tap for the same unread state can never send twice (client id = Matrix txn id).
        client_id = 'ib' + hashlib.sha256(('%s|%s|%s' % (person_id, newest, text)).encode()).hexdigest()[:40]
        sent = unified.dispatch('POST', base + '/send', {'text': text, 'client_id': client_id})
        result['state'] = sent.get('state') if isinstance(sent, dict) else None
    newest = _newest_incoming(unified.store, person_id)
    if newest is not None:
        unified.dispatch('POST', base + '/read', {'timestamp': newest})
    return result
