// Issue 886: Settings › Wizard chats › Media server. The row says "AI Wizards · deleted after 30 days"; its page shows
// the server, tests the owner's own Blossom server (Use only after a pass, a failing server says why), uses it, names
// it in existing chats, and resets to AI Wizards. Phone (412x860), wide desktop (1440x900) and narrow (900x800).
// Synthetic API only: PLAYWRIGHT_MODULE=... node tests/media_server_settings_browser.cjs [shots dir]
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = process.argv[2] ? path.resolve(process.argv[2]) : null;
if (out) fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const EU = 'wss://relay.eu.whitenoise.chat', SECOND = 'wss://nostr.21crypto.ch', DEFAULTS = [EU, SECOND];
const NAMES = {[EU]: 'Internet Privacy Foundation strfry Relay (EU)', [SECOND]: 'nostr.21crypto.ch', 'wss://relay.damus.io': 'damus.io', 'wss://nos.lol': 'nos.lol'};
const AIW = 'https://blossom.aiwizards.com', MINE = 'https://media.mine.example';
const now = Date.now();
const PEOPLE = [{id: 'ana', display_name: 'Ana Silva', avatar: null, identities: [{id: 'ana-i', network: 'whatsapp', kind: 'person', label: 'Ana Silva'}], labels: [], unread: 0, muted: false, low_priority: false, last: {text: 'Dinner?', timestamp: now - 60e3, outgoing: false}, language: '', peer_read_ts: 0}];

async function open(browser, {w, h}) {
  const mobile = w < 600, box = {relays: [...DEFAULTS], posts: [], server: AIW};
  const answer = () => ({relays: box.relays, defaults: DEFAULTS, max: 4, customized: JSON.stringify(box.relays) !== JSON.stringify(DEFAULTS), published: true,
    status: box.relays.map(url => ({url, reachable: url !== 'wss://down.example', name: NAMES[url] || '', error: url === 'wss://down.example' ? 'no answer' : ''}))});
  const ctx = await browser.newContext({viewport: {width: w, height: h}, deviceScaleFactor: 1, isMobile: mobile, hasTouch: mobile});
  await ctx.addInitScript(() => {
    if (window === top) return; // the stand-in Wizard page
    const noop = () => {};
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop},
      titlebar: {set: () => Promise.resolve(false)}};
    const mark = () => { const r = document.documentElement; if (!r) return false; r.dataset.wzHosted = ''; return true; };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.route('https://messenger.test/**', async route => {
    const url = new URL(route.request().url()), p = url.pathname.slice(1), method = route.request().method();
    const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
    if (p === 'wizard.html') return route.fulfill({status: 200, contentType: 'text/html', body: `<!doctype html><html><meta name="viewport" content="width=device-width,initial-scale=1"><body style="margin:0"><iframe id="app" src="/" style="display:block;border:0;width:${w}px;height:${h}px"></iframe></body></html>`});
    if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
    if (p === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: []})});
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity: {account_id: '11'.repeat(32), npub: '', display_name: 'Owner'}});
    if (p === 'api/contacts') return ok({contacts: []});
    if (p === 'api/invites') return ok({invites: []});
    if (p === 'api/dms') return ok({dms: []});
    if (p === 'api/unified/connectors') return ok({providers: []});
    if (p === 'api/unified/labels') return ok({labels: [], rev: 1});
    if (p === 'api/view/agents') return ok({wizard_agents: [], wizard_levels: [], gateway_connected: true, agents: [], levels: [], log: []});
    if (p === 'api/view/media-server') {
      const st = () => ({server: box.server, servers: [box.server], default: AIW, customized: box.server !== AIW});
      if (method === 'POST') {
        const b = JSON.parse(route.request().postData() || '{}'); box.posts.push(b);
        if (b.action === 'test') return ok({...st(), test: b.url === MINE ? {server: MINE, ok: true, error: ''} : {server: b.url, ok: false, error: 'Upload refused (415: media type not allowed)'}});
        if (b.action === 'set') box.server = b.url;
        if (b.action === 'reset') box.server = AIW;
        if (b.action === 'existing') return ok({...st(), moved: 3, kept: 1});
      }
      return ok(st());
    }
    if (p === 'api/view/relays') {
      if (method === 'POST') {
        const b = JSON.parse(route.request().postData() || '{}'); box.posts.push(b);
        if (b.action === 'add') {
          if (!/^wss:\/\//.test(b.url)) return route.fulfill({status: 400, contentType: 'application/json', body: JSON.stringify({ok: false, error: {code: 'invalid_relay', message: 'Relays must use wss:// (encrypted)'}})});
          if (!box.relays.includes(b.url)) box.relays.push(b.url);
        }
        if (b.action === 'remove') box.relays = box.relays.filter(r => r !== b.url);
        if (b.action === 'reset') box.relays = [...DEFAULTS];
      }
      return ok(answer());
    }
    if (p === 'api/unified/people') return ok({people: PEOPLE, seq: 5});
    if (p === 'api/unified/groups') return ok({groups: [], seq: 5});
    if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
    if (p.startsWith('api/')) return ok({});
    const file = path.join(root, p || 'index.html');
    if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
  });
  await page.goto('https://messenger.test/wizard.html');
  const app = page.frameLocator('#app');
  await app.locator('.u-person', {hasText: 'Ana Silva'}).first().waitFor({timeout: 20000});
  await page.waitForTimeout(1200); // the title bar tools arrive after mount
  return {ctx, page, app, errors, box};
}

