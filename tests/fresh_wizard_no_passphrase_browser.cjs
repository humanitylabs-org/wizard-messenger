// Issue 667: a fresh Wizard WITHOUT the platform owner proof (the App Manager's default) never asks for a passphrase.
// Real view server (web.py ViewServer + static view) over an engine whose vault really locks on restart and opens only
// with the key it was created with:
//  1. first open: no passphrase box, Messenger creates its address by itself and its home shows;
//  2. restart the server (same data dir, vault locked): it opens again with no passphrase;
//  3. a second device on the owner's tailnet (Tailscale Serve's identity header, no Messenger cookie) opens with no
//     passphrase too; a browser with no tailnet identity gets a plain card, no passphrase box, and a plain GET with no
//     cookie (another app, a bridge, a local process on the port) is refused;
//  4. an owner who chose a passphrase before (no box-kept key) still gets the passphrase box, unchanged.
// PLAYWRIGHT_MODULE=<playwright> PYTHON=<venv python> node tests/fresh_wizard_no_passphrase_browser.cjs [outdir]
// BEFORE=1 only takes the first-open screenshot (REPO_DIR=<main checkout> shows the old passphrase card).
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {spawn} = require('node:child_process');
const fs = require('node:fs'), os = require('node:os');
const path = require('node:path'), assert = require('node:assert/strict');
const repo = path.resolve(process.env.REPO_DIR || path.join(__dirname, '..'));
const out = process.argv[2] || process.env.TMPDIR || '/tmp';
const width = Number(process.env.VW || 412);
const STAGE = `
import sys, os, json
sys.path[:0] = [${JSON.stringify(repo)}, ${JSON.stringify(__dirname)}]
os.environ.pop('MESSENGER_PROVISION_OWNER_ENROLLMENT', None)
os.environ.pop('MESSENGER_TRUST_WIZARD_OWNER', None)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
from pathlib import Path
from engine import EngineError
from web import ViewServer
from test_web import TOKEN, KEY
import messenger_addresses as addresses
data = Path(sys.argv[1])
class Engine:
    relays = []
    def __init__(self): self.data = data; self.open = False
    def _vault(self): p = data / 'vault.json'; return json.loads(p.read_text()) if p.exists() else None
    def status(self):
        v = self._vault()
        if v is None: return {'state': 'setup_required', 'account_configured': False}
        return {'state': 'ready' if self.open else 'locked', 'account_configured': True}
    def setup_with_proof(self, body):
        if body['action'] == 'create' and self._vault() is None:
            (data / 'vault.json').write_text(json.dumps({'key': body['vault_password']})); self.open = True
            return self.status(), True
        return self.setup(body), False
    def setup(self, body):
        if body['action'] == 'lock': self.open = False
        elif body['action'] == 'unlock' and self._vault() and body.get('vault_password') == self._vault()['key']: self.open = True
        else: raise EngineError('vault_unlock_failed', 'Invalid passphrase', 401)
        return self.status()
    def identity(self): return {'identity': {'account_id': KEY, 'npub': addresses.npub_encode(KEY)}}
    def contacts(self): return {'contacts': []}
    def dispatch(self, *a, **k): return {}
    def lock(self): pass
server = ViewServer(('127.0.0.1', int(sys.argv[2])), Engine(), TOKEN, [])
server.static_root = Path(${JSON.stringify(path.join(repo, 'static'))})
print(server.server_port, flush=True)
server.serve_forever()
`;
const start = (data, port = 0) => new Promise((resolve, reject) => {
  const p = spawn(process.env.PYTHON || 'python3', ['-c', STAGE, data, String(port)], {cwd: repo, stdio: ['ignore', 'pipe', 'inherit'], env: {...process.env, PYTHONPATH: `${repo}:${__dirname}`}});
  p.stdout.once('data', d => resolve({proc: p, port: String(d).trim()}));
  p.once('exit', c => reject(new Error('stage exited ' + c)));
});
const stop = s => new Promise(r => { s.proc.once('exit', r); s.proc.kill(); });
(async () => {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'msg667-'));
  let stage = await start(data);
  const browser = await chromium.launch();
  // What Tailscale Serve adds for the owner's devices; the view server runs on loopback, Serve's side of the box.
  const TAILNET = {'Tailscale-User-Login': 'owner@example.com'};
  const context = async (headers = TAILNET) => {
    const ctx = await browser.newContext({viewport: {width, height: 860}, isMobile: true, hasTouch: true, extraHTTPHeaders: headers});
    await ctx.addInitScript(() => { const noop = () => {}; window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop}}; });
    return ctx;
  };
  const watch = page => {
    const seen = {passphrase: false};
    const timer = setInterval(async () => { try { if (await page.locator('#passphrase').isVisible()) seen.passphrase = true; } catch { /* navigating */ } }, 50);
    return {seen, stop: () => clearInterval(timer)};
  };
  const home = page => page.waitForFunction(() => document.getElementById('gate').hidden === true && document.getElementById('workspace').hidden === false, null, {timeout: 20000});
  try {
    const ctx = await context(), page = await ctx.newPage(), errors = [];
    page.on('pageerror', e => errors.push(e.message));
    if (process.env.BEFORE) {
      await page.goto(`http://127.0.0.1:${stage.port}/`);
      await page.locator('#setup-form').waitFor({state: 'visible', timeout: 15000});
      await page.screenshot({path: path.join(out, 'fresh-wizard-before.png')});
      console.log('BEFORE passphrase visible:', await page.locator('#passphrase').isVisible());
      return;
    }
    // 1. First open on a fresh Wizard.
    let w = watch(page);
    await page.goto(`http://127.0.0.1:${stage.port}/`);
    await home(page); w.stop();
    assert.equal(w.seen.passphrase, false, 'no passphrase box on first open');
    assert.equal(await page.locator('.sheet-layer:not([hidden]), #sheet-layer:not([hidden])').count(), 0, 'home, not a sheet over it');
    const kept = path.join(data, 'box-unlock.json');
    assert.equal(fs.existsSync(kept), true, 'the box keeps the vault key');
    assert.equal(fs.statSync(kept).mode & 0o777, 0o600, 'the key file is private');
    await page.screenshot({path: path.join(out, 'fresh-wizard-after.png')});
    console.log('ok 1 first open: home, no passphrase');
    // 2. Restart: same data, vault locked again.
    const port = stage.port; await stop(stage); stage = await start(data, port);
    w = watch(page);
    await page.reload(); await home(page); w.stop();
    assert.equal(w.seen.passphrase, false, 'no passphrase box after a restart');
    console.log('ok 2 restart: opens with no passphrase');
    // 3. The owner's phone (another device, no Messenger cookie), after another restart: no passphrase either.
    await stop(stage); stage = await start(data, port);
    const phoneCtx = await context(), phone = await phoneCtx.newPage(); phone.on('pageerror', e => errors.push(e.message));
    w = watch(phone); await phone.goto(`http://127.0.0.1:${port}/`); await home(phone); w.stop();
    assert.equal(w.seen.passphrase, false, 'no passphrase box on a second tailnet device');
    await phone.screenshot({path: path.join(out, 'fresh-wizard-second-device.png')});
    console.log('ok 3a another tailnet device: home, no passphrase');
    // A browser with no tailnet identity (not Wizard's front door), after another restart: the kept key is not for it.
    await stop(stage); stage = await start(data, port);
    const plain = await fetch(`http://127.0.0.1:${port}/api/view/session`);
    assert.equal(plain.status, 401, 'a plain GET with no cookie gets no session');
    assert.equal((await plain.json()).error.code, 'device_not_signed_in');
    assert.equal(plain.headers.get('set-cookie'), null);
    const ctx2 = await context({}), page2 = await ctx2.newPage(); page2.on('pageerror', e => errors.push(e.message));
    w = watch(page2);
    await page2.goto(`http://127.0.0.1:${port}/`);
    await page2.waitForFunction(() => /Open Messenger from your Wizard/.test(document.getElementById('gate-description').textContent), null, {timeout: 20000});
    await page2.waitForTimeout(3000); w.stop();
    assert.equal(w.seen.passphrase, false, 'no passphrase box in another browser');
    assert.equal(await page2.locator('#workspace').isHidden(), true, 'another browser does not open the chats');
    assert.match(await page2.locator('#gate-description').textContent(), /Open Messenger from your Wizard/, 'the card stays (no Try again loop)');
    await page2.screenshot({path: path.join(out, 'fresh-wizard-other-browser.png')});
    console.log('ok 3 no tailnet identity: refused with a plain card, no passphrase, no session');
    // The owner's own browser still opens after that, also with the vault locked again.
    await stop(stage); stage = await start(data, port);
    w = watch(page); await page.reload(); await home(page); w.stop();
    assert.equal(w.seen.passphrase, false);
    console.log('ok 3b the owner\'s browser still opens');
    // 4. An owner who chose a passphrase before keeps it.
    await stop(stage); fs.rmSync(kept);
    stage = await start(data, port);
    const ctx3 = await context(), page3 = await ctx3.newPage(); page3.on('pageerror', e => errors.push(e.message));
    await page3.goto(`http://127.0.0.1:${port}/`);
    await page3.locator('#passphrase').waitFor({state: 'visible', timeout: 15000});
    assert.match(await page3.locator('#gate-title').textContent(), /Unlock/);
    console.log('ok 4 an existing passphrase owner keeps the unlock box');
    assert.deepEqual(errors, []);
    console.log('PASS fresh_wizard_no_passphrase_browser');
  } finally { await browser.close(); await stop(stage).catch(() => {}); fs.rmSync(data, {recursive: true, force: true}); }
})().catch(e => { console.error('FAIL', e); process.exit(1); });
