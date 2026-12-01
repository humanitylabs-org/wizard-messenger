"""Usage: [REPO_DIR=<checkout>] python tests/whatsapp_lid_stage.py <outdir>, then node tests/whatsapp_lid_browser.cjs.
Issue 539 stage: the real ConnectorInbox (what boxes run) with a WhatsApp chat whose contact sits under a privacy ID
(ghost @whatsapp_lid-229021078028486) and is named with the masked number "+152****7550", as an older sync left it,
plus a shared group where that contact posted. One real sync pass runs (the title repair included) against a fake
homeserver and a fake mautrix-whatsapp that answers GET resolve_identifier/lid-<id> the way the pinned bridge does
from its own LID map (LOOKED=<name> for a known push name; default: only the number). Writes people.json,
groups.json and threads.json (the box's own answers) to <outdir>. REPO_DIR runs another checkout's code (before)."""
import json, os, sys, tempfile
from unittest.mock import Mock, patch
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.abspath(os.environ.get('REPO_DIR') or ROOT)
sys.path[:0] = [REPO, os.path.join(ROOT, 'tests')]
from unified_setup import setup
from connector_inbox import ConnectorInbox

OUT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else 'whatsapp-lid-stage'); os.makedirs(OUT, exist_ok=True)
SERVER = 'messenger.internal'
LID = 'lid-229021078028486'
PEER, ANN = '@whatsapp_%s:%s' % (LID, SERVER), '@whatsapp_lid-41:' + SERVER
MASKED, NUMBER = '+152****7550', '+15206687550'
LOOKED = os.environ.get('LOOKED') or NUMBER
root = tempfile.mkdtemp(dir=os.environ.get('TMPDIR'))
with patch.dict(os.environ, {'TELEGRAM_API_ID': '', 'TELEGRAM_API_HASH': ''}):
    setup(root)
engine = Mock(); engine.status.return_value = {'state': 'dormant'}
inbox = ConnectorInbox(root, engine)
inbox.store.put('matrix_token', 'staged'); inbox.history_sync = True; inbox.learn_me = lambda: None
inbox.mine = {'@whatsapp_447700900999:' + SERVER}
inbox.store.put('sync_token', 'previous')
for marker in ('meta_members_v4', 'meta_rescan_v4', 'meta_status_channel_v1'):
    inbox.store.put(marker, '1')
name = {'v': MASKED}
DM, GROUP, OTHER = '!josh:' + SERVER, '!hike:' + SERVER, '!maria:' + SERVER


def bridge(kind):
    return {'type': 'm.bridge', 'state_key': 'w', 'sender': '@whatsappbot:' + SERVER,
            'content': {'protocol': {'id': 'whatsapp'}, 'com.beeper.room_type.v2': kind}}


def member(user, display):
    return {'type': 'm.room.member', 'state_key': user, 'content': {'membership': 'join', 'displayname': display}}


def state(room):
    me = member(inbox.owner, 'owner')
    if room == GROUP:
        return [bridge('group'), me, member(PEER, name['v']), member(ANN, 'Ann'), {'type': 'm.room.name', 'state_key': '', 'content': {'name': 'Hiking club'}}]
    if room == OTHER:
        return [bridge('dm'), me, member('@whatsapp_lid-77:' + SERVER, 'Maria Lopez')]
    return [bridge('dm'), me, member(PEER, name['v'])]


def matrix(path, *a, **k):
    if path.startswith('/sync?'):
        return {'next_batch': 'next', 'rooms': {'join': {}}}  # no new message anywhere
    for room in (DM, GROUP, OTHER):
        if path.endswith('/state') and room.split(':')[0][1:] in path:
            return state(room)
    raise AssertionError(path)


calls = []


def bridge_api(network, path, *a, **k):
    calls.append(path)
    if path == '/contacts':
        return {'contacts': []}  # not in the owner's phone book
    if path == '/resolve_identifier/' + LID:
        name['v'] = LOOKED  # mautrix-whatsapp renames its contact as it answers
        return {'id': LID, 'name': LOOKED, 'identifiers': ['tel:' + NUMBER], 'mxid': PEER}
    if path.startswith('/resolve_identifier/'):
        return {'id': path.rsplit('/', 1)[1], 'name': 'Ann', 'mxid': ANN}
    raise AssertionError(path)


DAY = 86400000
with patch.object(inbox, 'mx', side_effect=matrix):
    for i, room in enumerate((DM, GROUP, OTHER)):
        meta = inbox.room_meta(room, {})
        ident = inbox.store.identity('whatsapp', room, meta['label'], meta['kind'])
        base = 1766620800000 - (3 - i) * DAY
        if room == DM:
            inbox.store.add_message('$d1', ident, MASKED, False, 'Are we still on for the 25th?', base)
            inbox.store.add_message('$d2', ident, 'You', True, 'Yes, see you there', base + 60000)
        elif room == GROUP:
            inbox.store.add_message('$g1', ident, MASKED, False, 'Trailhead at 7, bring water', base)
            inbox.store.add_message('$g2', ident, 'Ann', False, 'I will drive', base + 60000)
        else:
            inbox.store.add_message('$o1', ident, 'Maria Lopez', False, 'Thanks for yesterday', base)
with patch.object(inbox, 'mx', side_effect=matrix), patch.object(inbox.connectors, 'request', side_effect=bridge_api):
    inbox.sync()
people, groups = inbox.store.people('person'), inbox.store.people('group')
threads = {p['id']: inbox.store.messages(p['id'], None, 50) for p in people + groups}
for file, data in (('people.json', people), ('groups.json', groups), ('threads.json', threads)):
    open(os.path.join(OUT, file), 'w').write(json.dumps(data, default=str))
print(json.dumps({'titles': [p['display_name'] for p in people + groups], 'bridge_calls': calls}))
inbox.close()
