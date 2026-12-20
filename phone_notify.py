"""Messages on the phone (issue 308, on for everyone).

Messenger posts one item to the Notifications app for each new incoming message. Each item is tagged
`app:messenger` (the Notifications `notify` tool's `app`), so the Wizard phone app (wizard-ux switch wizard/phone-app-notifications) shows it as a Messenger notification on its own
Android channel, and a tap opens the item's link: this Wizard's Messenger at `#chat=<chat id>`.

- Quiet chats never notify: muted, Medium and Low priority chats, and WhatsApp Status updates (the same rule as the
  unread count and the Wizard inbox feed). A message already read (last_read_ts) or older than MAX_AGE (a backlog
  after a reconnect) does not notify either.
- The item carries the chat name as title and the start of the message (the inbox feed's preview line), never more.
- One notification per chat burst (issue 580): after a chat posts, further messages from that chat within
  CHAT_QUIET_S (an album, a quick run of messages) stay quiet. Notes with no chat (account alerts) never wait.
- Delivery is best effort and off the sync thread: a bounded queue and one worker thread call the Notifications
  app's MCP `notify` tool on the box (uses: notifications in wizard.md, so the App Manager links the two apps).
  A failed post is dropped, never retried into a flood.
- A LINE message the bridge couldn't decrypt ("[Unable to decrypt LINE message.]") never notifies by itself: it
  asks signin_alerts to look at LINE's state, which posts one "LINE needs you to sign in again" (issue 637).
- Reading a chat (in Messenger, Mark all read, the inbox feed's read, or on the network's own app) marks the items it
  posted for that chat, up to the read point, read in Notifications (issue 928): the Notifications count goes down and
  the Wizard phone app takes the shown note off the shade. Ids are the ones `notify` answered, kept in memory
  (POSTED_MAX); a box restart forgets them, which only leaves older items as they were.
- The link needs this Wizard's own https address, which the box can't see: the view tells it (`POST
  api/unified/phone-notify` {base}) once per page. Until then the item has no link and a tap opens
  Messenger itself.
"""
from __future__ import annotations

import json
import os
import queue
import re
import threading
import time
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

APP = 'messenger'
NOTIFY_URL = os.environ.get('MESSENGER_NOTIFICATIONS_URL', 'http://notifications:8080/mcp')
KV_BASE = 'phone_notify_base'
TITLE_MAX = 120
TEXT_MAX = 200
MAX_AGE_MS = 10 * 60 * 1000
QUEUE_MAX = 100
SENT_MAX = 500
POSTED_MAX = 500
CHAT_QUIET_S = 60
CHAT_ID = re.compile(r'[A-Za-z0-9_-]{1,64}')
OPEN = re.compile(r'signin=[a-z]{1,32}')  # issue 637: what a note's tap opens in Messenger besides a chat

ROW_SQL = '''
SELECT m.id, m.outgoing, m.deleted, m.original, m.msgtype, m.media, m.sender, m.timestamp,
       i.id AS identity_id, i.person_id, i.kind, i.network, i.last_read_ts, p.display_name, p.muted, p.low_priority,
       p.medium_priority
FROM message m JOIN identity i ON i.id = m.identity_id JOIN person p ON p.id = i.person_id
WHERE m.id = ?
'''


