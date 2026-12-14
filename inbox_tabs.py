"""The owner's own Messages list tabs (issue 807, switch filter-tabs, off by default).

The + after All · Unread saves the filter on screen (a set of networks and at most one other filter: Unread, a label,
Medium or Low, or a chat type) as a tab beside All and Unread. Up to MAX tabs, so the bar never scrolls sideways. They
live in the people store's kv table on the box, so they follow the owner to every device and survive a reload. Owner
session only: no agent capability maps to /api/unified/inbox-tabs (permissions.capability_for -> None).
"""
import json
import re

from engine import EngineError

KEY = 'inbox_tabs'
MAX = 3
NAME_MAX = 40
VALUE_MAX = 80
NETS_MAX = 20
KINDS = {'all': None, 'unread': None, 'label': None, 'priority': ('medium', 'low'), 'type': ('direct', 'groups', 'merged')}
_ID = re.compile(r'[A-Za-z0-9_-]{1,24}')
_NET = re.compile(r'[a-z0-9_-]{1,40}')


def _clean(tab):
    """One tab as the view sends it, or None when it is not one."""
    if not isinstance(tab, dict):
        return None
    tid, name, kind, value, nets = tab.get('id'), tab.get('name'), tab.get('kind'), tab.get('value', ''), tab.get('nets', [])
    if not isinstance(tid, str) or not _ID.fullmatch(tid) or kind not in KINDS:
        return None
    if not isinstance(name, str) or not isinstance(value, str) or not isinstance(nets, list):
        return None
    name = ' '.join(name.split())[:NAME_MAX]
    if not name or len(value) > VALUE_MAX or len(nets) > NETS_MAX:
        return None
    if any(not isinstance(n, str) or not _NET.fullmatch(n) for n in nets):
        return None
    nets = list(dict.fromkeys(nets))
    allowed = KINDS[kind]
    if kind in ('all', 'unread'):
        value = ''
    elif allowed and value not in allowed or kind == 'label' and not value.strip():
        return None
    if kind == 'all' and not nets:
        return None  # All is already a tab
    if kind == 'unread' and not nets:
        return None  # so is Unread
    return {'id': tid, 'name': name, 'nets': nets, 'kind': kind, 'value': value}


def tabs(store):
    try:
        raw = json.loads(store.get(KEY) or '[]')
    except (ValueError, TypeError):
        return []
    out, seen = [], set()
    for tab in raw if isinstance(raw, list) else []:
        tab = _clean(tab)
        if tab and tab['id'] not in seen:
            seen.add(tab['id'])
            out.append(tab)
    return out[:MAX]


def state(unified):
    return {'tabs': tabs(unified.store), 'max': MAX}


def save(unified, payload):
    """Replace the whole list ({"tabs": [...]}, in order): the view adds, renames, moves and removes in one write."""
    given = payload.get('tabs') if isinstance(payload, dict) else None
    if not isinstance(given, list):
        raise EngineError('invalid_tabs', 'Send {"tabs": [...]}', 400)
    if len(given) > MAX:
        raise EngineError('tab_limit', 'Up to %d tabs' % MAX, 409)
    out, ids = [], set()
    for tab in given:
        clean = _clean(tab)
        if clean is None or clean['id'] in ids:
            raise EngineError('invalid_tabs', 'That tab could not be saved', 400)
        ids.add(clean['id'])
        out.append(clean)
    store = unified.store
    with store.lock:
        store.put(KEY, json.dumps(out))
    return state(unified)


def dispatch(unified, method, payload):
    if method == 'GET':
        return state(unified)
    if method == 'POST':
        return save(unified, payload)
    raise EngineError('method_not_allowed', 'Use GET or POST', 405)
