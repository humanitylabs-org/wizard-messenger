// Issue 884: Settings › Wizard chats › Relays. One row under a "Wizard chats" head opens the Relays page: one row per
// relay with Reachable / Unreachable from the box's live NIP-11 fetch, a remove X on each (never the last one), an
// address box with Add (gone at 4 relays, with a note why), and Reset to defaults once the list was changed. Every
// change goes to the box (POST api/view/relays) and the page shows the box's answer. Same page in the phone
// (412x860), a wide desktop window (1440x900) and a narrow one (900x800).
// Synthetic API only: PLAYWRIGHT_MODULE=... node tests/relays_settings_browser.cjs [shots dir]
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = process.argv[2] ? path.resolve(process.argv[2]) : null;
if (out) fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const EU = 'wss://relay.eu.whitenoise.chat', SECOND = 'wss://relay.nostr.wirednet.jp', DEFAULTS = [EU, SECOND];
const NAMES = {[EU]: 'Internet Privacy Foundation strfry Relay (EU)', [SECOND]: 'relay.nostr.wirednet.jp', 'wss://relay.damus.io': 'damus.io', 'wss://nos.lol': 'nos.lol'};
const now = Date.now();
const PEOPLE = [{id: 'ana', display_name: 'Ana Silva', avatar: null, identities: [{id: 'ana-i', network: 'whatsapp', kind: 'person', label: 'Ana Silva'}], labels: [], unread: 0, muted: false, low_priority: false, last: {text: 'Dinner?', timestamp: now - 60e3, outgoing: false}, language: '', peer_read_ts: 0}];

async function open(browser, {w, h}) {
  const mobile = w < 600, box = {relays: [...DEFAULTS], posts: []};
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

const rows = app => app.locator('.u-relay-row').evaluateAll(rs => rs.map(r => ({url: r.dataset.relay, sub: r.querySelector('.u-ss-sub')?.textContent || '',
  removable: !r.querySelector('.u-relay-remove').disabled, fits: r.querySelector('.u-ss-nm').scrollWidth <= r.querySelector('.u-ss-nm').clientWidth + 1})));
const settle = page => page.waitForTimeout(350);

(async () => {
  const browser = await chromium.launch();
  try {
    for (const [w, h] of [[412, 860], [1440, 900], [900, 800]]) {
      const {ctx, page, app, errors, box} = await open(browser, {w, h});
      // As a person gets there: Filter ▴ › Settings and more › Settings.
      await app.getByRole('button', {name: /^Filter/}).first().click();
      await app.locator('.u-fm-more').click();
      await app.locator('.u-menu .u-act', {hasText: /^\s*Settings\s*$/}).first().click();
      const entry = app.locator('.u-ss-relays');
      await entry.locator('.u-ss-sub').waitFor({timeout: 8000});
      assert.equal(await app.locator('.u-ss-wizard-chats .u-ss-h').textContent(), 'Wizard chats');
      assert.equal(await entry.locator('.u-ss-sub').textContent(), '2 relays, all reachable');
      await entry.click();
      await app.locator('.u-relay-row').nth(1).waitFor({timeout: 8000});
      assert.equal(await app.locator('#u-overlay .u-ss h2').textContent(), 'Relays');
      let r = await rows(app);
      assert.deepEqual(r.map(x => x.url), DEFAULTS);
      assert.ok(r.every(x => /^Reachable/.test(x.sub) && x.removable && x.fits), JSON.stringify(r));
      assert.ok(await app.locator('.u-relay-reset').isHidden(), 'no Reset while the list is the default');
      if (out) await page.screenshot({path: path.join(out, `${w}-relays.png`)});
      // A wrong address says why and adds nothing.
      await app.locator('.u-relay-add input').fill('ws://plain.example');
      await app.locator('.u-relay-add button').click(); await settle(page);
      assert.match(await app.locator('.u-relay-error').textContent(), /wss:\/\//);
      // Add a third relay: it shows reachable; Reset appears.
      await app.locator('.u-relay-add input').fill('wss://relay.damus.io');
      await app.locator('.u-relay-add button').click(); await settle(page);
      r = await rows(app);
      assert.deepEqual(r.map(x => x.url), [...DEFAULTS, 'wss://relay.damus.io']);
      assert.match(r[2].sub, /^Reachable · damus\.io/);
      assert.equal(await app.locator('.u-relay-add input').inputValue(), '');
      assert.ok(await app.locator('.u-relay-reset').isVisible());
      // An unreachable fourth: says so; at the cap the add box goes and a note says why.
      await app.locator('.u-relay-add input').fill('wss://down.example');
      await app.locator('.u-relay-add button').click(); await settle(page);
      r = await rows(app);
      assert.match(r[3].sub, /^Unreachable/);
      assert.ok(await app.locator('.u-relay-add').isHidden());
      assert.match(await app.locator('.u-relay-full').textContent(), /at most 4/);
      if (out) await page.screenshot({path: path.join(out, `${w}-relays-changed.png`)});
      // Remove two, then Reset: back to the defaults.
      await app.locator('.u-relay-row[data-relay="wss://down.example"] .u-relay-remove').click(); await settle(page);
      await app.locator('.u-relay-row[data-relay="wss://relay.damus.io"] .u-relay-remove').click(); await settle(page);
      assert.deepEqual((await rows(app)).map(x => x.url), DEFAULTS);
      await app.locator('.u-relay-add input').fill('wss://nos.lol');
      await app.locator('.u-relay-add button').click(); await settle(page);
      await app.locator('.u-relay-reset').click(); await settle(page);
      assert.deepEqual((await rows(app)).map(x => x.url), DEFAULTS);
      assert.deepEqual(box.posts.map(p => p.action), ['add', 'add', 'add', 'remove', 'remove', 'add', 'reset']);
      // Back returns to Settings.
      await app.locator('.u-ss-back').click(); await settle(page);
      assert.equal(await app.locator('#u-overlay .u-ss h2').textContent(), 'Settings');
      assert.deepEqual(errors, []);
      console.log(`relays settings ${w}x${h}: ok`);
      await ctx.close();
    }
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
