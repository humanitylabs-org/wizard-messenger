"""Usage: SIGNED_OUT_STAGE_DIR=<dir> python tests/signed_out_login_stage.py <port>, then node tests/signed_out_login_browser.cjs.
Issue 762: WhatsApp chats of an old login that is signed out (provisioning /whoami BAD_CREDENTIALS) next to the
current login's chats. Ana has a room on each login (same portal id, split portals); Ben only on the old login. Real
ViewServer + real UnifiedInbox store; only the private homeserver's HTTP is faked (unified.http). A stand-in bridge
answers each send the way mautrix bridgev2 does: a room of the old login gets FAIL_RETRIABLE "You're not logged into
WhatsApp" (plus the error notice), a room of the current login SUCCESS. Ana's old room holds one message that already
failed that way. Prints 'ready'; state.json has the port, owner cookie and person ids.
"""
import json, os, sys, tempfile, threading, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('SIGNED_OUT_STAGE_DIR') or tempfile.mkdtemp(prefix='signedout762-'); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
import unified
from web import ViewServer
from unified import UnifiedInbox
from drafts import Drafts
try:
    import signed_out_login  # absent before issue 762 (the stage also runs on the old code for the Before picture)
except ImportError:
    signed_out_login = None

OWNER = '@owner:messenger.internal'
BOT = '@whatsappbot:messenger.internal'
OLD, NEW = '15550000', '15559999'
ROOMS = {'!ana_old': ('Ana Lima', '111@lid', OLD), '!ana_new': ('Ana Lima', '111@lid', NEW), '!ben_old': ('Ben Ortiz', '222@lid', OLD)}
NOT_LOGGED_IN = "You're not logged into WhatsApp. Relogin to continue using the bridge."
sent, contents, idents = [], {}, {}


def state(room):
    name, portal, receiver = ROOMS[room]
    peer = '@whatsapp_lid-%s:messenger.internal' % portal.split('@')[0]
    return [{'type': 'm.bridge', 'state_key': 'x', 'sender': BOT,
             'content': {'protocol': {'id': 'whatsapp'}, 'com.beeper.room_type': 'dm',
                         'channel': {'id': portal, 'displayname': name, 'fi.mau.receiver': receiver}}},
            {'type': 'm.room.member', 'state_key': peer, 'content': {'membership': 'join', 'displayname': name}},
            {'type': 'm.room.member', 'state_key': OWNER, 'content': {'membership': 'join'}}]


def answer(room, event_id):
    time.sleep(0.8)
    ident, stamp = idents[room], int(time.time() * 1000)
    meta = inbox.rooms.get(room) or {}
    ok = ROOMS[room][2] == NEW
    content = {'m.relates_to': {'rel_type': 'm.reference', 'event_id': event_id}, 'status': 'SUCCESS' if ok else 'FAIL_RETRIABLE'}
    if not ok:
        content.update(reason='m.event_not_handled', message=NOT_LOGGED_IN)
    with inbox.lock:
        inbox.ingest(ident, meta, {'event_id': '$mss-' + event_id[1:], 'type': unified.SEND_STATUS, 'sender': BOT, 'origin_server_ts': stamp, 'content': content})
        if not ok:
            inbox.ingest(ident, meta, {'event_id': '$notice-' + event_id[1:], 'type': 'm.room.message', 'sender': BOT, 'origin_server_ts': stamp,
                                       'content': {'msgtype': 'm.notice', 'body': '\u26a0\ufe0f Your message was not bridged: not logged in',
                                                   'm.relates_to': {'m.in_reply_to': {'event_id': event_id}}}})


def fake_http(base, path, method='GET', body=None, token='', timeout=15):
    room = next((r for r in ROOMS if '/rooms/' + r.replace('!', '%21') in path or '/rooms/' + r + '/' in path), None)
    if method == 'PUT' and '/send/' in path:
        event_id = '$sent%d' % (len(sent) + 1)
        sent.append({'room': room, 'body': body})
        contents[event_id] = body
        threading.Thread(target=answer, args=(room, event_id), daemon=True).start()
        return {'event_id': event_id}
    if room and path.endswith('/state'):
        return state(room)
    if '/event/' in path:
        from urllib.parse import unquote
        return {'content': contents.get(unquote(path.rsplit('/event/', 1)[1]).split('?')[0], {'msgtype': 'm.text', 'body': ''})}
    return {}


unified.http = fake_http
tmp = tempfile.mkdtemp(dir=OUT)
os.makedirs(os.path.join(tmp, 'whatsapp'))
open(os.path.join(tmp, 'whatsapp', 'config.yaml'), 'w').write(json.dumps({'matrix': {'message_status_events': True, 'message_error_notices': True}}))
engine = fx.FakeEngine(); engine.data = tmp; engine.ready = True
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18762
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
inbox.owner = OWNER
inbox.matrix_token = lambda: 'staged'
now = int(time.time() * 1000)
for room, (name, portal, receiver) in ROOMS.items():
    meta = inbox.room_meta(room, {'state': {'events': state(room)}})
    idents[room] = inbox.store.identity('whatsapp', room, meta['label'], meta['kind'])
    peer = '@whatsapp_lid-%s:messenger.internal' % portal.split('@')[0]
    inbox.store.add_message('$in' + room[1:], idents[room], peer, False, 'Hi from ' + name + (' (old number)' if receiver == OLD else ''), now - 900000 + len(sent))
# One message that already failed in Ana's old room (what the owner saw before the fix).
failed = '$failed1'
contents[failed] = {'msgtype': 'm.text', 'body': 'Photos from Sunday'}
inbox.store.add_message(failed, idents['!ana_old'], OWNER, True, 'Photos from Sunday', now - 600000, client_id='client-762-failed')
inbox.store.send_answer(idents['!ana_old']['id'], failed, False, 'WhatsApp did not accept it')
if signed_out_login:  # what learn_me() keeps from the bridge's /whoami (old login BAD_CREDENTIALS, new one CONNECTED)
    signed_out_login.remember(inbox.store, {'whatsapp': [OLD]})
    signed_out_login.hide(inbox)  # the box's sync loop does this
server.drafts = Drafts(tmp)
token, _ = server.auth.create()
info = {'port': port, 'origin': origin, 'cookie': token, 'data': tmp,
        'ana': inbox.store.identity('whatsapp', '!ana_new', 'Ana Lima')['person_id'],
        'ana_old': inbox.store.identity('whatsapp', '!ana_old', 'Ana Lima')['person_id'],
        'ben': inbox.store.identity('whatsapp', '!ben_old', 'Ben Ortiz')['person_id'], 'failed': failed}
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps(info))
threading.Thread(target=lambda: [time.sleep(0.4) or open(os.path.join(OUT, 'sent.json'), 'w').write(json.dumps(sent)) for _ in iter(int, 1)], daemon=True).start()
print('ready', OUT, flush=True)
server.serve_forever()
