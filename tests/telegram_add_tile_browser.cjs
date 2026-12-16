// A fresh box's Telegram from Settings > Accounts > Connect (Miguel's fresh Mac, 16 Dec 2026): Connect starts Telegram
// like any other network (the server applies WizardOS's own app keys) and lands on its QR code: no my.telegram.org
// step, no API ID form, never the red "This network uses installation settings". The rows follow popularity
// (WhatsApp first, Google Messages near the end), and a build without WizardOS's keys shows Telegram as Soon.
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
    const providers = [prov('whatsapp', 'WhatsApp', 'connected'), prov('telegram', 'Telegram', 'not_configured'), prov('twitter', 'X', 'not_configured'), prov('gmessages', 'Google Messages', 'not_configured'), {...prov('kakaotalk', 'KakaoTalk', 'unsupported'), supported: false}];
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
        // The real server: enable applies WizardOS's Telegram keys and the bridge comes up with its QR and phone flows.
        if (m[1] === 'telegram' && m[2] === 'enable') { Object.assign(providers[1], {state: 'disconnected', flows: [{id: 'qr', name: 'QR'}, {id: 'phone', name: 'Phone'}]}); return ok({enabled: true, network: 'telegram'}); }
        if (m[1] === 'telegram' && m[2] === 'start') return ok({login_id: 'l1', step_id: 'fi.mau.telegram.qr', type: 'display_and_wait', display_and_wait: {type: 'qr', data: 'tg://login?token=fixture'}});
        // The real wait step long-polls until the phone scans; hold it so the QR stays on screen.
        if (m[1] === 'telegram' && m[2] === 'step') { await new Promise(r => setTimeout(r, 20000)); return ok({type: 'complete'}); }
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
    const rows = await page.locator('.c-row').evaluateAll(rs => rs.map(r => r.dataset.network));
    assert.deepEqual(rows, ['whatsapp', 'telegram', 'twitter', 'gmessages', 'kakaotalk'], 'server order kept (popularity), Soon last');
    await page.getByRole('button', {name: 'Connect Telegram'}).click();
    await page.locator('.c-card[data-network=telegram]').waitFor({timeout: 5000});
    assert.equal(await page.getByText(/installation settings|my\.telegram\.org|API hash/i).count(), 0, 'no red error, no developer-keys step');
    assert.deepEqual(posted.filter(x => x.startsWith('telegram/')), ['telegram/enable'], 'Connect starts Telegram once');
    await page.screenshot({path: path.join(out, `telegram-card-${label}.png`)});
    await page.getByRole('button', {name: 'Show QR code'}).click();
    await page.locator('canvas.c-qr').first().waitFor({timeout: 5000});
    assert.equal(await page.getByText(/Unsupported|installation settings/i).count(), 0, 'QR step, no error');
    await page.screenshot({path: path.join(out, `telegram-qr-${label}.png`)});
    assert.deepEqual(errors, [], 'no page errors');
    summary.push(label);
    await ctx.close();
  }
  await browser.close();
  console.log('PASS telegram_add_tile_browser: ' + summary.join(', ') + ' · Connect starts Telegram and shows its QR code, popularity order, no red error');
})().catch(e => { console.error('FAIL', e); process.exit(1); });
