"""Usage: AGENT_STAGE_DIR=<dir> python tests/search_stage.py <port>
Disposable staging for issue 979 (search inside a chat, filters, shared media): the real ViewServer and UnifiedInbox store
with SYNTHETIC chats fed through the real ingest path. A 700-message Telegram chat ("pelican" three times, far apart), a
WhatsApp group with members, a merged Signal + WhatsApp person, a LINE chat in Thai, a Wizard chat, and photos, videos, files,
links and voice notes. PERF=100000 adds that many more messages in 40 chats. No homeserver, provider or real account.
Writes <dir>/state.json."""
import itertools, json, os, random, sys, tempfile, time
from datetime import datetime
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


tmp = tempfile.mkdtemp(dir=OUT)
engine = Engine(); engine.data = tmp
port = int(sys.argv[1]) if len(sys.argv) > 1 else 19790
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
_ids = itertools.count(1)
inbox.mx = Mock(side_effect=lambda *a, **k: {'event_id': '$sent%d' % next(_ids)})
inbox.matrix_token = lambda: 'staged'
server.drafts = Drafts(tmp)
OWNER, now = inbox.owner, int(time.time() * 1000)
MIN, DAY = 60000, 86400000
chats = {}


def chat(network, room, label, names, kind='person'):
    ident = inbox.store.identity(network, room, label, kind)
    meta = {'network': network, 'kind': kind, 'label': label, 'names': names, 'joined': list(names)}
    with inbox.store.db() as db:
        db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', (room, json.dumps(meta)))
    inbox.rooms[room] = meta
    chats[room] = (ident, meta)
    return ident


def say(room, sender, content, stamp):
    ident, meta = chats[room]
    if isinstance(content, str):
        content = {'msgtype': 'm.text', 'body': content}
    event = {'event_id': '$%s-%d' % (room.strip('!'), next(_ids)), 'type': 'm.room.message', 'origin_server_ts': stamp, 'sender': sender or OWNER, 'content': content}
    inbox.ingest(ident, meta, event)
    return event['event_id']


def media(kind, name, mime, caption='', **more):
    info = {'mimetype': mime, 'size': 245760, 'w': 800, 'h': 600, 'duration': 14000}
    return {'msgtype': kind, 'url': 'mxc://messenger.internal/' + name.replace('.', ''), 'filename': name, 'body': caption or name, 'info': info, **more}


VOICE = {'org.matrix.msc3245.voice': {}, 'org.matrix.msc1767.audio': {'duration': 14000, 'waveform': [random.randrange(1024) for _ in range(40)]}}
MINA = '@telegram_7:messenger.internal'
chat('telegram', '!mina', 'Mina (Telegram)', {MINA: 'Mina'})
LINES = ['See you there', 'Did you call the bank?', 'The train was late again', 'Nice, thank you', 'I will bring the chairs', 'Let me check and get back to you', 'Lunch at one?', 'That sounds good']
pelicans, days = [], {}
for i in range(700):
    stamp = now - (700 - i) * 90 * MIN
    text = LINES[i % len(LINES)] + ' (%d)' % i
    if i in (60, 340, 655):
        text = 'We saw a Pelican by the harbour (%d)' % i
    if i == 500:
        text = 'The board meetings moved to Thursday, and the café closes early'
    mid = say('!mina', MINA if i % 3 else None, text, stamp)
    if i in (60, 340, 655):
        pelicans.append(mid)
    days.setdefault(datetime.fromtimestamp(stamp / 1000).strftime('%Y-%m-%d'), (mid, text))
say('!mina', MINA, media('m.file', 'Lease_agreement-2026.pdf', 'application/pdf'), now - 80 * MIN)
for i, caption in enumerate(('', 'The crevasse from above')):  # one album, its caption on the second photo
    say('!mina', MINA, media('m.image', 'alps%d.jpg' % i, 'image/jpeg', caption, **{'fi.mau.telegram.grouped_id': '77'}), now - 79 * MIN + i)