def clip(text, limit):
    text = ' '.join(str(text or '').split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + '…'


def clean_base(value):
    """The view's own Messenger address (e.g. https://box.ts.net/messenger/), or None. Only a plain https address
    with no user, query or fragment; the path always ends with '/'."""
    if not isinstance(value, str) or len(value) > 500 or any(c.isspace() or ord(c) < 32 for c in value):
        return None
    try:
        u = urlsplit(value)
        port = u.port
    except ValueError:
        return None
    if u.scheme != 'https' or not u.hostname or u.username or u.password or u.query or u.fragment:
        return None
    path = u.path or '/'
    if not path.endswith('/'):
        path = path.rsplit('/', 1)[0] + '/'
    return 'https://' + u.hostname + (':%d' % port if port else '') + path


def chat_link(base, chat_id):
    if not base or not isinstance(chat_id, str) or not CHAT_ID.fullmatch(chat_id):
        return ''
    return base + '#chat=' + chat_id


def message_note(store, message_id, now_ms=None):
    """The Notifications item for one stored message, or None when it must stay quiet."""
    from inbox_feed import preview
    from unified import LINE_LOCKED
    now_ms = time.time() * 1000 if now_ms is None else now_ms
    with store.db() as db:
        row = db.execute(ROW_SQL, (message_id,)).fetchone()
        if not row:
            return None
        status = row['identity_id'] in store.status_identities(db)
    if row['outgoing'] or row['deleted'] or row['muted'] or row['low_priority'] or row['medium_priority']:
        return None
    if row['kind'] not in ('person', 'group') or status:
        return None
    if row['timestamp'] <= (row['last_read_ts'] or 0) or now_ms - row['timestamp'] > MAX_AGE_MS:
        return None
    if row['msgtype'] == 'm.text' and row['original'] == LINE_LOCKED:
        # Issue 637: a message LINE's bridge couldn't decrypt is no news by itself; signin_alerts tells the owner once.
        return {'key': row['id'], 'locked': row['network']}
    text = preview(dict(row, status_chat=False))
    return {'key': row['id'], 'chat': row['person_id'], 'ts': row['timestamp'], 'title': clip(row['display_name'] or 'Messages', TITLE_MAX),
            'message': clip(text, TEXT_MAX) or 'New message', 'priority': 'default'}


def arguments(note, base):
    """The Notifications `notify` tool's arguments for one note."""
    args = {'title': note['title'], 'message': note['message'], 'priority': note['priority'], 'app': APP}
    link = base if note.get('home') and base else chat_link(base, note.get('chat'))  # home: opens Messenger (issue 544)
    if base and isinstance(note.get('open'), str) and OPEN.fullmatch(note['open']):
        link = base + '#' + note['open']  # issue 637: '#signin=line' opens the LINE sign-in card
    if link:
        args['link'] = link
    return args


def tool_call(name, args, url=NOTIFY_URL, timeout=10):
    """One MCP tools/call to the Notifications app: its answer's text, or None when it refused."""
    body = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                       'params': {'name': name, 'arguments': args}}).encode()
    req = Request(url, data=body, method='POST', headers={'Content-Type': 'application/json',
                                                          'Accept': 'application/json, text/event-stream'})
    with urlopen(req, timeout=timeout) as r:  # noqa: S310 - fixed box-internal URL
        text = r.read(65536).decode('utf-8', 'replace')
    if '"result"' not in text or '"isError":true' in text.replace(' ', ''):
        return None
    return text


def item_id(text):
    """The Notifications item id a `notify` answer names ({"result": {"content": [{"text": "{\"id\": ...}"}]}}), or ''."""
    try:
        for part in json.loads(text).get('result', {}).get('content') or []:
            got = json.loads(part.get('text') or '{}').get('id')
            if isinstance(got, str) and 0 < len(got) <= 128:
                return got
    except (ValueError, AttributeError, TypeError):
        pass
    return ''


def post(args, url=NOTIFY_URL, timeout=10):
    """Post one item. The item's id when Notifications names it, True when it took the item without one, else False."""
    text = tool_call('notify', args, url, timeout)
    return (item_id(text) or True) if text is not None else False


def mark_read(ids, url=NOTIFY_URL, timeout=10):
    """Issue 928: the owner read these items' chat. True when Notifications took the marks."""
    return tool_call('notifications_mark', {'ids': list(ids), 'read': True}, url, timeout) is not None


