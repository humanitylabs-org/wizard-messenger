"""Usage: AGENT_STAGE_DIR=<dir> python tests/album_delivery_stage.py <port>, then node tests/album_delivery_browser.cjs.
Wizard-os issue 1769: a real ViewServer + real UnifiedInbox store with one WhatsApp chat whose bridge answers sends
(message_status_events on, as the box's init writes it). A stand-in for the stock WhatsApp bridge takes each Matrix
message the way mautrix-whatsapp does: only the message's own image (`url`) goes to WhatsApp, a Wizard extension such
as org.wizard.gallery is ignored. Every photo that reached "WhatsApp" is written to <dir>/whatsapp.json.
<dir>/answer.txt says how the bridge answers: ok (SUCCESS for each message) or fail:<photo numbers> (FAIL for those
photos of an album, counted from 1, SUCCESS for the rest)."""
import hashlib, json, os, sys, tempfile, threading, time
from unittest.mock import Mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR') or tempfile.mkdtemp(); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
import unified
from web import ViewServer
from unified import UnifiedInbox
from drafts import Drafts

unified.CONFIRM_TEXT_MS = unified.CONFIRM_MEDIA_MS = int(os.environ.get('CONFIRM_MS', '8000'))
MARKER = getattr(unified, 'SENT_ALBUM_MARKER', 'org.wizard.album')


class Engine(fx.FakeEngine):
    def __init__(self): super().__init__(); self.ready = True
    def dms(self): return {'dms': []}
    def invites(self): return {'invites': []}
    def messages(self, *a, **k): return {'messages': []}


tmp = tempfile.mkdtemp(dir=OUT)
os.makedirs(os.path.join(tmp, 'whatsapp'))
open(os.path.join(tmp, 'whatsapp', 'config.yaml'), 'w').write(json.dumps({'matrix': {'message_status_events': True, 'message_error_notices': True}}))
engine = Engine(); engine.data = tmp
port = int(sys.argv[1]) if len(sys.argv) > 1 else 29769
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
now = int(time.time() * 1000)
ana = inbox.store.identity('whatsapp', '!ana', 'Ana Costa')
inbox.rooms['!ana'] = {'network': 'whatsapp', 'kind': 'person', 'label': 'Ana Costa', 'names': {}}
inbox.store.add_message('$a1', ana, '@whatsapp_1', False, 'Send me the trip photos!', now - 600000)
sent, contents, whatsapp = [], {}, []
uploaded = [0]
BOT = '@whatsappbot:messenger.internal'


def fake_upload(data, filename, mime):
    uploaded[0] += 1
    mxc = 'mxc://messenger.internal/photo%d' % uploaded[0]
    # The stand-in homeserver keeps the photo: put it in Messenger's media cache so the tiles draw it.
    cache = str(inbox.root / 'media-cache')
    os.makedirs(cache, exist_ok=True)
    for kind in ['full', 'thumb'] + ['thumb%d' % s for s in (96, 128, 160, 200, 256, 320, 400, 480, 640)]:
        key = hashlib.sha256((mxc + '|' + kind).encode()).hexdigest()
        open(os.path.join(cache, key), 'wb').write(data)
        open(os.path.join(cache, key + '.type'), 'w').write(mime)
    return {'content_uri': mxc}


def bridge(event_id, content):
    try:
        answer = open(os.path.join(OUT, 'answer.txt')).read().strip()
    except OSError:
        answer = 'ok'
    time.sleep(0.6)
    if content.get('url'):
        whatsapp.append(content['url'])  # the only photo mautrix-whatsapp sends for this Matrix message
    group = content.get(MARKER) if isinstance(content.get(MARKER), dict) else {}
    refused = answer.startswith('fail:') and str(group.get('index', 0) + 1) in answer[5:].split(',')
    status = {'m.relates_to': {'rel_type': 'm.reference', 'event_id': event_id}, 'status': 'FAIL' if refused else 'SUCCESS'}
    if refused:
        status['message'] = 'media upload failed'
    inbox.ingest(ana, inbox.rooms['!ana'], {'event_id': '$mss-' + event_id[1:], 'type': 'com.beeper.message_send_status', 'sender': BOT,
                                            'origin_server_ts': int(time.time() * 1000), 'content': status})


def mx(path, method='GET', body=None, timeout=15):
    sent.append([path, method, body])
    if method == 'PUT' and '/send/' in path:
        event_id = '$sent%d' % len(sent)
        contents[event_id] = body
        threading.Thread(target=bridge, args=(event_id, body or {}), daemon=True).start()
        return {'event_id': event_id}
    if '/event/' in path:
        from urllib.parse import unquote
        return {'content': contents.get(unquote(path.rsplit('/event/', 1)[1]), {'msgtype': 'm.text', 'body': ''})}
    return {}


inbox.mx = mx
inbox.matrix_upload = Mock(side_effect=fake_upload)
server.drafts = Drafts(tmp)
token, session = server.auth.create()
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps({'port': port, 'origin': origin, 'cookie': token, 'ana': ana['person_id'], 'data': tmp}))


def loop():
    while True:
        time.sleep(0.5)
        inbox.store.expire_unanswered()  # the box's sync loop does this (issue 541)
        open(os.path.join(OUT, 'sent.json'), 'w').write(json.dumps({'mx': [[str(a[0]), str(a[1])] for a in sent]}))
        open(os.path.join(OUT, 'whatsapp.json'), 'w').write(json.dumps(whatsapp))


threading.Thread(target=loop, daemon=True).start()
print('ready', port, flush=True)
server.serve_forever()