const settle = page => page.waitForTimeout(350);

(async () => {
  const browser = await chromium.launch();
  try {
    for (const [w, h] of [[412, 860], [1440, 900], [900, 800]]) {
      const {ctx, page, app, errors, box} = await open(browser, {w, h});
      // As a person gets there: Filter ▴ › Settings and more › Settings › Wizard chats › Media server.
      await app.getByRole('button', {name: /^Filter/}).first().click();
      await app.locator('.u-fm-more').click();
      await app.locator('.u-menu .u-act', {hasText: /^\s*Settings\s*$/}).first().click();
      const entry = app.locator('.u-ss-media-server');
      await entry.locator('.u-ss-sub').waitFor({timeout: 8000});
      assert.equal(await entry.locator('.u-ss-sub').textContent(), 'AI Wizards · deleted after 30 days');
      if (out) await page.screenshot({path: path.join(out, `${w}-settings.png`)});
      await entry.click();
      await app.locator('.u-media-server-row').waitFor({timeout: 8000});
      assert.equal(await app.locator('#u-overlay .u-ss h2').textContent(), 'Media server');
      assert.equal(await app.locator('.u-media-server-row').getAttribute('data-server'), AIW);
      assert.match(await app.locator('.u-media-server-row .u-ss-sub').textContent(), /deleted after 30 days/);
      assert.ok(await app.locator('.u-media-server-reset').isHidden(), 'no reset while on AI Wizards');
      assert.ok(await app.locator('.u-media-server-use').isDisabled(), 'Use waits for a passing test');
      if (out) await page.screenshot({path: path.join(out, `${w}-media-server.png`)});
      // A server that refuses encrypted blobs fails the test with its reason; Use stays off.
      await app.locator('.u-media-server-form input').fill('https://bad.example');
      await app.locator('.u-media-server-test').click(); await settle(page);
      assert.match(await app.locator('.u-media-server-error').textContent(), /Test failed: Upload refused \(415/);
      assert.ok(await app.locator('.u-media-server-use').isDisabled());
      // The owner's own server passes, Use moves new uploads there; Reset goes back.
      await app.locator('.u-media-server-form input').fill(MINE);
      await app.locator('.u-media-server-test').click(); await settle(page);
      assert.match(await app.locator('.u-media-server-said').textContent(), /Test passed/);
      if (out) await page.screenshot({path: path.join(out, `${w}-media-server-tested.png`)});
      await app.locator('.u-media-server-use').click(); await settle(page);
      assert.equal(await app.locator('.u-media-server-row').getAttribute('data-server'), MINE);
      assert.equal(await app.locator('.u-media-server-row .u-ss-sub').textContent(), 'Your own server');
      assert.ok(await app.locator('.u-media-server-reset').isVisible());
      await app.locator('.u-media-server-existing').click(); await settle(page);
      assert.match(await app.locator('.u-media-server-said').textContent(), /3 chats now use it · 1 kept theirs/);
      const fits = await app.locator('.u-media-server-row .u-ss-nm').evaluate(n => n.scrollWidth <= n.clientWidth + 1);
      assert.ok(fits, 'the server address fits its row');
      if (out) await page.screenshot({path: path.join(out, `${w}-media-server-own.png`)});
      await app.locator('.u-media-server-reset').click(); await settle(page);
      assert.equal(await app.locator('.u-media-server-row').getAttribute('data-server'), AIW);
      assert.deepEqual(box.posts.map(p => p.action), ['test', 'test', 'set', 'existing', 'reset']);
      await app.locator('.u-ss-back').click(); await settle(page);
      assert.equal(await app.locator('#u-overlay .u-ss h2').textContent(), 'Settings');
      assert.deepEqual(errors, []);
      console.log(`media server settings ${w}x${h}: ok`);
      await ctx.close();
    }
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
