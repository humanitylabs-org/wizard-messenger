"""Usage: STAGE_DIR=<dir> [SPEECH_AT=http://127.0.0.1:<agent service>] python tests/auto_transcripts_stage.py <port>
MISSED=1 (issue 986) starts with the Agent Service unreachable and two notes it missed: $missed and $burned.
Issue 977 staging: voice notes arrive in synthetic WhatsApp and Signal chats of the real ViewServer and UnifiedInbox, as
the bridges' own Matrix events, with their audio on a stand-in homeserver (<port>+1). Speech-to-text is a stand-in Agent
Service (<port>+2) unless SPEECH_AT names a real one (token: SPEECH_TOKEN). A real one, or a box, needs
wizard-agent-service#1074 (its branch builder/977-app-transcribe until that is merged): without it the box can't
transcribe by itself and Messenger keeps the Transcribe button. Everything between is production code,
including the transcript workers. Control: write <dir>/ctl/<n>.json, read the answer from <dir>/ctl/<n>.out:
  {"do": "arrive", "chat": "whatsapp|signal|old", "id": "<name>", "ms": 3000, "age": <seconds>, "mine": 1, "song": 1,
      "before": 1}   1 = stored by a Messenger that did not transcribe by itself yet (issue 986)
  {"do": "speech", "down": 0|1, "wait": <seconds>}   the stand-in's behaviour; a note of 9 minutes always takes 8 s
  {"do": "reach", "off": 0|1}   1 = the Agent Service can't be reached at all: nothing listens on its address
  {"do": "message", "id": "<name>"}                  the stored transcript and its state
"""
import json, os, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock
from pathlib import Path
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests')]
OUT = os.environ.get('STAGE_DIR') or sys.exit('STAGE_DIR required'); os.makedirs(OUT, exist_ok=True)
port = int(sys.argv[1]) if len(sys.argv) > 1 else 19771
os.environ.update(MESSENGER_COOKIE_SECURE='0', MATRIX_URL='http://127.0.0.1:%d' % (port + 1),
                  MESSENGER_AGENT_SERVICE=os.environ.get('SPEECH_AT') or 'http://127.0.0.1:%d' % (port + 2),
                  MESSENGER_AGENT_INBOX_TOKEN=os.environ.get('SPEECH_TOKEN') or 'messenger-' + 's' * 40)
import test_web as fx
import voice_transcripts
from drafts import Drafts
from unified import UnifiedInbox
from web import ViewServer

voice_transcripts.RETRY_AFTER = float(os.environ.get('RETRY_AFTER') or 2)
RAW = 'hey its me so about saturday i can come at five then on sunday we could go hiking'
AUDIO = {}
SPEECH = {'down': False, 'wait': 1.0, 'heard': []}


def tone(ms):
    if ms not in AUDIO:
        path = os.path.join(OUT, 'tone-%d.ogg' % ms)
        subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'lavfi', '-i', 'sine=frequency=330:duration=%g' % (ms / 1000), '-ac', '1',
                        '-ar', '48000', '-c:a', 'libopus', '-b:a', '12k', path], check=True)
        with open(path, 'rb') as f:
            AUDIO[ms] = f.read()
    return AUDIO[ms]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, status, body, mime='application/json'):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status); self.send_header('Content-Type', mime); self.send_header('Content-Length', str(len(data))); self.end_headers(); self.wfile.write(data)


class Homeserver(Handler):
    def do_GET(self):
        if '/media/download/' in self.path:
            ms = next((k for k in list(AUDIO) if '/%d-' % k in self.path), None)
            if ms: return self.send(200, AUDIO[ms], 'audio/ogg')
        self.send(404, {})


class Speech(Handler):
    def do_POST(self):
        data = self.rfile.read(int(self.headers.get('Content-Length') or 0))
        ms = next((k for k, v in AUDIO.items() if v == data), 0)
        SPEECH['heard'].append({'path': self.path, 'type': self.headers.get('Content-Type'), 'ms': ms})
        if SPEECH['down']: return self.send(503, {'error': 'transcriber_unavailable'})
        time.sleep(8 if ms >= 540000 else SPEECH['wait'])
        self.send(200, {'text': RAW})


