"""Usage: AGENT_STAGE_DIR=<dir> python tests/wizard_voice_stage.py <port>
Issue 847 staging: voice notes in a Wizard-to-Wizard (Marmot) chat. The real ViewServer and UnifiedInbox with a
SYNTHETIC chat ('Ana Wizard') fed through the real Marmot mirror (UnifiedInbox.marmot). The stand-in engine answers
like wnd 0.12.0: incoming attachments come through engine.timeline_attachments (imeta tags), sends go through
send_media (the type is guessed from the file name as wnd does) and come back in the timeline, and media_download
returns the stored bytes. The incoming note is a 3 s synthetic tone (ffmpeg). No relay, Blossom or real account.
Writes <dir>/state.json (incoming sha, the engine's sent files appear in <dir>/sent.json).
"""
import hashlib, json, os, subprocess, sys, tempfile, time
from unittest.mock import Mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR') or sys.exit('AGENT_STAGE_DIR required'); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
from web import ViewServer
from unified import UnifiedInbox
from drafts import Drafts
from engine import timeline_attachments

NOW = time.time()
ANA, GROUP = 'a1' * 32, 'aa' * 32
tone = os.path.join(OUT, 'incoming.ogg')
subprocess.run(['ffmpeg', '-y', '-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i', 'sine=frequency=330:duration=3', '-ac', '1', '-ar', '48000',
                '-c:a', 'libopus', '-b:a', '24k', tone], check=True)
VOICE = open(tone, 'rb').read()
BLOBS = {hashlib.sha256(VOICE).hexdigest(): VOICE}
TYPES = {'ogg': 'audio/ogg', 'm4a': 'audio/mp4', 'webm': 'video/webm', 'png': 'image/png', 'jpg': 'image/jpeg'}  # wnd guess_media_type


def imeta(digest, mime, name):
    return ['imeta', 'url https://blossom.example/' + 'd' * 64, 'm ' + mime, 'filename ' + name, 'plaintext_sha256 ' + digest, 'v encrypted-media-v2']


ROWS = [{'message_id': '01' * 32, 'author': ANA, 'direction': 'received', 'text': 'Listen to this', 'created_at': NOW - 120, 'tags': []},
        {'message_id': '02' * 32, 'author': ANA, 'direction': 'received', 'text': '', 'created_at': NOW - 110,
         'tags': [imeta(hashlib.sha256(VOICE).hexdigest(), 'audio/ogg', 'voice-message.ogg')]}]
SENT = []


class Engine(fx.FakeEngine):
    def __init__(self): super().__init__(); self.ready = True
    def dms(self): return {'dms': [{'group_id': GROUP, 'name': '', 'members': [{'member_id': ANA, 'npub': '', 'display_name': 'Ana Wizard'}, {'member_id': fx.KEY}]}]}
    def invites(self): return {'invites': []}
    def messages(self, group, limit=100, **k):
        if group != GROUP:
            return {'messages': []}
        return {'messages': [{'message_id': r['message_id'], 'group_id': group, 'author': r['author'], 'author_name': '', 'direction': r['direction'],
                              'text': r['text'], 'created_at': r['created_at'], 'attachments': timeline_attachments({'media': {'imeta': r['tags']}})} for r in ROWS]}
    def send(self, group, payload):
        mid = hashlib.sha256(payload['request_id'].encode()).hexdigest()
        ROWS.append({'message_id': mid, 'author': fx.KEY, 'direction': 'sent', 'text': payload['text'], 'created_at': time.time(), 'tags': []})
        return {'group_id': group, 'message_ids': [mid], 'published': 1}
    def send_media(self, group, payload):
        mid = hashlib.sha256(payload['request_id'].encode()).hexdigest()
        atts, tags = [], []
        for p in payload['paths']:
            data = open(p, 'rb').read(); digest = hashlib.sha256(data).hexdigest(); name = os.path.basename(p)
            mime = TYPES.get(name.rsplit('.', 1)[-1], 'application/octet-stream')
            BLOBS[digest] = data; atts.append({'sha256': digest, 'mime': mime, 'filename': name}); tags.append(imeta(digest, mime, name))
            SENT.append({'name': name, 'mime': mime, 'size': len(data)})
        with open(os.path.join(OUT, 'sent.json'), 'w') as f: f.write(json.dumps(SENT))
        ROWS.append({'message_id': mid, 'author': fx.KEY, 'direction': 'sent', 'text': payload.get('text') or '', 'created_at': time.time(), 'tags': tags})
        return {'group_id': group, 'message_ids': [mid], 'published': 1, 'attachments': atts}
    def media_download(self, group, digest, output):
        with open(output, 'wb') as f: f.write(BLOBS[digest])
        return {'size': len(BLOBS[digest])}


tmp = tempfile.mkdtemp(dir=OUT)
engine = Engine(); engine.data = tmp
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18847
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
inbox.mx = Mock(return_value={'event_id': '$sent'})
inbox.matrix_token = lambda: 'staged'
server.drafts = Drafts(tmp)
inbox.marmot()  # the real Wizard-to-Wizard mirror
ana = inbox.store.identity('messenger', GROUP, 'Ana Wizard')
token, session = server.auth.create()
state = {'port': port, 'origin': origin, 'cookie': token, 'csrf': session['csrf'], 'data': tmp, 'ana': ana['person_id'],
         'incoming': 'messenger:' + '02' * 32}
with open(os.path.join(OUT, 'state.json'), 'w') as f: f.write(json.dumps(state))
print('ready', flush=True)
server.serve_forever()
