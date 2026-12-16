// Wizard-os issue 1680 (switch change-passphrase): Settings › Passphrase lock › Change passphrase. Real view server
// (web.py ViewServer + static view) over an engine whose vault locks on restart and opens only with the key it was
// made with (tests/passphrase_lock_browser.cjs's stage), at phone size and in a wide and a narrow desktop window:
//  A. switch off: a Messenger whose owner chose his passphrase at setup shows no passphrase section (as before);
//  B. switch on, the same Messenger: Change passphrase (wrong current refused); after a restart the old passphrase is
//     refused on a new device and the new one opens it; the vault (address, chats) is the same;
//  C. switch on, a Passphrase lock Wizard (issue 669): Change passphrase; restart; old refused, new opens.
// PLAYWRIGHT_MODULE=<playwright> PYTHON=<venv python> [VW=412 VH=860] [SHOTS_ONLY=1] node tests/change_passphrase_browser.cjs [outdir]
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {spawn} = require('node:child_process');
const fs = require('node:fs'), os = require('node:os');
const path = require('node:path'), assert = require('node:assert/strict');
const repo = path.resolve(process.env.REPO_DIR || path.join(__dirname, '..'));
const out = process.argv[2] || process.env.TMPDIR || '/tmp';
const width = Number(process.env.VW || 412);
const OLD = 'correct horse battery staple', NEW = 'a brand new passphrase for messages', OWN = 'my own sixteen chars';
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
if len(sys.argv) > 3:
    from web import BrowserAuth
    (data / 'vault.json').write_text(json.dumps({'key': sys.argv[3]}))
    BrowserAuth(data / 'browser-auth.json').remember_password(sys.argv[3])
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
const start = (data, port = 0, own) => new Promise((resolve, reject) => {
  const p = spawn(process.env.PYTHON || 'python3', ['-c', STAGE, data, String(port), ...(own ? [own] : [])], {cwd: repo, stdio: ['ignore', 'pipe', 'inherit'], env: {...process.env, PYTHONPATH: `${repo}:${__dirname}`}});
  p.stdout.once('data', d => resolve({proc: p, port: String(d).trim()}));
  p.once('exit', c => reject(new Error('stage exited ' + c)));
});
const stop = s => new Promise(r => { s.proc.once('exit', r); s.proc.kill(); });
const height = Number(process.env.VH || 860);
const switchOn = (data, on) => fs.writeFileSync(path.join(data, 'switches.json'), JSON.stringify({switches: {'change-passphrase': on}}));
(async () => {
  const browser = await chromium.launch();
  const TAILNET = {'Tailscale-User-Login': 'owner@example.com'};
  const errors = [], stages = [], dirs = [];
  const empty = {people: {people: [], seq: 1}, groups: {groups: [], seq: 1}, connectors: {providers: []}};
  const newPage = async () => {
    const ctx = await browser.newContext({viewport: {width, height}, isMobile: width < 700, hasTouch: width < 700, extraHTTPHeaders: TAILNET});
    await ctx.addInitScript(() => { const noop = () => {}; window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop},
      titlebar: {set: (tools, fn) => { window.__bar = {tools, fn}; return Promise.resolve(true); }}}; });
    const page = await ctx.newPage(); page.on('pageerror', e => errors.push(e.message));
    await page.route(/\/api\/unified\/(people|groups|connectors)(\?|$)/, route => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result: empty[route.request().url().match(/unified\/(people|groups|connectors)/)[1]]})}));
    return page;
  };
  const home = page => page.waitForFunction(() => document.getElementById('gate').hidden === true && document.getElementById('workspace').hidden === false, null, {timeout: 20000});
  const unlockScreen = page => page.locator('#passphrase').waitFor({state: 'visible', timeout: 20000});
  const unlock = async (page, passphrase) => { await page.fill('#passphrase', passphrase); await page.click('#setup-submit'); };
  const settings = async page => {
    await page.getByRole('button', {name: /^Filter/}).first().click();
    await page.getByRole('menuitem', {name: /^Settings and more/}).click();
    await page.getByRole('menuitem', {name: /^Settings$/}).click();
    await page.locator('#u-overlay .u-sheet[aria-label="Settings"]').waitFor({timeout: 5000});
    await page.locator('#u-overlay .u-pass-lock').waitFor({state: 'attached', timeout: 20000});
    await page.waitForTimeout(1200);   // the box's passphrase-lock answer
    return page.locator('.u-pass-lock');
  };
  const shot = async (page, name) => { const el = page.locator('.u-pass-lock'); if (await el.isVisible()) await el.scrollIntoViewIfNeeded(); await page.screenshot({path: path.join(out, `${name}-${width}.png`)}); };
  const change = async (section, current, fresh, again = fresh) => {
    const f = section.locator('.u-pass-change');
    await f.getByLabel('Current passphrase').fill(current); await f.getByLabel(/^New passphrase/).fill(fresh); await f.getByLabel('Type the new one again').fill(again);
    await f.locator('button[type=submit]').click();
  };
  const stageFor = async own => { const data = fs.mkdtempSync(path.join(os.tmpdir(), 'msg1680-')); dirs.push(data); const s = await start(data, 0, own); stages.push(s); return {data, s}; };
  const restart = async st => { const i = stages.indexOf(st.s); await stop(st.s); st.s = await start(st.data, st.s.port); stages[i] = st.s; };
  const opensOnlyWith = async (st, fresh, old) => {
    await restart(st);
    const phone = await newPage();
    await phone.goto(`http://127.0.0.1:${st.s.port}/`); await unlockScreen(phone);
    await unlock(phone, old);
    await phone.waitForFunction(() => /isn't right/.test(document.getElementById('setup-error').textContent), null, {timeout: 10000});
    await unlock(phone, fresh); await home(phone);
    await phone.context().close();
  };
  try {
    // A + B: a Messenger whose owner chose his passphrase at setup.
    const own = await stageFor(OWN);
    let page = await newPage();
    await page.goto(`http://127.0.0.1:${own.s.port}/`); await unlockScreen(page); await unlock(page, OWN); await home(page);
    let section = await settings(page);
    assert.equal(await section.isVisible(), false, 'switch off: no passphrase section, as before');
    await page.screenshot({path: path.join(out, `own-off-${width}.png`)});
    console.log('ok A switch off: Settings unchanged');
    await page.keyboard.press('Escape');
    switchOn(own.data, true);
    section = await settings(page);
    await section.waitFor({state: 'visible', timeout: 5000});
    assert.equal(await section.locator('.u-pass-change').isVisible(), true);
    assert.equal(await section.locator('.u-pass-lock-form:not(.u-pass-change)').isVisible(), false, 'a setup passphrase is not taken off here');
    await shot(page, 'own-on');
    if (process.env.SHOTS_ONLY) { console.log('PASS shots'); return; }
    await change(section, OWN, NEW, NEW + 'x');
    assert.match(await section.locator('.u-pass-change-error').innerText(), /don't match/);
    await change(section, 'not the passphrase at all', NEW);
    await page.waitForFunction(() => /isn't your current/.test(document.querySelector('.u-pass-change-error')?.textContent || ''), null, {timeout: 5000});
    await change(section, OWN, NEW);
    await page.waitForFunction(() => !document.querySelector('.u-pass-change-error')?.textContent && document.querySelector('.u-pass-change input').value === '', null, {timeout: 5000});
    assert.equal(JSON.parse(fs.readFileSync(path.join(own.data, 'box-unlock.json'))).version, 2);
    await shot(page, 'own-changed');
    await opensOnlyWith(own, NEW, OWN);
    assert.equal(JSON.parse(fs.readFileSync(path.join(own.data, 'vault.json'))).key, OWN, 'the same vault: address and chats kept');
    console.log('ok B setup passphrase changed: old refused, new opens, same vault');
    await page.context().close();
    // C: Passphrase lock Wizard.
    const box = await stageFor();
    switchOn(box.data, true);
    page = await newPage();
    await page.goto(`http://127.0.0.1:${box.s.port}/`); await home(page);
    section = await settings(page);
    assert.equal(await section.locator('.u-pass-change').isVisible(), false, 'no passphrase yet: nothing to change');
    await section.locator('input').nth(0).fill(OLD); await section.locator('input').nth(1).fill(OLD);
    await section.locator('.u-pass-lock-form:not(.u-pass-change) button[type=submit]').click();
    await page.waitForFunction(() => /^On\./.test(document.querySelector('.u-pass-lock-note')?.textContent || ''), null, {timeout: 5000});
    await section.locator('.u-pass-change').waitFor({state: 'visible', timeout: 5000});
    const vault = JSON.parse(fs.readFileSync(path.join(box.data, 'vault.json'))).key;
    await change(section, OLD, NEW);
    await page.waitForFunction(() => document.querySelector('.u-pass-change input').value === '', null, {timeout: 5000});
    await opensOnlyWith(box, NEW, OLD);
    assert.equal(JSON.parse(fs.readFileSync(path.join(box.data, 'vault.json'))).key, vault, 'the same vault');
    console.log('ok C passphrase lock changed: old refused, new opens, same vault');
    assert.deepEqual(errors, []);
    console.log('PASS change_passphrase_browser');
  } finally { await browser.close(); for (const s of stages) await stop(s).catch(() => {}); for (const d of dirs) fs.rmSync(d, {recursive: true, force: true}); }
})().catch(e => { console.error('FAIL', e); process.exit(1); });
