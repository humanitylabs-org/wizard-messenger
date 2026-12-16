"""Usage: AGENT_STAGE_DIR=<dir> python tests/wizard_sender_stage.py <port>
Issue 839 staging: the real ViewServer and UnifiedInbox with SYNTHETIC chats. Two Wizard-to-Wizard chats come in
through the real Marmot mirror (UnifiedInbox.marmot, a stand-in engine whose authors are 64-hex public keys as the
real engine gives them): 'Ana Wizard' alone, and 'Ben Wizard' merged with his WhatsApp chat (two senders, so the
thread draws sender lines and faces). No homeserver, relay or real account. Writes <dir>/state.json.
"""
import json, os, sys, tempfile, time
from unittest.mock import Mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR') or sys.exit('AGENT_STAGE_DIR required'); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
from web import ViewServer
from unified import UnifiedInbox
from drafts import Drafts

NOW = time.time()
ANA, BEN = 'a1' * 32, 'b2' * 32
DMS = [{'group_id': 'aa' * 32, 'name': '', 'members': [{'member_id': ANA, 'npub': '', 'display_name': 'Ana Wizard'}, {'member_id': fx.KEY}]},
       {'group_id': 'bb' * 32, 'name': '', 'members': [{'member_id': BEN, 'npub': '', 'display_name': 'Ben Wizard'}, {'member_id': fx.KEY}]}]
LINES = {'aa' * 32: (ANA, ['Hi from my Wizard', 'Did my message arrive?']), 'bb' * 32: (BEN, ['Now writing on Wizard', 'Much nicer here'])}


class Engine(fx.FakeEngine):
    def __init__(self): super().__init__(); self.ready = True
    def dms(self): return {'dms': DMS}
    def invites(self): return {'invites': []}
    def messages(self, group, limit=100, **k):
        author, lines = LINES.get(group, ('', []))
        return {'messages': [{'message_id': ('%02x' % (i + 1)) * 32 if group == 'aa' * 32 else ('%02x' % (i + 0x40)) * 32, 'group_id': group,
                              'author': author, 'author_name': '', 'direction': 'received', 'text': t, 'created_at': NOW - 120 + i * 10,
                              'attachments': []} for i, t in enumerate(lines)]}


tmp = tempfile.mkdtemp(dir=OUT)
engine = Engine(); engine.data = tmp
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18839
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
inbox.mx = Mock(return_value={'event_id': '$sent'})
inbox.matrix_token = lambda: 'staged'
server.drafts = Drafts(tmp)
inbox.marmot()  # the real Wizard-to-Wizard mirror
now = int(NOW * 1000)
wa = inbox.store.identity('whatsapp', '!wa-ben', 'Ben (WhatsApp)', 'person')
meta = {'network': 'whatsapp', 'kind': 'person', 'label': 'Ben (WhatsApp)', 'names': {'@whatsapp_155501:messenger.internal': 'Ben'}}
with inbox.store.db() as db:
    db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', ('!wa-ben', json.dumps(meta)))
inbox.rooms['!wa-ben'] = meta
inbox.ingest(wa, meta, {'event_id': '$wa-ben-1', 'type': 'm.room.message', 'origin_server_ts': now - 600000,
                        'sender': '@whatsapp_155501:messenger.internal', 'content': {'msgtype': 'm.text', 'body': 'Old WhatsApp hello'}})
ben = inbox.store.identity('messenger', 'bb' * 32, 'Ben Wizard')
inbox.store.merge(ben['person_id'], wa['person_id'])
ana = inbox.store.identity('messenger', 'aa' * 32, 'Ana Wizard')
token, session = server.auth.create()
state = {'port': port, 'origin': origin, 'cookie': token, 'data': tmp, 'ana': ana['person_id'], 'ben': ben['person_id'], 'keys': [ANA, BEN]}
with open(os.path.join(OUT, 'state.json'), 'w') as f: f.write(json.dumps(state))
print('ready', flush=True)
server.serve_forever()
