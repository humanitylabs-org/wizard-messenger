"""Voice notes transcribe themselves (issue 977): the words are there before the chat or its preview is opened.

A new voice note (from anyone, or sent by the owner) is stored with transcript_state 'running'. A worker here fetches its
audio, asks the box's own speech-to-text for the words and saves them through UnifiedInbox.save_transcript, the path the
Transcribe button uses, so they are tidied the same way and the change feed takes them to every device. One automatic
try and one automatic retry; then the note is 'failed' and the view offers Retry transcription.

The audio goes to one place only: the Agent Service's /wizard/voice/transcribe, what the button reaches through the
shell, with Messenger's own app token. That route refuses an app when the box's speech-to-text could be read by anyone
else (DECISIONS no. 118). Refused, no token, or an Agent Service without wizard-agent-service#1074: nothing is sent anywhere, and the view keeps the
Transcribe button.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request

import app_wake
from tinfoil_link import _OPENER

PATH = '/wizard/voice/transcribe'
JOB = re.compile(re.escape(PATH) + r'/jobs/[0-9a-f]{32}')
MAX_BYTES = 25 * 1024 * 1024   # the Transcribe button's own limit
RETRY_AFTER = 15               # seconds before the one automatic retry
OFF_FOR = 600                  # seconds before asking again after the box said it can't do this
POLL = 1.0                     # how often an idle worker looks for a new note
SHORT_MS = 120_000             # one worker leaves longer notes to the other, so a long one never holds up the rest
RECENT_DAYS = 3                # an older note that turns up (a newly linked account) waits until it is on screen
FAILED = 'Could not transcribe'
TOO_BIG = 'Voice note is larger than 25 MB'
NO_SPEECH = 'No speech found'
# These networks' bridges mark a voice note as one. On the others a recording looks like any audio file.
MARKED = frozenset(('telegram', 'whatsapp', 'signal', 'messenger', 'instagram', 'facebook'))
MUSIC = frozenset(('audio/mpeg', 'audio/mp3', 'audio/flac', 'audio/x-flac', 'audio/wav', 'audio/x-wav'))
TYPES = {'audio/opus': 'audio/ogg', 'application/ogg': 'audio/ogg', 'audio/m4a': 'audio/mp4', 'video/mp4': 'audio/mp4',
         'video/webm': 'audio/webm', 'audio/mp3': 'audio/mpeg', 'audio/x-wav': 'audio/wav', 'audio/wave': 'audio/wav',
         'audio/3gpp2': 'audio/3gpp', 'audio/caf': 'audio/x-caf'}


def is_voice_note(network, msgtype, media):
    """A recording, not a song or another audio file sent as a file (those keep the Transcribe button)."""
    if msgtype != 'm.audio' or not isinstance(media, dict) or not (media.get('mxc') or media.get('marmot')):
        return False
    if media.get('voice') or not media.get('filename'):
        return True
    return network not in MARKED and audio_type(media.get('mime')) not in MUSIC


def audio_type(mime):
    mime = (mime or '').split(';', 1)[0].strip().lower()
    return TYPES.get(mime, mime)


class Unavailable(Exception):
    """This box doesn't transcribe for apps: no token, an older Agent Service, or no private speech-to-text."""


class Refused(Exception):
    """Trying again won't change the answer; the message is for the owner."""


def call(path, *, data=None, mime=None, timeout=60):
    """(status, json) from the Agent Service. Raises OSError when it doesn't answer."""
    base = (os.environ.get('MESSENGER_AGENT_SERVICE', '').strip() or app_wake.BASE).rstrip('/')
    headers = {'Authorization': 'Bearer ' + app_wake.token(), 'Accept': 'application/json'}
    if data is not None:
        headers.update({'Content-Type': mime, 'Prefer': 'respond-async'})
    request = Request(base + path, data=data, method='GET' if data is None else 'POST', headers=headers)
    try:
        with _OPENER.open(request, timeout=timeout) as response:  # nosec B310 box-only peer
            status, raw = response.status, response.read(1024 * 1024)
    except HTTPError as e:
        status, raw = e.code, e.read(64 * 1024)
    try:
        body = json.loads(raw or b'null')
    except ValueError:
        body = None
    return status, body if isinstance(body, dict) else {}


