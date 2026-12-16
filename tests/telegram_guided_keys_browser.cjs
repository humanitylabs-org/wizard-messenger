// Telegram on a build without WizardOS's own app keys (Miguel, 16 Dec 2026): a fresh box's empty Inbox > Connect an
// account > Telegram tile (a normal tile, not "Soon") opens the guided my.telegram.org setup; a wrong api_id/api_hash
// gets a friendly line and is never sent; good values are saved and Telegram's phone-number sign-in appears.
// Widths: phone 390, the onboarding docked pane (~460) and desktop 1280. Synthetic APIs and made-up keys only.
// node tests/telegram_guided_keys_browser.cjs [outdir]   (needs playwright via PLAYWRIGHT_MODULE)
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const L = require('../static/app.js');
const root = path.resolve(__dirname, '../static'), out = path.resolve(process.argv[2] || 'telegram-guided-shots');
fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const prov = (network, label, extra = {}) => ({network, label, supported: true, state: 'not_configured', flows: [], logins: [], ...extra});
const FAKE = {api_id: '1234567', api_hash: '0123456789abcdef0123456789abcdef'};  // made up, never sent to Telegram
(async () => {
  const browser = await chromium.launch(process.env.CHROMIUM ? {executablePath: process.env.CHROMIUM} : {}), summary = [];
  for (const [label, viewport] of [['390', {width: 390, height: 844}], ['docked-460', {width: 460, height: 900}], ['1280', {width: 1280, height: 860}]]) {
    const providers = [prov('whatsapp', 'WhatsApp'), prov('facebook', 'Facebook Messenger'), prov('instagram', 'Instagram DMs'),
      prov('telegram', 'Telegram', {needs_keys: true, message: 'Telegram asks each app for its own key.'}), prov('line', 'LINE'), prov('signal', 'Signal'),
      {...prov('kakaotalk', 'KakaoTalk'), supported: false, state: 'unsupported'}];
    const posted = [], saved = [];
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
      if (p === 'api/unified/people') return ok({people: [], seq: 5});
      if (p === 'api/unified/groups') return ok({groups: [], seq: 5});
      if (p === 'api/unified/connectors') return ok({providers});
      if (p === 'api/view/telegram/application') {
        const body = JSON.parse(req.postData() || '{}'); saved.push(body);
        // The real server (telegram_application.configure_application): first write starts the dormant bridge.
        Object.assign(providers[3], {state: 'disconnected', needs_keys: undefined, flows: [{id: 'qr', name: 'QR'}, {id: 'phone', name: 'Phone'}]});
        return ok({configured: true});
      }
      const m = /^api\/unified\/connectors\/([a-z]+)\/([a-z]+)$/.exec(p);
      if (m) {
        if (req.method() === 'POST') posted.push(m[1] + '/' + m[2]);
        if (m[1] === 'telegram' && m[2] === 'start') return ok({login_id: 'l1', step_id: 'fi.mau.telegram.phone', type: 'user_input', instructions: 'Enter your phone number', user_input: {fields: [{id: 'phone_number', type: 'phone_number', name: 'Phone number'}]}});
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
    // 1. Fresh box: empty Inbox > Connect an account > the tiles, in popularity order, Telegram a normal tile.
    await page.getByRole('button', {name: 'Connect an account'}).first().click();
    const tile = page.locator('.c-tile[data-network=telegram]');
    await tile.waitFor({timeout: 10000});
    const order = await page.locator('.c-add-grid .c-tile').evaluateAll(ts => ts.map(t => t.dataset.network));
    assert.deepEqual(order, ['whatsapp', 'facebook', 'instagram', 'telegram', 'line', 'signal', 'kakaotalk'], 'popularity order kept');
    assert.equal(await tile.evaluate(t => t.classList.contains('c-soon') || t.disabled), false, 'Telegram is not Soon');
    await page.screenshot({path: path.join(out, `1-tiles-${label}.png`)});
    // 2. Tap it: the guide.
    await tile.click();
    await page.locator('.c-tg-steps').waitFor({timeout: 5000});
    for (const words of [/about 2 minutes/, /its own key/, /API development tools/, /WizardOS/, /wizardos/, /Desktop/, /Create application/, /App api_id/, /App api_hash/, /ERROR/, /VPN/]) {
      assert.match(await page.locator('.c-tg-steps, .c-tg-why, .c-tg-tip').allInnerTexts().then(t => t.join('\n')), words);
    }
    const open = page.getByRole('link', {name: 'Open my.telegram.org'});
    assert.equal(await open.getAttribute('href'), 'https://my.telegram.org/auth');
    assert.equal(await open.getAttribute('target'), '_blank');
    assert.equal(await page.getByText(/Soon|installation settings/).count(), 0);
    assert.deepEqual(posted, [], 'the guide posts nothing (no enable)');
    // Nothing overflows sideways in the pane.
    const wide = await page.evaluate(() => { const r = document.querySelector('.c-tg-form').closest('section,.u-sheet,.u-ss,main') || document.body; return [r.scrollWidth, r.clientWidth]; });
    assert.ok(wide[0] <= wide[1] + 1, 'no sideways overflow ' + wide);
    await page.screenshot({path: path.join(out, `2-guide-${label}.png`), fullPage: true});
    await page.locator('.c-tg-form').scrollIntoViewIfNeeded();
    await page.screenshot({path: path.join(out, `2b-guide-form-${label}.png`)});
    // 3. Wrong formats: friendly lines, nothing sent.
    await page.locator('input[name=api_id]').fill('12ab');
    await page.locator('input[name=api_hash]').fill('not-a-hash');
    await page.getByRole('button', {name: 'Save and continue'}).click();
    await page.getByText(/only digits/).waitFor({timeout: 3000});
    await page.getByText(/32 letters and numbers \(0/).waitFor({timeout: 3000});
    assert.equal(saved.length, 0, 'bad values never sent');
    assert.equal(await page.locator('.c-tg-form .error, .c-problem').count(), 0, 'no red error');
    await page.locator('.c-tg-form').scrollIntoViewIfNeeded();
    await page.screenshot({path: path.join(out, `3-bad-input-${label}.png`)});
    // 4. Good (made-up) keys: saved, then Telegram's phone-number sign-in.
    await page.locator('input[name=api_id]').fill(' ' + FAKE.api_id + ' ');
    await page.locator('input[name=api_hash]').fill(FAKE.api_hash);
    assert.equal(await page.getByText(/only digits/).isVisible(), false, 'line clears once the value is right');
    await page.getByRole('button', {name: 'Save and continue'}).click();
    await page.locator('.c-card, form').filter({has: page.locator('input[type=tel], [name=phone_number], .u-phone, select')}).first().waitFor({timeout: 10000});
    assert.deepEqual(saved, [FAKE], 'keys saved once, trimmed');
    assert.deepEqual(posted.filter(x => x.endsWith('/start')), ['telegram/start'], 'phone sign-in started');
    await page.getByText(/Enter your phone number/).waitFor({timeout: 5000});
    await page.screenshot({path: path.join(out, `4-phone-step-${label}.png`)});
    assert.deepEqual(errors, [], 'no page errors');
    summary.push(label);
    await ctx.close();
  }
  await browser.close();
  console.log('PASS telegram_guided_keys_browser: ' + summary.join(', ') + ' · tile > guide > bad input > good input > phone-number step');
})().catch(e => { console.error('FAIL', e); process.exit(1); });
