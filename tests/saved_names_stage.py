"""Usage: [REPO_DIR=<checkout>] python tests/saved_names_stage.py <outdir>, then node tests/saved_names_browser.cjs.
Issue 763 stage: the real ConnectorInbox (what boxes run) on a box updated from a version whose WhatsApp chats were
named by the bridge's old rule: numbers, push names and, for a contact merged with a LINE chat, the LINE name. A fake
mautrix-whatsapp names each contact with the displayname_template in <repo>/plumbing/whatsapp-template.json (the
`{{or .A .B ...}}` fields, first non-empty, like Go's template), from a contact store like the owner's: chats under
privacy ids, saved names known through the LID map. It renames its contacts (and their chats) only when asked
`sync contacts` in its management room, like the pinned bridge, and lists saved contacts on GET /contacts. Real sync
passes run, as after an update. Writes people.json, groups.json, threads.json and agent_chats.json (the box's own
answers) to <outdir>. REPO_DIR runs another checkout's code and template (before)."""
import json, os, re, sys, tempfile, time
from urllib.parse import quote
from unittest.mock import Mock, patch
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.abspath(os.environ.get('REPO_DIR') or ROOT)
sys.path[:0] = [REPO, os.path.join(ROOT, 'tests')]
from unified_setup import setup
from connector_inbox import ConnectorInbox
from engine import EngineError
import agent_tools

OUT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else 'saved-names-stage'); os.makedirs(OUT, exist_ok=True)
SERVER = 'messenger.internal'
MGMT = '!mgmt-wa:' + SERVER
TEMPLATE = json.load(open(os.path.join(REPO, 'plumbing', 'whatsapp-template.json')))['network']['displayname_template']
FIELDS = re.fullmatch(r'\{\{or ((?:\.\w+ )+)"Unknown user"\}\}(?: \(WA\))?', TEMPLATE).group(1).split()
# The bridge's contact store: (room, lid, saved address-book name, push name, phone).
CONTACTS = [
    ('ana', 101, 'Ana Lopez', '', '+15555550101'),
    ('bo', 102, 'Bo Martins', 'bo 🌸', '+15555550102'),
    ('cy', 103, 'Cy Okafor', '', '+15555550103'),
    ('dan', 104, '', 'Dan the man', '+15555550104'),
    ('eve', 105, '', '', '+15555550105'),
    ('fay', 106, 'Fay Silva', '', '+15555550106'),
]
renamed = {'done': False}


def ghost_name(saved, push, phone, rule):
    values = {'.FullName': saved, '.PushName': push, '.Phone': phone}
    return next((values.get(f) for f in rule if values.get(f)), 'Unknown user')


OLD_RULE = ['.BusinessName', '.PushName', '.Phone']  # what the bridge ran before this version
names = {c[0]: ghost_name(c[2], c[3], c[4], OLD_RULE) for c in CONTACTS}
room_id = lambda key: '!%s:%s' % (key, SERVER)
ghost = lambda lid: '@whatsapp_lid-%d:%s' % (lid, SERVER)
root = tempfile.mkdtemp(dir=os.environ.get('TMPDIR'))
with patch.dict(os.environ, {'TELEGRAM_API_ID': '', 'TELEGRAM_API_HASH': ''}):
    setup(root)
engine = Mock(); engine.status.return_value = {'state': 'dormant'}
inbox = ConnectorInbox(root, engine, sender=Mock())
inbox.store.put('matrix_token', 'staged'); inbox.history_sync = True
inbox.store.put('sync_token', 'previous')
for marker in ('meta_members_v4', 'meta_rescan_v4', 'meta_status_channel_v1'):
    inbox.store.put(marker, '1')


def bridge(kind, network='whatsapp'):
    return {'type': 'm.bridge', 'state_key': 'w', 'sender': '@%sbot:%s' % (network, SERVER),
            'content': {'protocol': {'id': network}, 'com.beeper.room_type.v2': kind}}


def member(user, display):
    return {'type': 'm.room.member', 'state_key': user, 'content': {'membership': 'join', 'displayname': display}}


def state(room):
    me = member(inbox.owner, 'owner')
    if room == room_id('line-cy'):
        return [bridge('dm', 'line'), me, member('@line_u77:' + SERVER, '✨Cy✨ 🌙'), {'type': 'm.room.name', 'state_key': '', 'content': {'name': '✨Cy✨ 🌙'}}]
    key, lid = next((c[0], c[1]) for c in CONTACTS if room_id(c[0]) == room)
    return [bridge('dm'), me, member(ghost(lid), names[key]), {'type': 'm.room.name', 'state_key': '', 'content': {'name': names[key]}}]


pending = []


