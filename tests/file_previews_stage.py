"""Usage: AGENT_STAGE_DIR=<dir> python tests/file_previews_stage.py <port>, then node tests/file_previews_browser.cjs.
Issue 769 (switch file-previews): a disposable box with a WhatsApp chat holding a PDF, an image sent as a file and a
zip, fed through the real ingest path into a real UnifiedInbox behind the real ViewServer. The files are pre-seeded
into the media cache (no homeserver, no account), so the thumbnail route draws the PDF's first page with the box's
own pdftoppm: run it where poppler-utils is installed (the Messenger image). Writes <dir>/state.json.
FILE_PREVIEWS=1 starts with the switch on (otherwise the browser flips it through api/view/switches)."""
import hashlib, io, itertools, json, os, sys, tempfile, time
from unittest.mock import Mock
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'tests'))
OUT = os.environ.get('AGENT_STAGE_DIR') or tempfile.mkdtemp(prefix='file-previews-stage-'); os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
import test_web as fx
from web import ViewServer
from unified import UnifiedInbox
from drafts import Drafts
from PIL import Image, ImageDraw


class Engine(fx.FakeEngine):
    def __init__(self): super().__init__(); self.ready = True
    def dms(self): return {'dms': []}
    def invites(self): return {'invites': []}
    def messages(self, *a, **k): return {'messages': []}


tmp = tempfile.mkdtemp(dir=OUT)
engine = Engine(); engine.data = tmp
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18769
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
inbox = UnifiedInbox(tmp, engine); server.unified = inbox
server.switches = inbox.switches  # one switches.json, as on a box
_sent = itertools.count(1)
inbox.mx = Mock(side_effect=lambda *a, **k: {'event_id': '$sent%d' % next(_sent)})
inbox.matrix_token = lambda: 'staged'
server.drafts = Drafts(tmp)
if os.environ.get('FILE_PREVIEWS') == '1':
    inbox.switches.set('file-previews', True)


def page_one():
    """A two-page invoice: a coloured header band and text lines on page 1, so the preview is recognisable."""
    pages = []
    for n in (1, 2):
        img = Image.new('RGB', (850, 1100), (255, 255, 255))
        d = ImageDraw.Draw(img)
        if n == 1:
            d.rectangle((60, 60, 790, 220), fill=(30, 90, 200))
            d.text((90, 120), 'INVOICE 769', fill=(255, 255, 255))
            for i in range(14):
                d.rectangle((90, 280 + i * 50, 760 - (i % 3) * 120, 300 + i * 50), fill=(120, 120, 120))
        else:
            d.rectangle((60, 60, 790, 1040), fill=(200, 40, 40))
        pages.append(img)
    out = io.BytesIO()
    pages[0].save(out, 'PDF', save_all=True, append_images=pages[1:])
    return out.getvalue()


def png():
    img = Image.new('RGB', (1200, 900), (250, 200, 40))
    ImageDraw.Draw(img).ellipse((300, 150, 900, 750), fill=(20, 140, 90))
    out = io.BytesIO(); img.save(out, 'PNG'); return out.getvalue()


cache = os.path.join(tmp, 'unified', 'media-cache'); os.makedirs(cache, exist_ok=True)
def seed(mxc, data, kind='full', mime=None):
    key = hashlib.sha256((mxc + '|' + kind).encode()).hexdigest()
    open(os.path.join(cache, key), 'wb').write(data)
    if mime:
        open(os.path.join(cache, key + '.type'), 'w').write(mime)
PDF, PNG = page_one(), png()
seed('mxc://messenger.internal/invoice', PDF, mime='application/pdf')
seed('mxc://messenger.internal/plan', PNG, mime='image/png')
seed('mxc://messenger.internal/plan', PNG, 'thumb', 'image/png')
seed('mxc://messenger.internal/zip', b'PK\x03\x04' + b'\0' * 2000, mime='application/zip')

ANA = '@whatsapp_lid-111:messenger.internal'
ana = inbox.store.identity('whatsapp', '!ana', 'Ana Souza')
meta = {'network': 'whatsapp', 'kind': 'person', 'label': 'Ana Souza', 'channel_id': '111@s.whatsapp.net', 'names': {ANA: 'Ana Souza (WA)'}}
with inbox.store.db() as db:
    db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', ('!ana', json.dumps(meta)))
inbox.rooms['!ana'] = meta
t = [int(time.time() * 1000) - 600000]
def ev(eid, content):
    t[0] += 60000
    return {'event_id': eid, 'type': 'm.room.message', 'sender': ANA, 'origin_server_ts': t[0], 'content': content}
for e in (
    ev('$hi', {'msgtype': 'm.text', 'body': 'Here are the papers for Friday'}),
    ev('$pdf', {'msgtype': 'm.file', 'body': 'Invoice-769.pdf', 'filename': 'Invoice-769.pdf', 'url': 'mxc://messenger.internal/invoice',
                'info': {'mimetype': 'application/pdf', 'size': len(PDF)}}),
    ev('$png', {'msgtype': 'm.file', 'body': 'floor-plan.png', 'filename': 'floor-plan.png', 'url': 'mxc://messenger.internal/plan',
                'info': {'mimetype': 'image/png', 'size': len(PNG)}}),
    ev('$zip', {'msgtype': 'm.file', 'body': 'photos.zip', 'filename': 'photos.zip', 'url': 'mxc://messenger.internal/zip',
                'info': {'mimetype': 'application/zip', 'size': 2004}}),
):
    inbox.ingest(ana, meta, e)
token, session = server.auth.create()
state = {'port': port, 'origin': origin, 'cookie': token, 'ana': ana['person_id'], 'data': tmp}
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps(state))
print('ready', flush=True)
server.serve_forever()