def speech_to_text(data, mime):
    """The words in one recording. A long one is a job on the box, followed until it is done."""
    until = time.monotonic() + 240 + 45 * (len(data) // (1024 * 1024) + 1)  # a little over the Agent Service's own limit
    status, body = call(PATH, data=data, mime=mime)
    if status in (401, 403, 404, 409):
        raise Unavailable()
    while status == 202 and JOB.fullmatch(str(body.get('poll'))) and time.monotonic() < until:
        time.sleep(0.5)
        status, body = call(body['poll'])
    if status in (400, 413, 415):
        raise Refused(FAILED)
    if status != 200:
        raise ValueError('speech-to-text answered %s' % status)
    text = body.get('text')
    if not isinstance(text, str) or not text.strip():
        raise Refused(NO_SPEECH)
    return text.strip()


class AutoTranscripts:
    def __init__(self, inbox, listen=speech_to_text):
        self.inbox, self.store, self.listen = inbox, inbox.store, listen
        self.lock, self.busy, self.due = threading.Lock(), set(), {}
        self.off_until = 0

    def possible(self):
        return bool(app_wake.token()) and time.monotonic() >= self.off_until

    def start(self, stop):
        for short in (False, True):
            threading.Thread(target=self.work, args=(stop, short), name='transcripts-%d' % short, daemon=True).start()

    def work(self, stop, short):
        while not stop.is_set():
            try:
                message_id = self.claim(short)
                if message_id:
                    self.run(message_id)
                    continue
            except Exception:
                pass  # a busy store: the note is still marked, so the next look finds it
            stop.wait(POLL)

    def claim(self, short=False):
        """The newest waiting note no worker has, or None."""
        if not self.possible():
            for note in self.store.transcripts_waiting():
                self.store.transcript_mark(note['id'], None)
            return None
        with self.lock:
            now = time.monotonic()
            for note in self.store.transcripts_waiting():
                if note['id'] in self.busy or self.due.get(note['id'], 0) > now or (short and (note['duration'] or 0) > SHORT_MS):
                    continue
                self.busy.add(note['id'])
                return note['id']
        return None

    def run(self, message_id):
        try:
            self.due.pop(message_id, None)
            message = self.store.message(message_id)
            try:
                self.inbox.save_transcript(message_id, {'text': self.words(message)})
            except Unavailable:
                self.off_until = time.monotonic() + OFF_FOR
                self.store.transcript_mark(message_id, None)
            except Refused as e:
                self.store.transcript_mark(message_id, 'failed', str(e))
            except Exception:
                if message['transcript_state'] == 'retry':
                    self.store.transcript_mark(message_id, 'failed', FAILED)
                else:
                    self.due[message_id] = time.monotonic() + RETRY_AFTER
                    self.store.transcript_mark(message_id, 'retry')
        finally:
            with self.lock:
                self.busy.discard(message_id)

    def words(self, message):
        media = json.loads(message['media'] or '{}')
        if (media.get('size') or 0) > MAX_BYTES:
            raise Refused(TOO_BIG)
        blob = self.inbox.media(message['id'], None)
        data = blob.path.read_bytes()
        if len(data) > MAX_BYTES:
            raise Refused(TOO_BIG)
        served = audio_type(blob.mime)
        return self.listen(data, served if served.startswith('audio/') else audio_type(media.get('mime')))

    def want(self, message_id):
        """An older note is on screen in an open chat: transcribe it too. A note that already failed waits for a tap."""
        self.store.queue_transcript(message_id, recent=False)
        return {'message': self.inbox.row(message_id)}
