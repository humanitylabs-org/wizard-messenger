"""Server-side drafts (text plus attachments). Every edit is fenced to the current revision.

One draft is the composer's text for a chat: the owner's screen autosaves into it, an agent with
Draft-only access can create, extend and attach files to it, and only the owner's signed-in screen
sends it. Attachments are kept beside the drafts file and removed with their draft."""
import copy
import json
import os
import re
from pathlib import Path
import secrets
import shutil
import tempfile
import threading
import time
from engine import EngineError

ATTACH_MAX = 25 * 1024 * 1024
ATTACH_COUNT = 10
STORAGE_MAX = 100 * 1024 * 1024  # shared cap for all server drafts, including agent uploads
STACK_MAX = 5  # drafts an agent may line up in one chat (issue 353)
UPLOAD_KEY = re.compile(r'[A-Za-z0-9_-]{8,64}')  # the composer's one-time name for an upload (issue 463)

def shows(row):
    """Issue 505: a draft is waiting only while it holds words (not just spaces) or an attachment."""
    return row.get('state') == 'draft' and (bool(str(row.get('text') or '').strip()) or bool(row.get('attachments')))


class Drafts:
    def __init__(self, root=None):
        self.path = Path(root) / 'agent-drafts.json' if root else None
        self.lock = threading.RLock(); self.rows = {}
        self.files = (Path(root) if root else Path(tempfile.mkdtemp(prefix='drafts-'))) / 'draft-files'
        if self.path and self.path.exists():
            self.rows = json.loads(self.path.read_text())
    def save(self):
        if not self.path: return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        with tmp.open('w') as f:
            os.chmod(tmp, 0o600); json.dump(self.rows, f)
            f.flush(); os.fsync(f.fileno())
        os.replace(tmp, self.path)
        directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try: os.fsync(directory)
        finally: os.close(directory)
    def get(self, ident):
        if ident not in self.rows: raise EngineError('not_found', 'Draft not found', 404)
        return self.rows[ident]
    def check(self, row, payload):
        if type(payload.get('revision')) is not int or payload['revision'] != row['revision']:
            raise EngineError('draft_changed', 'Draft changed. Review it again before sending.', 409)
    def mine(self, row, actor, edit=False):
        # Agents may change or discard drafts they created; the owner may change any. An agent may also
        # extend the owner's own composer draft (edit=True), never another agent's, and never discard it.
        by = (row.get('created_by') or {}).get('id')
        if by == (actor or {}).get('id') or (edit and by == 'owner'): return
        raise EngineError('not_your_draft', 'Only the agent that wrote this draft, or the owner, can change it', 403)
    def stamp(self, row, owner, actor):
        row['revision'] += 1; row['updated'] = int(time.time() * 1000)
        row['updated_by'] = {'id': 'owner', 'name': 'You'} if owner else {'id': str(actor['id'])[:80], 'name': str(actor['name'])[:60]}
    def waiting_people(self):
        # No lock: the people store calls this, and a draft write holds this lock while it tells that store.
        # list() copies the values in one step under the GIL.
        return {r.get('person_id') for r in list(self.rows.values()) if shows(r)}
    @staticmethod
    def closed(unified, row, outcome, sent_text=None, client_id=None):
        # Issue 178: the owner sent or discarded a draft; an agent's words in it are feedback.
        # Issue 757: client_id names the send it went with; it counts as sent only once that send went through.
        hook = getattr(unified, 'draft_closed', None)
        if callable(hook):
            try: hook(row, outcome, sent_text, client_id) if isinstance(client_id, str) else hook(row, outcome, sent_text)
            except Exception: pass
    def forget_people(self, people):
        """Issue 967: the chats of these people left Messages (Disconnect); their drafts go with them."""
        with self.lock:
            gone = [ident for ident, row in self.rows.items() if row.get('person_id') in people]
            for ident in gone:
                del self.rows[ident]
            if gone:
                self.save()
            for ident in gone:
                self.drop_files(ident)
    def close_sent(self, ident, revision, unified, client_id=None):
        """Issue 757: a draft sent from the drafts stack is deleted here, after its send went through (never before,
        so a refused send leaves it waiting). A draft changed or gone meanwhile is left alone."""
        with self.lock:
            row = self.rows.get(ident) if isinstance(ident, str) else None
            if not row or row.get('revision') != revision or row.get('state') != 'draft' or row.get('export'):
                return False
            del self.rows[ident]; self.save(); self.drop_files(ident)
            self.closed(unified, row, 'sent', row.get('text'), client_id)
            self.changed(unified, row)
            return True
    def agent_of(self, ident):
        """Issue 877: {'name'} of the agent a waiting draft is to be sent as, or None."""
        with self.lock:
            row = self.rows.get(ident) if isinstance(ident, str) else None
            return copy.deepcopy(row.get('as_agent')) if row and row.get('state') == 'draft' and row.get('as_agent') else None
    @staticmethod
    def changed(unified, row):
        # A chat started for a new contact (issue 176) is listed only while its draft waits: tell the inbox.
        hook = getattr(unified, 'drafts_changed', None)
        if callable(hook):
            try: hook(row.get('person_id'))
            except Exception: pass
    @staticmethod
    def agent_drafted(unified, row):
        # Issue 566: an agent saved a draft in this chat, which answers the owner's one-off Draft a reply.
        hook = getattr(unified, 'agent_drafted', None)
        if callable(hook):
            try: hook(row.get('person_id'))
            except Exception: pass
    def drop_files(self, ident):
        shutil.rmtree(self.files / ident, ignore_errors=True)
    @staticmethod
    def sniff(raw):
        # Never treat agent-supplied MIME as proof that untrusted bytes are an image.
        if raw.startswith(b'\x89PNG\r\n\x1a\n'): return 'image/png'
        if raw.startswith(b'\xff\xd8\xff'): return 'image/jpeg'
        if raw.startswith((b'GIF87a', b'GIF89a')): return 'image/gif'
        if raw.startswith(b'RIFF') and raw[8:12] == b'WEBP': return 'image/webp'
        if raw.startswith(b'%PDF-'): return 'application/pdf'
        return 'application/octet-stream'
    def store_files(self, ident, existing, files):
        """Validate every file first, then write them all. Returns the attachment records to add; the caller
        publishes them with the row in one revision (and one save), so no reader sees a record without its bytes
        or a draft that is only half built."""
        files = list(files or [])
        if len(existing) + len(files) > ATTACH_COUNT:
            raise EngineError('attach_limit', 'Up to 10 attachments per draft', 409)
        for data, _ in files:
            if not data or len(data) > ATTACH_MAX: raise EngineError('too_large', 'Files up to 25 MB can be attached', 413)
        used = sum(a.get('bytes', 0) for draft in self.rows.values() for a in draft.get('attachments', []))
        if used + sum(len(data) for data, _ in files) > STORAGE_MAX:
            raise EngineError('draft_storage_full', 'Draft attachments have reached their storage limit', 413)
        added, folder = [], self.files / ident
        try:
            for data, name in files:
                name = re.sub(r'[\x00-\x1f/\\]', '', str(name or 'Attachment')).strip()[:120] or 'Attachment'
                aid = secrets.token_hex(8)
                folder.mkdir(parents=True, exist_ok=True); os.chmod(folder, 0o700)
                tmp = folder / (aid + '.tmp')
                with tmp.open('wb') as f:
                    os.chmod(tmp, 0o600); f.write(data); f.flush(); os.fsync(f.fileno())
                os.replace(tmp, folder / aid)
                added.append({'id': aid, 'name': name, 'mime': self.sniff(data), 'bytes': len(data)})
        except BaseException:
            self.unlink_files(ident, added); raise
        return added
    def unlink_files(self, ident, added):
        for a in added:
            try: (self.files / ident / a['id']).unlink()
            except FileNotFoundError: pass
    def commit(self, ident, added):
        try: self.save()
        except BaseException:
            self.unlink_files(ident, added); raise
    def attachment_file(self, ident, attachment_id, person_id):
        """Issue 481: the bytes and name of a file saved in this chat's open draft, so the owner's Send uses the copy
        the composer already uploaded instead of uploading it again."""
        with self.lock:
            row = (self.rows.get(ident) if isinstance(ident, str) else None) or {}
            item = next((a for a in row.get('attachments', []) if a['id'] == attachment_id), None)
            if not item or row.get('person_id') != person_id or row.get('state') != 'draft':
                raise EngineError('draft_attachment_gone', 'Attach the file again', 409)
            try: data = (self.files / row['id'] / item['id']).read_bytes()
            except OSError: raise EngineError('draft_attachment_gone', 'Attach the file again', 409) from None
            return data, item.get('name') or 'Attachment'
    def attachments(self, method, row, rest, payload, raw, query, owner, actor, files=None):
        ident = row['id']
        if method == 'GET' and len(rest) == 1:
            item = next((a for a in row.get('attachments', []) if a['id'] == rest[0]), None)
            if not item: raise EngineError('not_found', 'Attachment not found', 404)
            from unified import Blob, INLINE_MIME
            return Blob(self.files / ident / item['id'], item['mime'], item['name'], item['mime'] in INLINE_MIME)
        if row['state'] != 'draft' or row.get('export') or row.get('preview'):
            raise EngineError('draft_closed', 'This draft is already submitted', 409)
        if not owner: self.mine(row, actor, edit=True)
        if method == 'PUT' and row.get('as_agent'):
            raise EngineError('agent_text_only', 'A draft sent as the agent is words only: no attachments', 409)
        if method == 'PUT' and not rest:
            # Issue 463: the composer names each upload once (key). When its answer was lost on the way back (a
            # gateway 502, a dropped connection) the retry carries the same key: the file is already here, so the
            # draft is answered as it is, whatever revision the retry names, and the photo is never stored twice.
            key = (query.get('key') or [''])[0] if files is None else ''
            key = key if UPLOAD_KEY.fullmatch(key or '') else ''
            if key and any(a.get('key') == key for a in row.get('attachments', [])):
                return {'draft': copy.deepcopy(row)}
            # Issue 481: the owner's composer uploads 2-3 photos at a time. Each one only adds a file to the open
            # draft, so a keyed owner append (append=1) is not fenced to the revision; every other write still is.
            append = owner and bool(key) and (query.get('append') or [''])[0] == '1'
            try: revision = int((query.get('revision') or [''])[0])
            except ValueError: revision = None
            if not append: self.check(row, {'revision': revision})
            if files is None:
                files = [(raw, (query.get('name') or ['Attachment'])[0])]
            # Every file of one call lands in ONE revision, so a viewer never sees a half-attached draft.
            added = self.store_files(ident, row.get('attachments', []), files)
            if key: added[0]['key'] = key
            before = copy.deepcopy(row)
            row.setdefault('attachments', []).extend(added)
            self.stamp(row, owner, actor)
            try: self.commit(ident, added)
            except BaseException:
                self.rows[ident] = before; raise
            return {'draft': copy.deepcopy(row)}
        if method == 'DELETE' and len(rest) == 1:
            self.check(row, payload)
            kept = [a for a in row.get('attachments', []) if a['id'] != rest[0]]
            if len(kept) == len(row.get('attachments', [])): raise EngineError('not_found', 'Attachment not found', 404)
            row['attachments'] = kept
            try: (self.files / ident / rest[0]).unlink()
            except FileNotFoundError: pass
            self.stamp(row, owner, actor); self.save(); return {'draft': copy.deepcopy(row)}
        raise EngineError('not_found', 'No such draft route', 404)
    def dispatch(self, method, suffix, payload, unified, owner=False, authority=None, remote_required=False, can_send=False, actor=None, raw=None, query=None, files=None):
        """files: optional [(bytes, name)] stored with a create/update POST or an attachments PUT in the same revision."""
        if not owner and actor is None:
            actor = {'id': 'machine', 'name': 'Wizard app key'}
        with self.lock:
            if not suffix and method == 'GET': return {'drafts': copy.deepcopy(list(self.rows.values()))}
            if not suffix and method == 'POST':
                person_id = payload.get('person_id')
                waiting = sum(1 for r in self.rows.values() if r['person_id'] == person_id and r['state'] == 'draft') if isinstance(person_id, str) else 0
                # Issue 353: agents line up to STACK_MAX drafts in one chat; the owner's
                # composer may always start one more beside them.
                if waiting >= STACK_MAX + (1 if owner else 0):
                    raise EngineError('draft_stack_full', 'This chat already has %d drafts. Update or delete one first.' % STACK_MAX, 409)
                if len(self.rows) >= 500: raise EngineError('draft_limit', 'Remove old drafts first', 429)
                ident = secrets.token_hex(16)
                row = {'id': ident, 'revision': 0, 'state': 'draft'}
            elif suffix:
                ident = suffix[0]; row = self.get(ident)
            else: raise EngineError('not_found', 'No such draft route', 404)
            if len(suffix) >= 2 and suffix[1] == 'attachments':
                return self.attachments(method, row, suffix[2:], payload, raw, query or {}, owner, actor, files)
            if len(suffix) <= 1:
                if method == 'GET': return {'draft': copy.deepcopy(row)}
                if method == 'DELETE' and owner:
                    if row.get('export'):
                        raise EngineError('draft_frozen', 'Independent review outstanding; refresh independent terminal status first.', 409)
                    if row['state'] == 'sending': raise EngineError('draft_sending', 'Delivery may still be in progress', 409)
                    self.check(row, payload); del self.rows[ident]; self.save(); self.drop_files(ident)
                    # The view says why it closed a draft: 'sent' (with the text it sent) or 'discarded'.
                    if row['state'] == 'draft': self.closed(unified, row, payload.get('outcome'), payload.get('sent_text'), payload.get('client_id'))
                    self.changed(unified, row); return {'deleted': True}
                if method == 'DELETE' and not owner:
                    # Discarding an unsent draft is a draft action, never a provider write.
                    self.mine(row, actor); self.check(row, payload)
                    if row['state'] != 'draft' or row.get('export') or row.get('preview'):
                        raise EngineError('draft_closed', 'The owner is reviewing or has sent this draft', 409)
                    del self.rows[ident]; self.save(); self.drop_files(ident)
                    self.changed(unified, row); return {'deleted': True}
                if method == 'POST':
                    if suffix: self.check(row, payload)
                    if suffix and not owner: self.mine(row, actor, edit=True)
                    if row['state'] != 'draft': raise EngineError('draft_closed', 'This draft is already submitted', 409)
                    fields = {}
                    for key, maximum in [('person_id', 300), ('identity_id', 300), ('text', 16384)]:
                        value = payload.get(key)
                        # Text may be empty while the draft is attachments only, or the owner is mid-edit.
                        if not isinstance(value, str) or (key != 'text' and not value.strip()) or len(value) > maximum or '\x00' in value:
                            raise EngineError('invalid_draft', 'Choose a recipient, channel and message', 400)
                        fields[key] = value
                    if not suffix and not fields['text'].strip() and not owner:
                        raise EngineError('invalid_draft', 'Write the draft message', 400)
                    # No client supplied approval, preview, status, upload or send fields are ever retained.
                    created_by = row.get('created_by') or ({'id': 'owner', 'name': 'You'} if owner else
                                                           {'id': str(actor['id'])[:80], 'name': str(actor['name'])[:60]})
                    # Text and any files arrive together as ONE revision: a create with attachments is never visible
                    # as a text-only draft (revision 1) followed by an attach (revision 2).
                    added = self.store_files(ident, row.get('attachments', []), files) if files else []
                    # The words an agent last wrote stay with the draft while the owner edits it (issue 178 feedback).
                    wrote = {k: row[k] for k in ('agent_text', 'agent_name') if k in row}
                    if not owner and fields['text'].strip():
                        wrote = {'agent_text': fields['text'], 'agent_name': str(actor['name'])[:60]}
                    # Issue 877: an agent's draft may be one it wants sent as itself (as_agent). The owner's own edit
                    # makes the words his (Edit), so his save drops it; an agent's update keeps it unless it says false.
                    speaks = {}
                    if not owner:
                        flag = payload.get('as_agent')
                        if flag is not None and not isinstance(flag, bool):
                            raise EngineError('invalid_draft', 'as_agent is true or false', 400)
                        if flag or (flag is None and row.get('as_agent')):
                            speaks = {'as_agent': {'name': str(actor['name'])[:60]}}
                            if files or row.get('attachments'):
                                raise EngineError('agent_text_only', 'A draft sent as the agent is words only: no attachments', 400)
                    row = {**fields, 'id': ident, 'revision': row['revision'], 'state': 'draft', 'created_by': created_by,
                           'attachments': row.get('attachments', []) + added, **wrote, **speaks}
                    self.stamp(row, owner, actor)
                    previous = self.rows.get(ident); self.rows[ident] = row
                    try: self.commit(ident, added)
                    except BaseException:
                        if previous is None: self.rows.pop(ident, None); self.drop_files(ident)
                        else: self.rows[ident] = previous
                        raise
                    if previous is None: self.changed(unified, row)
                    if not owner: self.agent_drafted(unified, row)
                    return {'draft': copy.deepcopy(row)}
            if len(suffix) == 2 and method == 'POST' and (owner or (can_send and suffix[1] in ('preview', 'send'))):
                self.check(row, payload)
                if suffix[1] in ('export', 'authority-status'):
                    if authority is None:
                        raise EngineError('authority_unavailable', 'Independent authority not configured', 503)
                    if suffix[1] == 'export':
                        if row['state'] not in ('draft', 'exported'):
                            raise EngineError('draft_closed', 'This draft is already submitted', 409)
                        if not row.get('export'):
                            exact = authority.exact(row, unified)
                            # Freeze and fsync request ID/exact payload BEFORE any network call.
                            # Timeout/crash after remote commit retries identical ID and payload.
                            row['export'] = {'payload': dict(exact, request_id=secrets.token_hex(24)),
                                             'revision': row['revision'], 'authority_origin': authority.endpoint}
                            row['state'] = 'exported'; self.save()
                        update = authority.submit(row['export'])
                    else:
                        if not row.get('export', {}).get('remote_id'):
                            raise EngineError('export_retry', 'Retry export to recover its independent ID', 409)
                        update = authority.refresh(row['export'])
                    row['export'].update(update)
                    if update['remote_status'] == 'matrix-delivered':
                        row['authority_receipt'] = row.pop('export'); row['state'] = 'sent'
                    self.save()
                    return {'draft': copy.deepcopy(row), 'review_origin': update['review_origin']}
                if suffix[1] in ('preview', 'send') and (remote_required or row.get('export') or row.get('authority_receipt')):
                    raise EngineError('remote_required', 'Independent review required; no local fallback', 403)
                if suffix[1] in ('preview', 'send') and row.get('attachments') and row['state'] == 'draft':
                    raise EngineError('draft_has_attachments', 'Open the chat to send this draft with its attachments', 409)
                if suffix[1] == 'preview':
                    if row['state'] != 'draft': raise EngineError('draft_closed', 'This draft is already submitted', 409)
                    preview = unified.preview(row['person_id'], {'identity_id': row['identity_id'], 'text': row['text']})
                    row['preview'] = preview; row['preview_until'] = time.time() + 900; self.save()
                    return {'draft': copy.deepcopy(row)}
                if suffix[1] == 'send':
                    if row['state'] in ('sent', 'queued'): return {'draft': copy.deepcopy(row), 'delivery': row['delivery']}
                    if row.get('as_agent') and row['state'] == 'draft':
                        if not owner: raise EngineError('owner_only', 'Only the owner sends a message as the agent', 403)
                        # Issue 877: the agent's own words go out as they are, as the agent's (no translation review).
                        row['state'] = 'sending'; self.save()
                        try:
                            result = unified.send(row['person_id'], {'client_id': ident, 'text': row['text'], 'identity_id': row['identity_id'],
                                                                     'as_agent': row['as_agent']}, review=False)
                        except BaseException:
                            row['state'] = 'draft'; self.save(); raise
                        row['state'] = 'queued' if result.get('state') == 'queued' else 'sent'
                        row['delivery'] = result; self.save()
                        if owner: self.closed(unified, row, 'sent', row.get('text'))
                        return {'draft': copy.deepcopy(row), 'delivery': result}
                    if not row.get('preview'): raise EngineError('draft_review_required', 'Review this revision before clicking Send', 409)
                    if row['state'] == 'draft' and row.get('preview_until', 0) < time.time():
                        raise EngineError('preview_expired', 'Review this draft again before sending', 409)
                    if row['preview'].get('error') and payload.get('send_original') is not True:
                        raise EngineError('translation_failed', 'Explicitly choose Send original or review again', 409)
                    # Persist before crossing the provider boundary. No agent can edit an in-flight draft.
                    row['state'] = 'sending'; self.save()
                    result = unified.send(row['person_id'], {'preview_id': row['preview']['id'],
                        'send_original': payload.get('send_original') is True, 'client_id': ident})
                    row['state'] = 'queued' if result.get('state') == 'queued' else 'sent'
                    row['delivery'] = result; self.save()
                    if owner: self.closed(unified, row, 'sent', row.get('text'))
                    return {'draft': copy.deepcopy(row), 'delivery': result}
            raise EngineError('not_found', 'No such draft route', 404)
