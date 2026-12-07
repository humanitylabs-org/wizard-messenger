// Issue 669 (app switch passphrase-lock, off by default): the optional passphrase on a Wizard where the box keeps
// Messenger's key (issue 667). Real view server (web.py ViewServer + static view) over an engine whose vault really
// locks on restart and opens only with the key it was made with, at phone size (412 px):
//  0. switch off: Settings has no Passphrase lock and a restart opens with no passphrase (nothing changes);
//  1. switch on: Settings › Passphrase lock, type a passphrase twice, Turn on;
//  2. restart: the owner's browser shows the passphrase screen; a wrong one is refused, the right one opens home;
//  3. another tailnet device gets the passphrase screen too, and opens with the passphrase;
//  4. Lock Messenger now: back to the passphrase screen; the passphrase opens it;
//  5. Take the passphrase off (needs it once): after a restart a new device opens with no passphrase again.
// PLAYWRIGHT_MODULE=<playwright> PYTHON=<venv python> [WIZARD_WEB_DIR=<wizard-ux clone>/web] node tests/passphrase_lock_browser.cjs [outdir]
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {spawn} = require('node:child_process');
const fs = require('node:fs'), os = require('node:os');
const path = require('node:path'), assert = require('node:assert/strict');
const repo = path.resolve(process.env.REPO_DIR || path.join(__dirname, '..'));
const out = process.argv[2] || process.env.TMPDIR || '/tmp';
const width = Number(process.env.VW || 412);
const PASS = 'correct horse battery staple';
const WEB = process.env.WIZARD_WEB_DIR;   // optional wizard-ux checkout's web/ (the real shell client); else a stand-in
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
  const data = fs.mkdtempSync(path.join(os.tmpdir(), 'msg669-'));
  let stage = await start(data);
  const port = stage.port;
  const restart = async () => { await stop(stage); stage = await start(data, port); };
  const browser = await chromium.launch();
  const TAILNET = {'Tailscale-User-Login': 'owner@example.com'};   // what Tailscale Serve adds for the owner's devices
  const context = async () => {
    const ctx = await browser.newContext({viewport: {width, height: 860}, isMobile: true, hasTouch: true, extraHTTPHeaders: TAILNET});
    if (WEB) {
      // The shell's real shared app client (as on a Wizard): it mounts Messenger's inbox code early.
      await ctx.route('**/wizard-os-home/**', r => {
        const f = path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
        if (!fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
        return r.fulfill({status: 200, contentType: f.endsWith('.js') ? 'application/javascript' : f.endsWith('.css') ? 'text/css' : 'application/octet-stream', body: fs.readFileSync(f)});
      });
      return ctx;
    }
    await ctx.addInitScript(() => { const noop = () => {}; window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop},
      // Wizard's title bar: its Settings opens Messenger's Settings, as on a real Wizard.
      titlebar: {set: (tools, fn) => { window.__bar = {tools, fn}; return Promise.resolve(true); }}}; });
    return ctx;
  };
  const errors = [];
  // The stage has no networks: its chat lists are empty.
  const empty = {people: {people: [], seq: 1}, groups: {groups: [], seq: 1}, connectors: {providers: []}};
  const newPage = async () => {
    const ctx = await context(), page = await ctx.newPage(); page.on('pageerror', e => errors.push(e.message));
    await page.route(/\/api\/unified\/(people|groups|connectors)(\?|$)/, route => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result: empty[route.request().url().match(/unified\/(people|groups|connectors)/)[1]]})}));
    return page;
  };
  const home = page => page.waitForFunction(() => document.getElementById('gate').hidden === true && document.getElementById('workspace').hidden === false, null, {timeout: 20000});
  const unlockScreen = page => page.locator('#passphrase').waitFor({state: 'visible', timeout: 20000});
  const unlock = async (page, passphrase) => { await page.fill('#passphrase', passphrase); await page.click('#setup-submit'); };
  const settings = async page => {
    // The Messages list's Filter ▴ holds Settings (issue 640).
    await page.getByRole('button', {name: /^Filter/}).first().click();
    await page.getByRole('menuitem', {name: /^Settings and more/}).click();
    await page.getByRole('menuitem', {name: /^Settings$/}).click();
    await page.locator('#u-overlay .u-sheet[aria-label="Settings"]').waitFor({timeout: 5000});
    await page.locator('#u-overlay .u-pass-lock').waitFor({state: 'attached', timeout: 20000});
    await page.waitForTimeout(1200);   // the box's passphrase-lock answer
    return page.locator('.u-pass-lock');
  };
  const closeSettings = page => page.keyboard.press('Escape');
  try {
    const page = await newPage();
    // 0. Switch off: nothing new.
    await page.goto(`http://127.0.0.1:${port}/`); await home(page);
    let section = await settings(page);
    assert.equal(await section.isVisible(), false, 'switch off: no Passphrase lock in Settings');
    await page.screenshot({path: path.join(out, 'passphrase-lock-off.png')});
    await closeSettings(page);
    await restart(); await page.reload(); await home(page);
    console.log('ok 0 switch off: no setting, a restart opens with no passphrase');
    // 1. Switch on (as the Tracker's Try it does), then set the passphrase from Settings.
    const csrf = await page.evaluate(async () => (await (await fetch('api/view/session', {credentials: 'same-origin'})).json()).result.csrf_token);
    const flip = await page.evaluate(async csrf => (await fetch('api/view/switches', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json', 'X-Messenger-CSRF': csrf, 'X-Wizard-Switch': '1'}, body: JSON.stringify({id: 'passphrase-lock', on: true})})).status, csrf);
    assert.equal(flip, 200);
    await page.reload(); await home(page);
    section = await settings(page);
    await section.waitFor({state: 'visible', timeout: 5000});
    assert.match(await section.innerText(), /Off\. Messenger opens without a passphrase/);
    await section.locator('input').nth(0).fill(PASS); await section.locator('input').nth(1).fill('something else entirely');
    await section.locator('button[type=submit]').click();
    assert.match(await section.locator('.u-pass-lock-error').innerText(), /don't match/);
    await section.locator('input').nth(0).fill(PASS); await section.locator('input').nth(1).fill(PASS);
    await page.screenshot({path: path.join(out, 'passphrase-lock-typing.png')});
    await section.locator('button[type=submit]').click();
    await page.waitForFunction(() => /^On\./.test(document.querySelector('.u-pass-lock-note')?.textContent || ''), null, {timeout: 5000});
    assert.equal(await section.locator('.u-pass-lock-now').isVisible(), true);
    await section.scrollIntoViewIfNeeded();
    await page.screenshot({path: path.join(out, 'passphrase-lock-on.png')});
    assert.equal(JSON.parse(fs.readFileSync(path.join(data, 'box-unlock.json'))).version, 2, 'the kept key is wrapped');
    console.log('ok 1 Settings › Passphrase lock turns it on');
    await closeSettings(page);
    // 2. Restart: the owner's browser asks for the passphrase.
    await restart();
    const other = await newPage();   // a device with no session, right after the restart
    await other.goto(`http://127.0.0.1:${port}/`); await unlockScreen(other); await other.waitForTimeout(4000);
    assert.equal(await other.locator('#passphrase').isVisible(), true, 'a new device after a restart: still the passphrase screen');
    await other.context().close();
    await page.reload(); await unlockScreen(page);
    assert.match(await page.locator('#gate-title').textContent(), /Unlock/);
    await page.screenshot({path: path.join(out, 'passphrase-lock-after-restart.png')});
    await unlock(page, 'not the passphrase at all');
    await page.waitForFunction(() => /isn't right/.test(document.getElementById('setup-error').textContent), null, {timeout: 10000});
    await unlock(page, PASS); await home(page);
    console.log('ok 2 restart asks for the passphrase; wrong refused, right opens home');
    // 3. Another tailnet device.
    const phone = await newPage();
    await phone.goto(`http://127.0.0.1:${port}/`); await unlockScreen(phone);
    // The inbox's own early reads (switches, draft watch at 0.6 s, Tinfoil at 2.5 s) are refused before it unlocks:
    // the passphrase screen stays, never "Couldn't reach Messenger".
    await phone.waitForTimeout(4000);
    assert.equal(await phone.locator('#passphrase').isVisible(), true, 'still the passphrase screen');
    assert.doesNotMatch(await phone.locator('#gate-description').textContent(), /Couldn't reach/);
    await phone.screenshot({path: path.join(out, 'passphrase-lock-new-device.png')});
    await unlock(phone, PASS); await home(phone);
    console.log('ok 3 a new device asks for it and opens with it');
    // 4. Lock Messenger now.
    section = await settings(page);
    await section.locator('.u-pass-lock-now').click();
    await unlockScreen(page);
    const plain = await fetch(`http://127.0.0.1:${port}/api/view/session`, {headers: TAILNET});
    assert.equal(plain.status, 401, 'locked: a new device gets no session without the passphrase');
    await unlock(page, PASS); await home(page);
    console.log('ok 4 Lock Messenger now locks; the passphrase opens it');
    // 5. Take it off.
    section = await settings(page);
    await section.locator('input').nth(0).fill('not the passphrase at all'); await section.locator('button[type=submit]').click();
    await page.waitForFunction(() => /isn't right/.test(document.querySelector('.u-pass-lock-error')?.textContent || ''), null, {timeout: 5000});
    await section.locator('input').nth(0).fill(PASS); await section.locator('button[type=submit]').click();
    await page.waitForFunction(() => /^Off\./.test(document.querySelector('.u-pass-lock-note')?.textContent || ''), null, {timeout: 5000});
    await restart();
    const fresh = await newPage();
    await fresh.goto(`http://127.0.0.1:${port}/`); await home(fresh);
    assert.equal(await fresh.locator('#passphrase').isVisible(), false);
    console.log('ok 5 taking it off brings back no passphrase after a restart');
    assert.deepEqual(errors, []);
    console.log('PASS passphrase_lock_browser');
  } finally { await browser.close(); await stop(stage).catch(() => {}); fs.rmSync(data, {recursive: true, force: true}); }
})().catch(e => { console.error('FAIL', e); process.exit(1); });
