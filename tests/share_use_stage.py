"""Usage: AGENT_STAGE_DIR=<dir> python tests/share_use_stage.py <port>, then node tests/share_use_browser.cjs.
Issue 990: a real ViewServer + real UnifiedInbox store with
- Bob (a Wizard chat), Ana (WhatsApp) and Ben (Telegram), whom the owner forwarded to three times each (the real forward
  route, switch forward-to-chat on),
- ten busy groups and twelve other people, whose newest messages are later than those forwards.
Every Matrix and Wizard chat send is written to <dir>/sent.json. POST /api/agent-send is live on this server."""
import itertools, json, os, sys, tempfile, threading, time
ROOT = os.environ.get('SOURCE_DIR') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR') or tempfile.mkdtemp(); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
from web import ViewServer
from unified import UnifiedInbox
from drafts import Drafts

GROUP = 'c' * 64
sent = {'matrix': [], 'wizard': []}
ids = itertools.count(1)


class Engine(fx.FakeEngine):
    def __init__(self): super().__init__(); self.ready = True
    def identity(self): return {'identity': {'account_id': fx.KEY, 'npub': '', 'display_name': 'James'}}
    def dms(self): return {'dms': []}
    def invites(self): return {'invites': []}
    def messages(self, *a, **k): return {'messages': []}
    def send(self, group, payload):
        sent['wizard'].append({'group': group, 'text': payload['text']})
        return {'message_ids': ['%064x' % (next(ids) + 0xe00)], 'published': True}


def mx(path, method='GET', body=None, timeout=15):
    if method == 'PUT' and '/send/' in path:
        sent['matrix'].append({'path': path, 'text': (body or {}).get('body')})
        return {'event_id': '$sent%d' % next(ids)}
    return {}


tmp = tempfile.mkdtemp(dir=OUT)
engine = Engine(); engine.data = tmp
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18990
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, ['http://127.0.0.1:%d' % port])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox; server.drafts = Drafts(tmp)
inbox.mx = mx
store, now = inbox.store, int(time.time() * 1000)
people = {name: store.identity(net, address, name) for name, net, address in
          (('Bob Stone', 'messenger', GROUP), ('Ana Lima', 'whatsapp', '!ana'), ('Ben Okoro', 'telegram', '!ben'))}
others = [store.identity('telegram', '!other%d' % n, 'Other Person %d' % n) for n in range(1, 13)]
groups = [store.identity('telegram', '!busy%d' % n, 'Busy group %d' % n, kind='group') for n in range(1, 11)]
for who in others:
    store.add_message('$hi' + who['address'], who, '@x', False, 'Hello', now - 7200000)
inbox.switches.set('forward-to-chat', True)
source = '$hi' + others[0]['address']
for n in range(3):
    inbox.dispatch('POST', '/api/unified/forward', {'items': [{'ids': [source]}], 'targets': [p['person_id'] for p in people.values()],
                                                    'note': '', 'client_id': 'stage990-forward-%d' % n})
sent['matrix'].clear(); sent['wizard'].clear()
later = int(time.time() * 1000)
for n, who in enumerate(groups):
    store.add_message('$busy%d' % n, who, '@x', False, 'Anyone in?', later + 1000 + n)
token, session = server.auth.create()
with open(os.path.join(OUT, 'state.json'), 'w') as f:
    json.dump({'port': port, 'cookie': token, 'csrf': session['csrf'], 'data': tmp,
               'people': {name: p['person_id'] for name, p in people.items()}}, f)


def loop():
    while True:
        time.sleep(0.3)
        with open(os.path.join(OUT, 'sent.part'), 'w') as f:
            json.dump(sent, f)
        os.replace(os.path.join(OUT, 'sent.part'), os.path.join(OUT, 'sent.json'))


threading.Thread(target=loop, daemon=True).start()
print('ready', port, flush=True)
server.serve_forever()
