"""Old Telegram "Too large file" lines open as the real file (issue 525, switch telegram-originals).

When the private homeserver refused a big upload (its 50 MB default before issue 524), the Telegram bridge posted
"Too large file <name> (<size> MiB)" in place of the media (mautrix-telegram tomatrix.go). The bridge still knows which
Telegram message that line stands for, so with the switch on:
- the line comes to the view as a file attachment (its name and size from the line), so the usual file bubble shows,
  and a tap downloads it with progress (the Android app hands it to its download manager);
- its media address streams the file from the bridge (plumbing/telegram-bridge/originals.patch:
  GET /v3/wizard/original?room_id=&event_id=, which fetches the Telegram message again) straight to the phone. Nothing
  is written to the box: no copy in the homeserver, none in Messenger's media cache.
Switch off, the line stays the plain text it always was and the address answers "No media on that message".
"""
import mimetypes
import re
import threading
from typing import NoReturn
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from engine import EngineError

SWITCH = 'telegram-originals'
# The bridge's own words (tomatrix.go: fmt.Sprintf("Too large file %s (%.2f MiB)", name, size/1024/1024)).
TOO_LARGE = re.compile(r'Too large file (.*) \((\d{1,7}\.\d{2}) MiB\)', re.S)
MIB = 1024 * 1024
# At most this many originals stream at once (a phone's first look plus its download manager, and one more).
STREAMS = 3
CHUNK = 256 * 1024


def too_large_file(original):
    """(file name, size in bytes as the line rounds it) for the bridge's "Too large file" line, else None. Pure."""
    if not isinstance(original, str) or len(original) > 600:
        return None
    match = TOO_LARGE.fullmatch(original.strip())
    if not match:
        return None
    name = ' '.join(match.group(1).split())[:200] or 'File'
    return name, int(float(match.group(2)) * MIB)


def view_row(row):
    """Turn a decorated timeline row for such a line into a file attachment, in place. Rows of other networks, other
    texts and deleted lines are left alone. Returns True when it changed the row."""
    if row.get('network') != 'telegram' or row.get('msgtype') != 'm.text' or row.get('deleted') or row.get('media'):
        return False
    found = too_large_file(row.get('original'))
    if not found:
        return False
    name, size = found
    row.update(msgtype='m.file', original='', translated=None, translation_error=None,
               media={'filename': name, 'size': size, 'original': True})
    row.pop('links', None)
    return True


def _fail(code, message, status) -> NoReturn:
    raise EngineError(code, message, status)


class Stream:
    """A file the view server copies to the client as it arrives (never stored). close() always runs."""

    def __init__(self, response, first, mime, filename, length, release):
        self.response, self.first, self.mime, self.filename, self.length = response, first, mime, filename, length
        self._release = release
        self.inline = False

    def chunks(self):
        if self.first:
            yield self.first
        while True:
            chunk = self.response.read(CHUNK)
            if not chunk:
                return
            yield chunk

    def __del__(self):
        self.close()

    def close(self):
        release, self._release = getattr(self, '_release', None), None
        try:
            self.response.close()
        finally:
            if release:
                release()


def _bridge(inbox):
    """(base URL, provisioning token) of this Messenger's Telegram bridge; operator config, never from a request."""
    connectors = getattr(inbox, 'connectors', None)
    if connectors is not None:
        try:
            return connectors.config('telegram')
        except EngineError:
            pass
    if not inbox.telegram_configured():
        _fail('telegram_not_configured', 'Telegram is not connected on this Messenger', 409)
    return inbox.bridge, inbox.keys()['provisioning']


def _slots(inbox):
    slots = inbox.__dict__.get('_telegram_originals')
    if slots is None:
        slots = inbox.__dict__.setdefault('_telegram_originals', threading.BoundedSemaphore(STREAMS))
    return slots


def _answer(error) -> NoReturn:
    """The bridge's refusal in plain words. Only its error code is read, never its text."""
    try:
        import json
        code = json.loads(error.read(65536) or b'{}').get('errcode')
    except (ValueError, AttributeError, OSError):
        code = None
    if code == 'M_NOT_FOUND':
        _fail('original_gone', 'Telegram no longer has this file', 404)
    if code == 'M_FORBIDDEN':
        _fail('telegram_not_connected', 'Telegram is not connected. Connect it again to open this file.', 409)
    if error.code == 404:
        # A bridge without the route (an older image).
        _fail('original_unsupported', 'This Messenger cannot open old Telegram files yet. Update it and try again.', 409)
    _fail('upstream_unavailable', 'Telegram did not answer. Try again.', 503)


def open_original(inbox, message, timeout=60):
    """A Stream of the real file behind one "Too large file" line, or EngineError in plain words."""
    from unified import INLINE_MIME, download_mime, sniff  # late: unified imports this module
    found = too_large_file(message.get('original')) if message.get('msgtype') == 'm.text' and not message.get('deleted') else None
    if message.get('network') != 'telegram' or found is None or not inbox.switch_on(SWITCH):
        _fail('not_found', 'No media on that message', 404)
    room, event = message.get('address') or '', message.get('id') or ''
    if not room.startswith('!') or not event.startswith('$'):
        _fail('not_found', 'No media on that message', 404)
    base, token = _bridge(inbox)
    slots = _slots(inbox)
    if not slots.acquire(blocking=False):
        _fail('busy', 'Another big Telegram file is downloading. Try again when it is done.', 429)
    response = None
    try:
        query = urlencode({'room_id': room, 'event_id': event, 'user_id': inbox.owner})
        request = Request(base.rstrip('/') + '/_matrix/provision/v3/wizard/original?' + query,
                          headers={'Authorization': 'Bearer ' + token, 'Accept': '*/*'})
        try:
            response = urlopen(request, timeout=timeout)
        except HTTPError as error:
            _answer(error)
        except (URLError, TimeoutError, OSError, ValueError):
            _fail('upstream_unavailable', 'Telegram did not answer. Try again.', 503)
        first = response.read(CHUNK)
        try:
            length = int(response.headers.get('Content-Length') or 0) or None
        except ValueError:
            length = None
        declared = (response.headers.get('Content-Type') or '').split(';')[0].strip().lower()
        name = found[0]
        if '.' not in name[-8:]:
            name += mimetypes.guess_extension(declared or '') or ''
        served = sniff(first[:64])
        # Never trust a declared type: sniffed bytes decide, as for every other download (Blob in unified).
        mime = served if served in INLINE_MIME else download_mime(served, declared, name)
        return Stream(response, first, mime, name, length, slots.release)
    except BaseException:
        if response is not None:
            response.close()
        slots.release()
        raise
