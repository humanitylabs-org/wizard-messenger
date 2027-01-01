"""Forward messages to other people and chats (issue 521, switch `forward-to-chat`, off by default).

Owner session only: POST /api/unified/forward {items, targets, note, client_id}. No agent capability maps to the route
and there is no MCP tool. Each picked chat gets the optional note first, then every item in the order given, through
the same send path as the composer (`UnifiedInbox._send`):

- `{"ids": [...]}` is one message of a unified thread; several ids are one album (the view sends the album's photos
  in their order), which goes as one album again (a Matrix gallery on Telegram; one image per photo elsewhere).
- `{"text": "..."}` is a line from the text-only Wizard (Marmot) tab, sent as text.

Media is sent from the owner's copy on this box, never as a link back to the first chat: a bridged chat reuses the
box's own Matrix copy of the file (the same bytes, no re-encode); a Wizard chat gets the file's bytes from the box.
Client ids come from the request's client_id, the chat and the step, so a retried Send never sends anything twice.
Every copy is recorded in the `forwarded` table, and message rows carry `forwarded` ("Forwarded", or "Forwarded from
<name>" when that sender is in the chat it went to).
"""
import hashlib
import json
import time
import secrets

from engine import EngineError

SWITCH = 'forward-to-chat'
MAX_TARGETS = 20
MAX_ITEMS = 100
NOTE_MAX = 4000
STILL = ('image/jpeg', 'image/png', 'image/webp')
DEFAULT_NAMES = {'image': 'photo.jpg', 'voice': 'voice-message.ogg', 'video': 'video.mp4', 'file': 'file'}


def _fail(code, message, status=400):
    raise EngineError(code, message, status)


def on(unified):
    return bool(getattr(unified, 'switch_on', None) and unified.switch_on(SWITCH))


def label_for(unified, row, target_identity):
    """'Forwarded from <name>' only when the first sender is the owner's contact in the chat the copy goes to (the
    1:1 with that same person, or a member of that group); otherwise just 'Forwarded'."""
    if not row or row.get('outgoing'):
        return 'Forwarded'
    store = unified.store
    sender = row.get('sender') or ''
    name = None
    with store.db() as db:
        meta = db.execute('SELECT json FROM room_meta WHERE room=?', (row.get('address'),)).fetchone()
    names = (json.loads(meta[0]).get('names') or {}) if meta else {}
    if row.get('kind') != 'group' and row.get('person_id') == target_identity.get('person_id'):
        name = row.get('label') or names.get(sender)
    elif target_identity.get('kind') == 'group':
        member = next((m for m in store.members(target_identity) if m.get('id') == sender), None)
        if member:
            name = member.get('name') or names.get(sender)
    name = (name or '').strip()
    return 'Forwarded from ' + name[:80] if name else 'Forwarded'


def kind_of(row, media):
    msgtype, mime = row.get('msgtype'), (media or {}).get('mime') or ''
    if msgtype == 'm.image':
        return 'image'
    if msgtype == 'm.video':
        return 'video'
    if msgtype == 'm.audio':
        return 'voice' if media.get('voice') else 'file'
    if msgtype == 'm.sticker':
        return 'image' if mime in STILL + ('image/gif',) else 'file'
    return 'file'


def _bytes(unified, row):
    blob = unified.media(row['id'], 'full')
    path = getattr(blob, 'path', None)
    if path is None:
        _fail('media_unavailable', 'That photo or file is not on your Wizard any more', 410)
    with open(path, 'rb') as f:
        return f.read()


def upload_for(unified, target, identity, row):
    """An ordinary send upload of `row`'s media for the target chat, made from the box's own copy. Returns
    (upload_id, media metadata for the send)."""
    from unified import MATRIX_NETWORKS
    media = json.loads(row['media']) if isinstance(row.get('media'), str) else (row.get('media') or {})
    kind = kind_of(row, media)
    meta = {k: media[k] for k in ('w', 'h', 'duration') if isinstance(media.get(k), int) and media[k] > 0}
    if kind == 'voice' and isinstance(media.get('waveform'), list):
        meta['waveform'] = [int(x) * 10 for x in media['waveform'] if isinstance(x, (int, float))]
    name = media.get('source_name') or media.get('filename') or DEFAULT_NAMES[kind]
    if identity['network'] in MATRIX_NETWORKS and media.get('mxc'):
        # The same file in the box's Matrix store: the target bridge sends those exact bytes on.
        upload_id = secrets.token_hex(16)
        unified.uploads[upload_id] = {'mxc': media['mxc'], 'path': None, 'mime': media.get('mime') or 'application/octet-stream',
                                      'size': media.get('size') or 0, 'kind': kind, 'filename': name, 'person_id': target,
                                      'expires': time.time() + 3600, 'ms': media.get('duration') if kind == 'voice' else None}
        return upload_id, meta, media
    if kind == 'voice':
        _fail('media_unsupported', 'Voice notes are not available in Wizard chats yet', 409)
    data = _bytes(unified, row)
    try:
        made = unified.upload(target, kind, data, name)
    except EngineError as e:
        if kind == 'image' and e.code == 'invalid_upload':
            made = unified.upload(target, 'file', data, name)  # a photo type the chat can't take still goes, as a file
        else:
            raise
    return made['upload_id'], meta, media


USE_KEY_LENGTH = 26


def use_key(client_id, target):
    """One forward to one chat: what every send id of that forward starts with, and what it counts as (issue 990)."""
    return 'fw' + hashlib.sha256(('%s|%s' % (client_id, target)).encode()).hexdigest()[:24]