def matrix(path, method='GET', body=None, **k):
    if path.startswith('/sync?'):
        join = {room: {'timeline': {'events': events}} for room, events in pending}
        pending.clear()
        return {'next_batch': 'next', 'rooms': {'join': join}}
    if '/send/m.room.message/' in path and MGMT.split(':')[0][1:] in path:
        if body and body.get('body') == 'sync contacts':
            # The bridge renames every contact with its template; a DM's name follows its contact (private_chat_portal_meta).
            rule = FIELDS
            for key, lid, saved, push, phone in CONTACTS:
                new = ghost_name(saved, push, phone, rule)
                if new != names[key]:
                    names[key] = new
                    pending.append((room_id(key), [dict(member(ghost(lid), new), event_id='$m' + key, sender=ghost(lid)),
                                                   {'type': 'm.room.name', 'state_key': '', 'event_id': '$n' + key, 'sender': '@whatsappbot:' + SERVER,
                                                    'content': {'name': new}}]))
            renamed['done'] = True
        return {'event_id': '$cmd'}
    if path.endswith('/state'):
        for room in [room_id(c[0]) for c in CONTACTS] + [room_id('line-cy')]:
            if '/rooms/' + quote(room, safe='') + '/' in path:
                return state(room)
    if '/messages' in path or '/context/' in path:
        return {'chunk': [], 'end': None}
    raise AssertionError(path)


calls = []


def bridge_api(network, path, *a, **k):
    calls.append((network, path))
    if network != 'whatsapp':
        raise EngineError('not_configured', 'off', 409)
    if path == '/whoami':
        return {'logins': [{'id': '15555550100', 'name': 'Owner'}], 'management_room': MGMT}
    if path == '/contacts':
        # Only address-book contacts; the name is the bridge's current name for its ghost.
        return {'contacts': [{'id': 'lid-%d' % lid, 'name': names[key], 'mxid': ghost(lid), 'dm_room_mxid': room_id(key),
                              'identifiers': ['tel:' + phone]} for key, lid, saved, push, phone in CONTACTS if saved]}
    if path.startswith('/resolve_identifier/'):
        lid = int(path.rsplit('-', 1)[1])
        key, saved, push, phone = next((c[0], c[2], c[3], c[4]) for c in CONTACTS if c[1] == lid)
        return {'id': 'lid-%d' % lid, 'name': names[key], 'identifiers': ['tel:' + phone], 'mxid': ghost(lid)}
    raise AssertionError(path)


DAY = 86400000
# The box as the older version left it: chats titled by the old rule, Cy merged into its LINE chat, Fay renamed by hand.
with patch.object(inbox, 'mx', side_effect=matrix):
    idents = {}
    for i, key in enumerate([c[0] for c in CONTACTS] + ['line-cy']):
        meta = inbox.room_meta(room_id(key), {})
        idents[key] = ident = inbox.store.identity(meta['network'], room_id(key), meta['label'], meta['kind'])
        base = 1766620800000 - (7 - i) * DAY
        sender = meta['label']
        inbox.store.add_message('$%s1' % key, ident, sender, False, 'Message from %s' % key.split('-')[-1].title(), base)
    line = inbox.store.person(idents['line-cy']['person_id'])
    inbox.store.merge(line['id'], idents['cy']['person_id'])
    with inbox.store.db() as db:
        db.execute("UPDATE person SET display_name='Mum', name_locked=1 WHERE id=?", (idents['fay']['person_id'],))
clock = {'t': time.time()}
with patch.object(inbox, 'mx', side_effect=matrix), patch.object(inbox.connectors, 'request', side_effect=bridge_api), \
        patch.object(inbox.connectors, 'config', side_effect=lambda n: ('http://%s:1' % n, 's') if n == 'whatsapp' else (_ for _ in ()).throw(EngineError('not_configured', 'off', 409))), \
        patch('connector_inbox.time.time', side_effect=lambda: clock['t']):
    for step in range(3):  # the first pass after the update, the next one, then one 15 minutes later
        inbox.sync()
        clock['t'] += 16 * 60
people, groups = inbox.store.people('person'), inbox.store.people('group')
threads = {p['id']: inbox.store.messages(p['id'], None, 50) for p in people + groups}
chats = [agent_tools._chat(p)['title'] for p in inbox.store.people('person', chats=False)]
for file, data in (('people.json', people), ('groups.json', groups), ('threads.json', threads), ('agent_chats.json', chats)):
    open(os.path.join(OUT, file), 'w').write(json.dumps(data, default=str))
print(json.dumps({'template': TEMPLATE, 'bridge_renamed': renamed['done'], 'titles': sorted(p['display_name'] for p in people),
                  'agent_titles': sorted(chats), 'bridge_calls': sorted(set(p for _, p in calls))}, ensure_ascii=False))
inbox.close()
