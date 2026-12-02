"""Agent keeps a draft ready (issue 178, on for everyone).

The owner picks chats (chat ⋯ > Agent keeps a draft ready) or picks "Every unread chat" (Settings > Agent drafts). The agent asks
messenger_chats_needing_draft which of those chats wait on a reply with no fresh agent draft, and drafts there (or
updates the draft that is already waiting). Nothing is ever sent by the agent.

Learning loop: when the owner sends or discards a draft an agent wrote, the pair (what the agent drafted, what was
actually sent) is kept here, newest first, and handed back through messenger_draft_feedback, so the agent's drafts
come closer to how the owner writes. Everything lives in the people store's kv table on the box, never on a device.

Draft a reply (issue 566, switch draft-a-reply): the owner asks for ONE draft in a chat right now (chat ⋯ > Draft a
reply), without watching it. The request is kept here (kv `draft_requests`, chat -> time), puts the chat at the top of
messenger_chats_needing_draft marked `one_off`, wakes the agent through the Agent chat wake, and clears itself when an
agent saves a draft in that chat, when the owner sends there, when he cancels, or after REQUEST_TTL.
"""
import json
import time

from engine import EngineError

WATCH_KEY = 'draft_watch'
FEEDBACK_KEY = 'draft_feedback'
WATCH_MAX = 500
FEEDBACK_MAX = 300
TEXT_MAX = 4000
REQUESTS_KEY = 'draft_requests'
REQUEST_SWITCH = 'draft-a-reply'
REQUEST_TTL = 30 * 60 * 1000   # ms: a request nobody answered stops showing "Agent is drafting…" after this
REQUESTS_MAX = 100


def _ms():
    return int(time.time() * 1000)


def _load(store, key, default):
    try:
        value = json.loads(store.get(key) or 'null')
    except (ValueError, TypeError):
        return default
    return value if isinstance(value, type(default)) else default


def settings(store):
    raw = _load(store, WATCH_KEY, {})
    watched = raw.get('watched')
    if not isinstance(watched, dict):
        watched = {}
    return {'watched': {k: v for k, v in watched.items() if isinstance(k, str) and isinstance(v, int)},
            'all_unread': raw.get('all_unread') is True}


def feedback(store):
    return [r for r in _load(store, FEEDBACK_KEY, []) if isinstance(r, dict)]


def stats(store):
    rows = feedback(store)
    count = lambda outcome: sum(1 for r in rows if r.get('outcome') == outcome)
    return {'sent_as_drafted': count('sent_as_drafted'), 'edited': count('edited'), 'discarded': count('discarded'),
            'total': len(rows)}


def requests_on(unified):
    switch_on = getattr(unified, 'switch_on', None)
    return bool(callable(switch_on) and switch_on(REQUEST_SWITCH))


def requests(store, now=None):
    """Open one-off requests: chat id -> request time (ms). Expired ones are left out."""
    raw = _load(store, REQUESTS_KEY, {})
    now = _ms() if now is None else now
    return {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool)
            and 0 <= now - v < REQUEST_TTL}


def state(unified):
    data = settings(unified.store)
    out = {'on': True, 'watched': sorted(data['watched']), 'all_unread': data['all_unread'],
           'stats': stats(unified.store)}
    if requests_on(unified):
        out['requested'] = requests(unified.store)
        out['request_ttl'] = REQUEST_TTL
    return out


def request(unified, person_id, on):
    """Owner only: ask for one draft in this chat now (on=True), or cancel that ask. Never watches the chat."""
    if not requests_on(unified):
        raise EngineError('not_found', 'Draft a reply is switched off', 404)
    store = unified.store
    with store.lock:
        current = requests(store)
        if on:
            store.person(person_id)  # not_found for an unknown chat
            current[person_id] = _ms()
            if len(current) > REQUESTS_MAX:
                raise EngineError('request_limit', 'Up to %d chats can wait for a draft at once' % REQUESTS_MAX, 409)
        else:
            current.pop(person_id, None)
        store.put(REQUESTS_KEY, json.dumps(current))
    if on:
        import agent_chat
        agent_chat.wake(unified, 'draft')
    return state(unified)


def request_done(unified, person_id):
    """An agent saved a draft in this chat, or the owner sent there: its one-off request is answered."""
    store = getattr(unified, 'store', None)
    if store is None or not isinstance(person_id, str):
        return False
    with store.lock:
        raw = _load(store, REQUESTS_KEY, {})
        if person_id not in raw:
            return False
        raw.pop(person_id)
        store.put(REQUESTS_KEY, json.dumps(raw))
    return True


def waiting_requests(unified):
    """For the agent's Agent chat inbox (what a wake is about): chats with an open one-off request, oldest first."""
    if not requests_on(unified):
        return []
    return [{'chat_id': k, 'chat': _title(unified, k), 'at': v}
            for k, v in sorted(requests(unified.store).items(), key=lambda kv: kv[1])]