engine = fx.FakeEngine(); engine.ready = True; engine.data = tempfile.mkdtemp(dir=OUT)
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = server.unified = UnifiedInbox(engine.data, engine)
inbox.matrix_token = lambda: 'staged'
inbox.mx = Mock(return_value={})
server.drafts = Drafts(engine.data)
CHATS = {}
for key, network, name, kind in (('whatsapp', 'whatsapp', 'Noa', 'person'), ('signal', 'signal', 'Family', 'group'), ('old', 'whatsapp', 'Ben', 'person')):
    room = '!%s:messenger.internal' % key
    CHATS[key] = (inbox.store.identity(network, room, name, kind=kind), {'kind': kind, 'label': name, 'names': {'@%s_1:messenger.internal' % network: 'Ana' if kind == 'group' else name}}, network)
    inbox.rooms[room] = CHATS[key][1]


def arrive(q):
    identity, meta, network = CHATS[q['chat']]; ms = int(q.get('ms', 3000)); tone(ms)
    content = {'msgtype': 'm.audio', 'body': 'Voice message', 'url': 'mxc://messenger.internal/%d-%s' % (ms, q['id']), 'info': {'mimetype': 'audio/ogg; codecs=opus', 'duration': ms}}
    if q.get('song'): content.update(body='song.ogg', filename='song.ogg')
    else: content.update({'org.matrix.msc3245.voice': {}, 'org.matrix.msc1767.audio': {'duration': ms, 'waveform': [300, 700, 500, 900] * 10}})
    if q.get('text'): content = {'msgtype': 'm.text', 'body': q['text']}
    sender = inbox.owner if q.get('mine') else '@%s_1:messenger.internal' % network
    if q.get('before'): inbox.store.transcribes = lambda: False
    inbox.ingest(identity, meta, {'event_id': '$' + q['id'], 'type': 'm.room.message', 'sender': sender,
                                  'origin_server_ts': int((time.time() - float(q.get('age', 0))) * 1000), 'content': content}, live=True)
    inbox.store.transcribes = inbox.transcripts.possible
    return {'ok': True}


def reach(on):
    server = SPEECH.pop('server', None)
    if server: server.shutdown(); server.server_close()
    if on:
        SPEECH['server'] = ThreadingHTTPServer(('127.0.0.1', port + 2), Speech)
        threading.Thread(target=SPEECH['server'].serve_forever, daemon=True).start()
    return {'ok': True}


def control(q):
    if q['do'] == 'arrive': return arrive(q)
    if q['do'] == 'reach': return reach(not q.get('off'))
    if q['do'] == 'speech':
        SPEECH.update(down=bool(q.get('down')), wait=float(q.get('wait', 1)))
        return {'heard': SPEECH['heard']}
    m = inbox.store.message('$' + q['id'])
    return {k: m[k] for k in ('transcript', 'transcript_state', 'transcript_error')}


def controls():
    folder = Path(OUT) / 'ctl'; folder.mkdir(exist_ok=True)
    while True:
        for f in sorted(folder.glob('*.json')):
            answer = json.dumps(control(json.loads(f.read_text()))); f.unlink()
            part = f.with_suffix('.part'); part.write_text(answer); part.rename(f.with_suffix('.out'))
        time.sleep(0.03)


threading.Thread(target=ThreadingHTTPServer(('127.0.0.1', port + 1), Homeserver).serve_forever, daemon=True).start()
reach(not os.environ.get('MISSED'))
for i in range(6):
    arrive({'chat': 'whatsapp', 'id': 't%d' % i, 'text': 'Line %d about the weekend' % i, 'age': 900 - i})
arrive({'chat': 'signal', 'id': 'g1', 'text': 'Morning all', 'age': 800})
arrive({'chat': 'old', 'id': 'o1', 'age': 30 * 86400}); arrive({'chat': 'old', 'id': 'song', 'song': 1, 'age': 30 * 86400 - 60})
if os.environ.get('MISSED'):  # issue 986: what an update finds on a box whose Agent Service could not be reached so far
    arrive({'chat': 'whatsapp', 'id': 'burned', 'age': 7200, 'before': 1})
    inbox.store.transcript_mark('$burned', 'failed', voice_transcripts.FAILED)
    arrive({'chat': 'whatsapp', 'id': 'missed', 'age': 3600, 'before': 1})
inbox.transcripts.start(inbox.stop)
threading.Thread(target=controls, daemon=True).start()
token, session = server.auth.create()
with open(os.path.join(OUT, 'state.json'), 'w') as f:
    json.dump({'port': port, 'origin': origin, 'cookie': token, 'csrf': session['csrf'],
               'people': {k: v[0]['person_id'] for k, v in CHATS.items()}}, f)
print('ready', flush=True)
server.serve_forever()