def _txn(client_id, target, step):
    return use_key(client_id, target) + '-%03d' % step


def _rows(result):
    rows = result.get('messages') or ([result['message']] if result.get('message') else [])
    return [r for r in rows if r]


def _send(unified, target, payload):
    with unified.lock:
        return unified._send(target, payload, review=False)


def forward_to(unified, target, items, note, client_id):
    person, identity = unified.channel(target)
    sent, problems, step = [], [], 0

    def go(payload, label):
        nonlocal step
        payload['client_id'] = _txn(client_id, target, step)
        step += 1
        result = _send(unified, target, payload)
        rows = _rows(result)
        if label:
            unified.store.mark_forwarded([r['id'] for r in rows], label)
            for r in rows:
                r['forwarded'] = label
        sent.extend(rows)

    if note:
        go({'text': note}, None)
    for item in items:
        try:
            if 'text' in item:
                go({'text': item['text']}, 'Forwarded')
                continue
            rows = [unified.store.message(i) for i in item['ids']]
            rows = [r for r in rows if not r.get('deleted')]
            if not rows:
                continue
            label = label_for(unified, rows[0], identity)
            caption = next((r.get('original') or '' for r in rows if (r.get('original') or '').strip()), '')
            media_rows = [r for r in rows if r.get('msgtype') != 'm.text' and r.get('media')]
            if not media_rows:
                if caption:
                    go({'text': caption}, label)
                continue
            stills = [r for r in media_rows if r.get('msgtype') == 'm.image'
                      and (json.loads(r['media']) if isinstance(r['media'], str) else r['media']).get('mime') in STILL]
            if len(media_rows) >= 2 and len(stills) == len(media_rows) and len(stills) <= 10:
                made = [upload_for(unified, target, identity, r) for r in stills]
                if all(unified.uploads.get(u, {}).get('kind') == 'image' and unified.uploads[u]['mime'] in STILL for u, _, _ in made):
                    go({'upload_ids': [u for u, _, _ in made], 'media': [m for _, m, _ in made], 'text': caption}, label)
                    continue
                for u, _, _ in made:
                    unified.drop_upload(u)
            for i, r in enumerate(media_rows):
                upload_id, meta, media = upload_for(unified, target, identity, r)
                payload = {'upload_id': upload_id, 'media': meta, 'text': caption if i == 0 else ''}
                if unified.uploads[upload_id]['kind'] == 'video' and media.get('thumb') and unified.uploads[upload_id].get('mxc'):
                    thumb = secrets.token_hex(16)
                    unified.uploads[thumb] = {'mxc': media['thumb'], 'path': None, 'mime': 'image/jpeg', 'size': 0, 'kind': 'image',
                                              'filename': 'thumb.jpg', 'person_id': target, 'expires': time.time() + 3600, 'ms': None}
                    payload['thumb_upload_id'] = thumb
                try:
                    go(payload, label)
                finally:
                    unified.drop_upload(upload_id)
                    if payload.get('thumb_upload_id'):
                        unified.drop_upload(payload['thumb_upload_id'])
        except EngineError as e:
            problems.append({'item': items.index(item), 'code': e.code, 'message': str(e.message if hasattr(e, 'message') else e)})
    if sent:
        unified.shared_to(target, use_key(client_id, target), sent[0]['id'])
    return {'person_id': target, 'state': 'sent' if not problems else ('partial' if sent else 'failed'),
            'messages': sent, 'problems': problems}


def parse(payload):
    items, targets = payload.get('items'), payload.get('targets')
    note, client_id = payload.get('note') or '', payload.get('client_id')
    if not isinstance(client_id, str) or not 8 <= len(client_id) <= 64 or not client_id.replace('-', '').replace('_', '').isalnum():
        _fail('invalid_client_id', 'Missing forward id')
    if not isinstance(targets, list) or not 1 <= len(targets) <= MAX_TARGETS or not all(isinstance(t, str) and 0 < len(t) <= 64 for t in targets):
        _fail('invalid_targets', 'Pick between 1 and %d chats' % MAX_TARGETS)
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_ITEMS:
        _fail('invalid_items', 'Pick between 1 and %d messages' % MAX_ITEMS)
    clean = []
    for item in items:
        if isinstance(item, dict) and isinstance(item.get('text'), str) and item['text'].strip() and len(item['text']) <= 20000:
            clean.append({'text': item['text']})
        elif (isinstance(item, dict) and isinstance(item.get('ids'), list) and 1 <= len(item['ids']) <= 10
              and all(isinstance(i, str) and 0 < len(i) <= 300 for i in item['ids'])):
            clean.append({'ids': list(item['ids'])})
        else:
            _fail('invalid_items', 'Those messages can not be forwarded')
    if not isinstance(note, str) or len(note) > NOTE_MAX:
        _fail('invalid_note', 'The note is too long')
    return clean, list(dict.fromkeys(targets)), note.strip(), client_id


def dispatch(unified, method, payload):
    if not on(unified):
        _fail('not_found', 'No such unified inbox route', 404)
    if method != 'POST':
        _fail('method_not_allowed', 'Use POST', 405)
    items, targets, note, client_id = parse(payload or {})
    for t in targets:
        unified.store.person(t)  # every picked chat exists before anything is sent
    return {'results': [forward_to(unified, t, items, note, client_id) for t in targets]}
