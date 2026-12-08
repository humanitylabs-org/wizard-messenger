"""Usage: AGENT_STAGE_DIR=<dir> python tests/group_invite_stage.py <port>, then node tests/group_invite_browser.cjs.
Disposable staging for WhatsApp group invites (issue 700): real ViewServer + real UnifiedInbox store, a WhatsApp chat
"Jet" fed through the real ingest path with mautrix-whatsapp v26.10's group invite message (an open one and an expired
one, exactly as the bridge sends them: text + fi.mau.whatsapp.invite). A recorded homeserver answers like the bridge:
`!wa accept` in reply to the invite gets the bot's "Successfully accepted the invite" notice and the group's portal
room arrives in the sync. No homeserver, no provider, no real account. Writes <dir>/state.json."""
import itertools, json, os, sys, tempfile, threading, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR', os.path.join(tempfile.gettempdir(), 'group-invite-stage')); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
from engine import EngineError
from web import ViewServer
from unified import UnifiedInbox
from drafts import Drafts


class Engine(fx.FakeEngine):
    def __init__(self): super().__init__(); self.ready = True
    def dms(self): return {'dms': []}
    def invites(self): return {'invites': []}
    def messages(self, *a, **k): return {'messages': []}


JET, OWNER, BOT = '@whatsapp_lid-777:messenger.internal', '@owner:messenger.internal', '@whatsappbot:messenger.internal'
GROUP_JID = '120363401234567890@g.us'
now = int(time.time() * 1000)
FUTURE, PAST = now // 1000 + 3 * 86400, now // 1000 - 86400


def invite_event(eid, name, expires, ts, caption='Invitation to join my WhatsApp group'):
    stamp = time.strftime('%Y-%m-%d %H:%M:%S +0000 UTC', time.gmtime(expires))
    html = (caption + '<hr/>This invitation to join "%s" expires at %s. Reply to this message with '
            '<code>!wa accept</code> to accept the invite.' % (name, stamp))
    # mautrix's HTMLToText trims, so with no caption the body starts with the rule.
    body = ((caption + '\n\n' if caption else '') + '---\n\nThis invitation to join "%s" expires at %s. Reply to this message with '
            '`!wa accept` to accept the invite.' % (name, stamp))
    return {'event_id': eid, 'type': 'm.room.message', 'sender': JET, 'origin_server_ts': ts,
            'content': {'msgtype': 'm.text', 'body': body, 'format': 'org.matrix.custom.html', 'formatted_body': html,
                        'fi.mau.whatsapp.invite': {'jid': GROUP_JID if eid == '$invite' else '1203639999@g.us', 'code': 'AbCdEf',
                                                   'expiration': str(expires), 'inviter': '777@lid', 'group_name': name}}}


class Homeserver:
    """The bridge as the box sees it: a send of `!wa accept` (a reply to the invite) is answered by the bridge bot."""

    def __init__(self):
        self.events, self.sent, self.n = {}, [], itertools.count(1)
        self.timeline = {}

    def __call__(self, path, method='GET', body=None, timeout=15):
        parts = path.split('/')
        room = parts[2].replace('%21', '!').replace('%3A', ':') if len(parts) > 2 else ''
        if '/send/m.room.message/' in path and method == 'PUT':
            eid = '$sent%d' % next(self.n)
            self.sent.append((room, body))
            page = self.timeline.setdefault(room, [])
            page.insert(0, {'event_id': eid, 'type': 'm.room.message', 'sender': OWNER, 'content': body})
            text = (body or {}).get('body', '')
            if text == '!wa accept':
                reply = (((body or {}).get('m.relates_to') or {}).get('m.in_reply_to') or {}).get('event_id')
                answer = ('Successfully accepted the invite, the portal should be created momentarily' if reply == '$invite'
                          else "That doesn't look like a group invite message.")
                page.insert(0, {'event_id': '$bot%d' % next(self.n), 'type': 'm.room.message', 'sender': BOT,
                                'content': {'msgtype': 'm.notice', 'body': answer}})
                if reply == '$invite':
                    threading.Timer(1.5, new_group).start()
                # The sync brings both lines back to the box, like on a real Wizard.
                threading.Timer(0.8, lambda events=list(page[:2]): [inbox.ingest(jet, meta, dict(e, origin_server_ts=int(time.time() * 1000)))
                                                                    for e in reversed(events)]).start()
            return {'event_id': eid}
        if '/messages' in path and method == 'GET':
            return {'chunk': list(self.timeline.get(room, []))}
        if '/event/' in path and method == 'GET':
            eid = parts[-1].replace('%24', '$')
            if eid in self.events:
                return self.events[eid]
            raise EngineError('not_found', 'no event', 404)
        if '/receipt/' in path or '/read_markers' in path or '/typing/' in path:
            return {}
        raise EngineError('unexpected', path, 500)


tmp = tempfile.mkdtemp(dir=OUT)
engine = Engine(); engine.data = tmp
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18700
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
hs = Homeserver()
inbox.mx = hs
inbox.matrix_token = lambda: 'staged'
server.drafts = Drafts(tmp)

inbox.store.remember_own_names('whatsapp', ['Miguel Ref'])
jet = inbox.store.identity('whatsapp', '!jet', 'Jet')
meta = {'network': 'whatsapp', 'kind': 'person', 'label': 'Jet', 'channel_id': '777@lid', 'names': {JET: 'Jet'}}
with inbox.store.db() as db:
    db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', ('!jet', json.dumps(meta)))
inbox.rooms['!jet'] = meta
t = now - 3600000
inbox.ingest(jet, meta, {'event_id': '$hi', 'type': 'm.room.message', 'sender': JET, 'origin_server_ts': t, 'content': {'msgtype': 'm.text', 'body': 'hey Miguel'}})
old = invite_event('$old', 'Book club', PAST, t + 60000)
new = invite_event('$invite', 'Miguel Ref : 2488088', FUTURE, t + 120000)
bare = invite_event('$bare', 'Climbing', FUTURE, t + 90000, caption='')
for e in (old, bare, new):
    hs.events[e['event_id']] = e
    inbox.ingest(jet, meta, e)


def new_group():
    """The bridge creates the group's portal room; the sync brings it in."""
    group = inbox.store.identity('whatsapp', '!newgroup', 'Miguel Ref : 2488088', 'group')
    gm = {'network': 'whatsapp', 'kind': 'group', 'label': 'Miguel Ref : 2488088', 'channel_id': GROUP_JID, 'names': {JET: 'Jet'}}
    with inbox.store.db() as db:
        db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', ('!newgroup', json.dumps(gm)))
    inbox.rooms['!newgroup'] = gm
    inbox.ingest(group, gm, {'event_id': '$welcome', 'type': 'm.room.message', 'sender': JET, 'origin_server_ts': int(time.time() * 1000),
                             'content': {'msgtype': 'm.text', 'body': 'welcome to the group!'}})
    inbox.store.changed()


token, session = server.auth.create()
state = {'port': port, 'origin': origin, 'cookie': token, 'jet': jet['person_id'], 'data': tmp}
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps(state))
print('ready', flush=True)
server.serve_forever()
