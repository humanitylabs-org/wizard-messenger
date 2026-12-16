// A fresh box's Telegram (no app keys yet) from Settings > Accounts > Connect (Miguel's fresh Mac, 16 Dec 2026): picking
// the tile opens Telegram's own setup step. It never posts `enable` (the server refuses Telegram there) and never shows
// the red "This network uses installation settings".
// node tests/telegram_add_tile_browser.cjs [outdir]   (needs playwright via PLAYWRIGHT_MODULE). Synthetic APIs only.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {openSettings} = require('./helpers/messages_list.cjs');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const L = require('../static/app.js');
const root = path.resolve(__dirname, '../static'), out = path.resolve(process.argv[2] || 'telegram-add-shots');
fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const prov = (network, label, state) => ({network, label, supported: true, state, flows: [], logins: state === 'connected' ? [{id: 'l', name: 'Fixture'}] : []});
(async () => {
  const browser = await chromium.launch(process.env.CHROMIUM ? {executablePath: process.env.CHROMIUM} : {}), summary = [];
  for (const [label, viewport] of [['390', {width: 390, height: 844}], ['1280', {width: 1280, height: 860}]]) {
    const providers = [prov('whatsapp', 'WhatsApp', 'connected'), prov('telegram', 'Telegram', 'not_configured'), prov('twitter', 'X', 'not_configured')];
    const posted = [];
    const ctx = await browser.newContext({viewport});
    await ctx.addInitScript(() => { const noop = () => {}; window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop}}; });
    const page = await ctx.newPage(), errors = [];
    page.on('pageerror', e => errors.push(e.message));
    const ownKey = '11'.repeat(32);
    await page.route('https://messenger.test/**', async route => {
      const req = route.request(), p = new URL(req.url()).pathname.slice(1);
      const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
      if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
      if (p === 'api/status') return ok({state: 'ready', account_configured: true});
      if (p === 'api/identity') return ok({identity: {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'}});
      if (['api/contacts', 'api/invites', 'api/dms'].includes(p)) return ok({contacts: [], invites: [], dms: []});
      if (p === 'api/unified/people') return ok({people: [{id: 'a', display_name: 'Ana', identities: [{id: 'i', network: 'whatsapp', kind: 'person'}], labels: [], unread: 0, last: {text: 'hi', timestamp: Date.now(), outgoing: false}}], seq: 5});
      if (p === 'api/unified/groups') return ok({groups: [], seq: 5});
      if (p === 'api/unified/connectors') return ok({providers});
      const m = /^api\/unified\/connectors\/([a-z]+)\/([a-z]+)$/.exec(p);
      if (m) {
        if (req.method() === 'POST') posted.push(m[1] + '/' + m[2]);
        // The real server: Telegram can't be enabled from here (connectors.py enable).
        if (m[1] === 'telegram' && m[2] === 'enable') return route.fulfill({status: 409, contentType: 'application/json', body: JSON.stringify({ok: false, error: {code: 'invalid_network', message: 'This network uses installation settings'}})});
        if (m[2] === 'status') return ok(providers.find(x => x.network === m[1]));
        return ok({});
      }
      if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
      if (p.startsWith('api/')) return ok({});
      const file = path.join(root, p || 'index.html');
      if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
      return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
    });
    await page.goto('https://messenger.test/');
    await page.locator('.u-person', {hasText: 'Ana'}).waitFor({timeout: 15000});
    await openSettings(page);
    await page.getByRole('button', {name: 'Connect Telegram'}).click();
    await page.locator('.c-card[data-network=telegram]').waitFor({timeout: 5000});
    const setup = page.getByRole('button', {name: 'Set up Telegram'});
    assert.equal(await setup.isVisible(), true, 'the Telegram tile opens its own setup step');
    assert.equal(await page.getByText(/installation settings/i).count(), 0, 'no red installation-settings error');
    assert.deepEqual(posted.filter(x => x.startsWith('telegram/')), [], 'picking the tile posts nothing for Telegram');
    await page.screenshot({path: path.join(out, `telegram-card-${label}.png`)});
    await setup.click();
    await page.locator('input[name=api_id]').waitFor({timeout: 5000});
    await page.screenshot({path: path.join(out, `telegram-keys-${label}.png`)});
    assert.deepEqual(errors, [], 'no page errors');
    summary.push(label);
    await ctx.close();
  }
  await browser.close();
  console.log('PASS telegram_add_tile_browser: ' + summary.join(', ') + ' · Add tile opens Set up Telegram, no enable, no red error');
})().catch(e => { console.error('FAIL', e); process.exit(1); });
