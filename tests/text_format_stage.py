"""Usage: AGENT_STAGE_DIR=<dir> python tests/text_format_stage.py <port>, then node tests/text_format_browser.cjs.
Disposable staging for issue 946 (Telegram italics, bold and other formatting showed as plain text): the real ViewServer
and UnifiedInbox store with SYNTHETIC Telegram and WhatsApp chats fed through the real ingest path. The Telegram
events are what mautrix-telegram's telegramfmt writes: the plain body exactly as typed (no markers) and the styling only
in formatted_body. No homeserver, bridge or real account. Writes <dir>/state.json."""
import itertools, json, os, sys, tempfile, time
from unittest.mock import Mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR') or sys.exit('AGENT_STAGE_DIR required'); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
from web import ViewServer
from unified import UnifiedInbox
from drafts import Drafts


class Engine(fx.FakeEngine):
    def __init__(self): super().__init__(); self.ready = True
    def dms(self): return {'dms': []}
    def invites(self): return {'invites': []}
    def messages(self, *a, **k): return {'messages': []}


PEER = '@telegram_946:messenger.internal'
# (body, formatted_body): the issue's own message last, so the chat list shows it.
TELEGRAM = [
    ('Quote of the day:\nStay hungry, stay foolish.\nprint("hi")',
     'Quote of the day:<br/><blockquote>Stay hungry, stay foolish.</blockquote><br/><pre><code class="language-python">print(&quot;hi&quot;)</code></pre>'),
    ('Hi Miguel, see the docs and https://aiwizards.com/mac',
     'Hi <a href="https://matrix.to/#/' + PEER + '">Miguel</a>, see <u>the <a href="https://aiwizards.com/docs">docs</a></u> and https://aiwizards.com/mac'),
    ('This is italic, bold, gone, secret and run me now',
     'This is <em>italic</em>, <strong>bold</strong>, <del>gone</del>, <span data-mx-spoiler>secret</span> and <code>run me</code> now'),
]
EDITED = ('Plan for today', 'Plan for <em>today</em>')

tmp = tempfile.mkdtemp(dir=OUT)
engine = Engine(); engine.data = tmp
port = int(sys.argv[1]) if len(sys.argv) > 1 else 29946
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
_sent = itertools.count(1)
inbox.mx = Mock(side_effect=lambda *a, **k: {'event_id': '$sent%d' % next(_sent)})
inbox.matrix_token = lambda: 'staged'
server.drafts = Drafts(tmp)
now = int(time.time() * 1000)


def chat(network, room, peer, name, events):
    ident = inbox.store.identity(network, room, name, 'person')
    meta = {'network': network, 'kind': 'person', 'label': name, 'names': {peer: name}}
    with inbox.store.db() as db:
        db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', (room, json.dumps(meta)))
    inbox.rooms[room] = meta
    for i, content in enumerate(events):
        inbox.ingest(ident, meta, {'event_id': '$%s-%d' % (network, i), 'type': 'm.room.message', 'sender': peer,
                                   'origin_server_ts': now - (len(events) - i) * 60000, 'content': content})


html = lambda body, fmt: {'msgtype': 'm.text', 'body': body, 'format': 'org.matrix.custom.html', 'formatted_body': fmt}
edit = html('* ' + EDITED[0], '* ' + EDITED[1])
edit.update({'m.new_content': html(*EDITED), 'm.relates_to': {'rel_type': 'm.replace', 'event_id': '$telegram-0'}})
chat('telegram', '!tg-miguel', PEER, 'Miguel',
     [html('Plan for tonight', 'Plan for <em>tonight</em>'), edit] + [html(b, f) for b, f in TELEGRAM])
# WhatsApp keeps its markers in the plain body (and also sends formatted_body): those must still render.
chat('whatsapp', '!wa-jan', '@whatsapp_946:messenger.internal', 'Jan',
     [html('An *important* _note_ and ~old~', 'An <strong>important</strong> <em>note</em> and <del>old</del>')])
token, session = server.auth.create()
with open(os.path.join(OUT, 'state.json'), 'w') as f:
    f.write(json.dumps({'port': port, 'origin': origin, 'cookie': token}))
print('ready', flush=True)
server.serve_forever()