ANA, BEN = '@whatsapp_lid-1:messenger.internal', '@whatsapp_lid-2:messenger.internal'
chat('whatsapp', '!climb', 'Climbing group', {ANA: 'Ana Silva (WA)', BEN: 'Ben Okoro (WA)'}, 'group')
for i, (who, what) in enumerate([
        (ANA, 'Rope is packed'), (BEN, 'I can bring a rope too'), (None, 'One rope is enough'), (ANA, 'Then I leave my rope at home'),
        (ANA, media('m.image', 'IMG_2041.jpg', 'image/jpeg', 'Sunset at the crag')), (BEN, media('m.image', 'IMG_2042.jpg', 'image/jpeg')),
        (BEN, media('m.video', 'send.mp4', 'video/mp4', 'The crux move')), (ANA, media('m.audio', 'voice.ogg', 'audio/ogg', **VOICE)),
        (BEN, media('m.file', 'Topo guide.pdf', 'application/pdf')), (ANA, media('m.audio', 'Campfire song.mp3', 'audio/mpeg')),
        (ANA, {'msgtype': 'm.text', 'body': 'Forecast: https://weather.example/crag', 'com.beeper.linkpreviews': [
            {'matched_url': 'https://weather.example/crag', 'og:title': 'Sunny spells on Saturday', 'og:description': 'Light wind', 'og:site_name': 'Weather'}]}),
        (None, 'See everyone at nine')]):
    say('!climb', who, what, now - (60 - i) * MIN)

MIAS, MIAW = '@signal_5:messenger.internal', '@whatsapp_lid-5:messenger.internal'
a, b = chat('signal', '!sg-mia', 'Mia', {MIAS: 'Mia'}), chat('whatsapp', '!wa-mia', 'Mia', {MIAW: 'Mia'})
say('!sg-mia', MIAS, 'The violin lesson is on Signal', now - 50 * MIN); say('!wa-mia', MIAW, 'Violin strings arrived, says WhatsApp', now - 45 * MIN)
inbox.store.merge(a['person_id'], b['person_id'])

NOK = '@line_9:messenger.internal'
chat('line', '!nok', 'นก', {NOK: 'นก'})
say('!nok', NOK, 'เมื่อวานผมกินข้าวผัดอร่อยมาก', now - 44 * MIN); say('!nok', NOK, 'เจอกันพรุ่งนี้', now - 43 * MIN)

wiz = inbox.store.identity('messenger', 'wizard-group-1', 'Oscar')
for i, text in enumerate(['The telescope order shipped', 'Great, thanks', 'Telescopes need a dark sky']):
    inbox.store.add_message('messenger:w%d' % i, wiz, 'npub1oscar', i == 1, text, now - (42 - i) * MIN)

perf = int(os.environ.get('PERF') or 0)
if perf:
    WORDS = ('the a to and of in is you that it he was for on are with as his they at be this have from or one had by word but not what all were we when your can '
             'said there use an each which she do how their if will up other about out many then them these so some her would make like him into time has look two '
             'more write go see number no way could people my than first water been call who oil its now find long down day did get come made may part').split()
    rnd = random.Random(979)
    for c in range(40):
        ident = chat('whatsapp', '!perf-%d' % c, 'Perf chat %d' % c, {MIAW: 'Perf'})
        with inbox.store.db() as db:
            db.executemany("INSERT INTO message(id,identity_id,sender,outgoing,original,timestamp) VALUES(?,?,?,?,?,?)",
                           [('$perf-%d-%d' % (c, i), ident['id'], 'Perf', i % 2, ' '.join(rnd.choices(WORDS, k=rnd.randint(3, 24))) + (' กินข้าว' if i % 997 == 0 else ''), now - DAY - i * MIN)
                            for i in range(perf // 40)])

token, session = server.auth.create()
person = lambda room: inbox.store.identity(chats[room][0]['network'], room, chats[room][1]['label'])['person_id']
state = {'port': port, 'origin': origin, 'cookie': token, 'data': tmp, 'pelicans': pelicans, 'days': days, 'chats': {r: person(r) for r in chats if 'perf' not in r}}
with open(os.path.join(OUT, 'state.json'), 'w') as f: f.write(json.dumps(state))
print('ready', flush=True)
server.serve_forever()
