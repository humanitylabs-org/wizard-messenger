"""Usage: AGENT_STAGE_DIR=<dir> python tests/send_delivery_stage.py <port>, then node tests/send_delivery_browser.cjs.
Issue 541: a real ViewServer + real UnifiedInbox store with one Instagram chat whose bridge is set to answer sends
(message_status_events on, as the box's init writes it). Every Matrix send is recorded; a stand-in bridge answers it
the way mautrix bridgev2 does: <dir>/answer.txt says how (ok = SUCCESS send status, fail = FAIL send status plus
the error notice that replies to the message, none = no answer at all, the default). CONFIRM_MS shortens the wait
(default 4000 ms here; 60 s on a box). A thread stands in for the box's sync loop, which expires unanswered sends."""
import json, os, sys, tempfile, threading, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR') or tempfile.mkdtemp(); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
import unified
from web import ViewServer
from unified import UnifiedInbox
from drafts import Drafts

unified.CONFIRM_TEXT_MS = unified.CONFIRM_MEDIA_MS = int(os.environ.get('CONFIRM_MS', '4000'))


class Engine(fx.FakeEngine):
    def __init__(self): super().__init__(); self.ready = True
    def dms(self): return {'dms': []}
    def invites(self): return {'invites': []}
    def messages(self, *a, **k): return {'messages': []}


tmp = tempfile.mkdtemp(dir=OUT)
os.makedirs(os.path.join(tmp, 'instagram'))
open(os.path.join(tmp, 'instagram', 'config.yaml'), 'w').write(json.dumps({'matrix': {'message_status_events': True, 'message_error_notices': True}}))
engine = Engine(); engine.data = tmp
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18541
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
now = int(time.time() * 1000)
emma = inbox.store.identity('instagram', '!emma', 'Emma Stone')
inbox.rooms['!emma'] = {'network': 'instagram', 'kind': 'person', 'label': 'Emma Stone', 'names': {}}
inbox.store.add_message('$e1', emma, '@instagram_1', False, 'yoyo how about we meet in emsphere?', now - 600000)
sent, contents = [], {}
BOT = '@instagrambot:messenger.internal'


def bridge(event_id):
    try:
        answer = open(os.path.join(OUT, 'answer.txt')).read().strip()
    except OSError:
        answer = 'none'
    time.sleep(1)
    stamp = int(time.time() * 1000)
    if answer == 'ok':
        inbox.ingest(emma, inbox.rooms['!emma'], {'event_id': '$mss-' + event_id[1:], 'type': 'com.beeper.message_send_status', 'sender': BOT,
                                                 'origin_server_ts': stamp, 'content': {'m.relates_to': {'rel_type': 'm.reference', 'event_id': event_id}, 'status': 'SUCCESS'}})
    elif answer == 'fail':
        inbox.ingest(emma, inbox.rooms['!emma'], {'event_id': '$mss-' + event_id[1:], 'type': 'com.beeper.message_send_status', 'sender': BOT, 'origin_server_ts': stamp,
                                                 'content': {'m.relates_to': {'rel_type': 'm.reference', 'event_id': event_id}, 'status': 'FAIL', 'message': 'meta error 1357031'}})
        inbox.ingest(emma, inbox.rooms['!emma'], {'event_id': '$notice-' + event_id[1:], 'type': 'm.room.message', 'sender': BOT, 'origin_server_ts': stamp,
                                                 'content': {'msgtype': 'm.notice', 'body': '\u26a0\ufe0f Your message was not bridged: meta error 1357031',
                                                             'm.relates_to': {'m.in_reply_to': {'event_id': event_id}}}})


def mx(path, method='GET', body=None, timeout=15):
    sent.append([path, method, body])
    if method == 'PUT' and '/send/' in path:
        event_id = '$sent%d' % len(sent)
        contents[event_id] = body
        threading.Thread(target=bridge, args=(event_id,), daemon=True).start()
        return {'event_id': event_id}
    if '/event/' in path:
        from urllib.parse import unquote
        return {'content': contents.get(unquote(path.rsplit('/event/', 1)[1]), {'msgtype': 'm.text', 'body': ''})}
    return {}


inbox.mx = mx
server.drafts = Drafts(tmp)
token, session = server.auth.create()
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps({'port': port, 'origin': origin, 'cookie': token, 'emma': emma['person_id'], 'data': tmp}))


def loop():
    while True:
        time.sleep(0.5)
        expire = getattr(inbox.store, 'expire_unanswered', None)  # the box's sync loop does this (issue 541)
        if expire:
            expire()
        open(os.path.join(OUT, 'sent.json'), 'w').write(json.dumps({'mx': [[str(a[0]), str(a[1])] for a in sent]}))


threading.Thread(target=loop, daemon=True).start()
print('ready', port, flush=True)
server.serve_forever()