def configure(unified, payload):
    """Owner only (no agent capability maps to /api/unified/draft-watch): watch one chat, or every unread chat, or
    (issue 566) ask once for a draft in one chat: {person_id, once: true|false}."""
    if not isinstance(payload, dict):
        raise EngineError('invalid_watch', 'Choose a chat or the every-unread option', 400)
    if isinstance(payload.get('person_id'), str) and isinstance(payload.get('once'), bool) and 'all_unread' not in payload:
        return request(unified, payload['person_id'], payload['once'])
    store = unified.store
    with store.lock:
        data = settings(store)
        if 'all_unread' in payload:
            if not isinstance(payload['all_unread'], bool):
                raise EngineError('invalid_watch', 'all_unread must be true or false', 400)
            data['all_unread'] = payload['all_unread']
        elif isinstance(payload.get('person_id'), str) and isinstance(payload.get('on'), bool):
            person_id = payload['person_id']
            if payload['on']:
                store.person(person_id)  # not_found for an unknown chat
                data['watched'].setdefault(person_id, int(time.time() * 1000))
                if len(data['watched']) > WATCH_MAX:
                    raise EngineError('watch_limit', 'Up to %d chats can keep a draft ready' % WATCH_MAX, 409)
            else:
                data['watched'].pop(person_id, None)
        else:
            raise EngineError('invalid_watch', 'Choose a chat or the every-unread option', 400)
        store.put(WATCH_KEY, json.dumps(data))
    return state(unified)


def _norm(text):
    return ' '.join(str(text or '').split())


def _network(unified, row):
    try:
        _, identity = unified.channel(row.get('person_id'), row.get('identity_id') or None)
        return identity.get('network')
    except Exception:
        return None


def _title(unified, person_id):
    try:
        return unified.store.person(person_id).get('display_name')
    except Exception:
        return None


def closed(unified, row, outcome, sent_text=None):
    """The owner sent or discarded a draft. Kept only when an agent wrote words in it."""
    if outcome not in ('sent', 'discarded'):
        return None
    drafted = row.get('agent_text')
    if not isinstance(drafted, str) or not drafted.strip():
        return None
    sent = None
    if outcome == 'sent':
        sent = sent_text if isinstance(sent_text, str) and sent_text.strip() else row.get('text')
        sent = str(sent or '')[:TEXT_MAX]
        outcome = 'sent_as_drafted' if _norm(sent) == _norm(drafted) else 'edited'
    entry = {'at': int(time.time() * 1000), 'chat_id': row.get('person_id'), 'chat': _title(unified, row.get('person_id')),
             'network': _network(unified, row), 'agent': row.get('agent_name'), 'outcome': outcome,
             'drafted': drafted[:TEXT_MAX], 'sent': sent}
    store = unified.store
    with store.lock:
        rows = [entry] + feedback(store)
        store.put(FEEDBACK_KEY, json.dumps(rows[:FEEDBACK_MAX]))
    return entry


def needing(unified, drafts, limit=20):
    """Watched chats (and, with every-unread on, unread chats that are not muted or low priority) whose newest message
    is from someone else and which have no agent draft written since that message. A chat where the owner is writing
    his own draft, or has sent or discarded an agent draft since that message, is left alone.

    Issue 566: a chat the owner asked a one-off draft for comes first, whoever wrote last, as (person, draft,
    'one_off', requested_at); every other entry is (person, draft, reason, None)."""
    store = unified.store
    data = settings(store)
    asked = requests(store) if requests_on(unified) else {}
    waiting = {}
    for d in drafts:
        if d.get('state') != 'draft':
            continue
        old = waiting.get(d.get('person_id'))
        if old is None or (d.get('updated') or 0) > (old.get('updated') or 0):
            waiting[d.get('person_id')] = d
    # Issue 220: a sent or discarded agent draft is the owner's answer. A discarded draft is deleted, so without this the
    # chat looked unanswered again and the agent drafted the same reply over and over.
    answered = {}
    for r in feedback(store):
        chat, at = r.get('chat_id'), r.get('at')
        if isinstance(chat, str) and isinstance(at, (int, float)) and at > answered.get(chat, 0):
            answered[chat] = at
    out = []
    for p in store.people('person') + store.people('group'):
        if p['id'] in asked:
            draft = waiting.get(p['id'])
            if draft:  # hand over the agent's own waiting draft, or an empty composer draft, to rewrite
                by = (draft.get('updated_by') or draft.get('created_by') or {}).get('id')
                if by == 'owner' and (str(draft.get('text') or '').strip() or draft.get('attachments')):
                    draft = None
            out.append((p, draft, 'one_off', asked[p['id']]))
            continue
        watched = p['id'] in data['watched']
        busy_unread = data['all_unread'] and p.get('unread') and not p.get('muted') and not p.get('low_priority')
        if not (watched or busy_unread):
            continue
        last = p.get('last') or {}
        if not last or last.get('outgoing') or p.get('started'):
            continue
        if p['id'] in answered and answered[p['id']] >= (last.get('timestamp') or 0):
            continue
        draft = waiting.get(p['id'])
        if draft:
            by = (draft.get('updated_by') or draft.get('created_by') or {}).get('id')
            if by == 'owner' or (draft.get('updated') or 0) >= (last.get('timestamp') or 0):
                continue
        out.append((p, draft, 'watched' if watched else 'unread', None))
    out.sort(key=lambda x: (x[3] is None, -((x[0].get('last') or {}).get('timestamp') or 0)))
    return out[:limit], len(out)
