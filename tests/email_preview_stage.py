"""Usage: AGENT_STAGE_DIR=<dir> python tests/email_preview_stage.py <port>, then node tests/email_preview_browser.cjs.
Disposable staging for issue 801 (an e-mail address in a Slack message got the e-mail domain's website card and a
false "edited"): real ViewServer + real UnifiedInbox store, one Slack chat fed through the real ingest path with what
mautrix-slack sends when Slack unfurls a link: the message, then an m.replace with the same words plus
com.beeper.linkpreviews. No homeserver, no bridge. Writes <dir>/state.json."""
import json, os, sys, tempfile, time
from unittest.mock import Mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR') or tempfile.mkdtemp(prefix='email-preview-stage-'); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
from web import ViewServer
from unified import UnifiedInbox


class Engine(fx.FakeEngine):
    def __init__(self): super().__init__(); self.ready = True
    def dms(self): return {'dms': []}
    def invites(self): return {'invites': []}
    def messages(self, *a, **k): return {'messages': []}


tmp = tempfile.mkdtemp(dir=OUT)
engine = Engine(); engine.data = tmp
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18801
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
inbox.mx = Mock(return_value={'event_id': '$sent'})
inbox.matrix_token = lambda: 'staged'

KEN = '@slack_ken:messenger.internal'
dev = inbox.store.identity('slack', '!dev', 'development', 'group')
meta = {'network': 'slack', 'kind': 'group', 'label': 'development', 'names': {KEN: 'Ken'}}
with inbox.store.db() as db:
    db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', ('!dev', json.dumps(meta)))
inbox.rooms['!dev'] = meta
t = [int(time.time() * 1000) - 3600000]
def put(eid, content):
    t[0] += 60000
    inbox.ingest(dev, meta, {'event_id': eid, 'type': 'm.room.message', 'sender': KEN, 'origin_server_ts': t[0], 'content': content})
CARD = {'matched_url': 'https://aiwizards.com', 'og:title': 'AI Wizards', 'og:description': 'Your own AI Wizard, on your own box.', 'og:site_name': 'AI Wizards'}
def unfurl(eid, target, body, card=None, new_body=None):
    new = {'msgtype': 'm.text', 'body': new_body or body}
    if card:
        new['com.beeper.linkpreviews'] = [card]
    put(eid, {'msgtype': 'm.text', 'body': '* ' + (new_body or body), 'm.new_content': new, 'm.relates_to': {'rel_type': 'm.replace', 'event_id': target}})

put('$mail', {'msgtype': 'm.text', 'body': 'someone@aiwizards.com'})
unfurl('$mail-unfurl', '$mail', 'someone@aiwizards.com', CARD)
put('$link', {'msgtype': 'm.text', 'body': 'the site is https://aiwizards.com, mail someone@aiwizards.com'})
unfurl('$link-unfurl', '$link', 'the site is https://aiwizards.com, mail someone@aiwizards.com', CARD)
put('$typo', {'msgtype': 'm.text', 'body': 'see you tmorrow'})
unfurl('$typo-fix', '$typo', 'see you tmorrow', None, 'see you tomorrow')
token, session = server.auth.create()
state = {'port': port, 'origin': origin, 'cookie': token, 'chat': dev['person_id']}
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps(state))
print('ready', flush=True)
server.serve_forever()