class Notifier:
    """One worker thread and a bounded queue, so the sync thread never waits on Notifications."""

    def __init__(self, unified, send=None, clock=None, mark=None):
        self.unified = unified
        self.send = send or post
        self.mark = mark or mark_read
        self.posted = []  # (chat id, message timestamp, Notifications item id) of posted notes, newest last (issue 928)
        self.clock = clock or time.monotonic
        self.queue = queue.Queue(maxsize=QUEUE_MAX)
        self.sent = []
        self.chat_posted = {}  # chat id -> clock() of its last posted note (issue 580)
        self.lock = threading.Lock()
        self.thread = None
        self.stats = {'posted': 0, 'failed': 0, 'dropped': 0, 'quiet': 0, 'cleared': 0}

    def base(self):
        try:
            return clean_base(self.unified.store.get(KV_BASE) or '')
        except Exception:
            return None

    def add(self, note):
        if not note:
            return False
        with self.lock:
            if note['key'] in self.sent:
                return False
            self.sent = (self.sent + [note['key']])[-SENT_MAX:]
            if self.quiet(note.get('chat')):
                self.stats['quiet'] += 1
                return False
            if self.thread is None or not self.thread.is_alive():
                self.thread = threading.Thread(target=self.run, name='phone-notify', daemon=True)
                self.thread.start()
        # The chat link's base is read here, on the caller's thread: the worker never touches the store, so a
        # store closing under it (a test teardown) can't crash sqlite.
        try:
            self.queue.put_nowait((note, self.base()))
            return True
        except queue.Full:
            self.stats['dropped'] += 1
            return False

    def quiet(self, chat):
        """True when this chat already posted less than CHAT_QUIET_S ago (the rest of an album or a burst); else
        remembers now as the chat's last post. Call with the lock held."""
        if not chat:
            return False
        now = self.clock()
        last = self.chat_posted.get(chat)
        if last is not None and now - last < CHAT_QUIET_S:
            return True
        self.chat_posted = {c: t for c, t in self.chat_posted.items() if now - t < CHAT_QUIET_S}
        self.chat_posted[chat] = now
        return False

    def close(self, timeout=2):
        # Stop the worker before the store's connection closes (a test teardown closing it under a running
        # get() crashed CI's sqlite with a segfault).
        thread = self.thread
        if thread is None or not thread.is_alive():
            return
        try:
            self.queue.put_nowait(None)
        except queue.Full:
            pass
        thread.join(timeout=timeout)

    def run(self):
        while True:
            item = self.queue.get()
            if item is None:
                return
            if item[0] == 'read':
                self.clear(item[1], item[2])
            else:
                self.deliver(*item)

    def deliver(self, note, base=None):
        try:
            ok = self.send(arguments(note, base))
        except Exception:
            ok = False
        self.stats['posted' if ok else 'failed'] += 1
        if isinstance(ok, str) and note.get('chat'):
            with self.lock:
                self.posted = (self.posted + [(note['chat'], note.get('ts') or 0, ok)])[-POSTED_MAX:]
        return ok

    def read(self, chat, upto):
        """Issue 928: the chat was read up to `upto` (ms): its posted notes up to there are marked read, off the
        caller's thread. Returns whether there was anything to mark."""
        if not chat or not isinstance(upto, int):
            return False
        with self.lock:
            if not any(c == chat and ts <= upto for c, ts, _ in self.posted):
                return False
            if self.thread is None or not self.thread.is_alive():
                self.thread = threading.Thread(target=self.run, name='phone-notify', daemon=True)
                self.thread.start()
        try:
            self.queue.put_nowait(('read', chat, upto))
            return True
        except queue.Full:
            self.stats['dropped'] += 1
            return False

    def clear(self, chat, upto):
        with self.lock:
            ids = [i for c, ts, i in self.posted if c == chat and ts <= upto]
        if not ids:
            return False
        try:
            ok = self.mark(ids)
        except Exception:
            ok = False
        if ok:
            with self.lock:
                self.posted = [p for p in self.posted if p[2] not in ids]
            self.stats['cleared'] += len(ids)
        return ok


def notifier(unified):
    n = getattr(unified, 'phone_notifier', None)
    if n is None:
        n = unified.__dict__.setdefault('phone_notifier', Notifier(unified))
    return n


def incoming(unified, message_id):
    """A live incoming message was stored: post it when the chat isn't quiet."""
    note = message_note(unified.store, message_id)
    if note and note.get('locked'):
        import signin_alerts
        signin_alerts.check_soon(unified)
        return False
    return notifier(unified).add(note)


def chat_read(unified, chat, upto):
    """The owner read `chat` up to `upto` (ms, the newest incoming message read): its notes leave the phone."""
    n = getattr(unified, 'phone_notifier', None)
    return bool(n) and n.read(chat, upto)


def dispatch(unified, method, payload):
    """Owner route api/unified/phone-notify: GET {on, base}; POST {base} remembers the view's own address."""
    if method == 'GET':
        return {'on': True, 'base': clean_base(unified.store.get(KV_BASE) or '') or None}
    if method == 'POST':
        from engine import EngineError
        base = clean_base((payload or {}).get('base'))
        if not base:
            raise EngineError('invalid_input', 'base must be an https address', 400)
        if unified.store.get(KV_BASE) != base:
            unified.store.put(KV_BASE, base)
        return {'ok': True, 'base': base}
    from engine import EngineError
    raise EngineError('method_not_allowed', 'Use GET or POST', 405)
