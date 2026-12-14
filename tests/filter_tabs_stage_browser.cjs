// Issue 807 (switch filter-tabs) on a real box server: the + saves the filter on screen as a tab, the box keeps it, and
// another device (a fresh browser) shows the same tab; switch off: no + and no saved tabs.
// On a fresh pickers stage (real ViewServer + UnifiedInbox: Telegram chat Zoe, WhatsApp chat Bram):
//   AGENT_STAGE_DIR=<dir> python tests/pickers_stage.py <port>   (background)
//   AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web node tests/filter_tabs_stage_browser.cjs
const pw = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR;
if (!dir) { console.error('AGENT_STAGE_DIR is required'); process.exit(2); }
const WEB = process.env.WIZARD_WEB_DIR;
if (!WEB) { console.error('WIZARD_WEB_DIR is required (the shell files Messenger loads)'); process.exit(2); }
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png'};
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));

(async () => {
  const browser = await pw.chromium.launch();
  const open = async () => {
    const ctx = await browser.newContext({viewport: {width: 412, height: 860}, isMobile: true, hasTouch: true});
    await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
    await ctx.route('**/wizard-os-home/**', r => {
      const f = path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
      return fs.existsSync(f) ? r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'text/plain', body: fs.readFileSync(f)}) : r.fulfill({status: 404, body: ''});
    });
    const page = await ctx.newPage(), errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await page.goto(st.origin + '/');
    await page.locator('.u-person', {hasText: 'Bram'}).first().waitFor({timeout: 20000});
    await page.waitForTimeout(1500);
    return {ctx, page, errors};
  };
  const flip = (page, on) => page.evaluate(async on => {
    const s = await (await fetch('api/view/session', {credentials: 'same-origin'})).json();
    const csrf = s.result?.csrf_token || s.csrf_token;
    const r = await fetch('api/view/switches', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json', 'X-Wizard-Switch': '1', 'X-Messenger-CSRF': csrf}, body: JSON.stringify({id: 'filter-tabs', on})});
    if (!r.ok) throw new Error('switch ' + r.status);
    document.dispatchEvent(new Event('visibilitychange'));
  }, on);
  const tabs = page => page.evaluate(() => [...document.querySelectorAll('.u-ml-tabs .u-ml-tab')].filter(b => !b.hidden && b.getClientRects().length).map(b => b.dataset.tab === 'add' ? '+' : b.querySelector('.u-ml-tab-text').textContent));
  const rows = page => page.evaluate(() => [...document.querySelectorAll('.u-list .u-ml-row strong')].map(n => n.textContent));
  try {
    let a = await open();
    assert.deepEqual(await tabs(a.page), ['All', 'Unread', 'Filter'], 'switch off: today\'s bar');
    await flip(a.page, true); await a.page.waitForTimeout(1500);
    assert.deepEqual(await tabs(a.page), ['All', 'Unread', 'Filter', '+']);
    // Filter ▴ > WhatsApp, then +: a "WhatsApp" tab.
    await a.page.locator('.u-ml-pick').click(); await a.page.waitForTimeout(300);
    await a.page.locator('.u-fmenu .u-fm-row', {hasText: 'WhatsApp'}).click(); await a.page.waitForTimeout(300);
    await a.page.mouse.click(200, 100); await a.page.waitForTimeout(700); // (an outside tap's click is eaten for 400 ms)
    await a.page.locator('.u-ml-add').click(); await a.page.waitForTimeout(800);
    assert.deepEqual(await tabs(a.page), ['All', 'Unread', 'WhatsApp', 'Filter', '+']);
    const kept = await a.page.evaluate(async () => (await (await fetch('api/unified/inbox-tabs', {credentials: 'same-origin'})).json()));
    assert.deepEqual(kept.result.tabs.map(t => [t.name, t.nets, t.kind]), [['WhatsApp', ['whatsapp'], 'all']], JSON.stringify(kept));
    assert.deepEqual(a.errors, []); await a.ctx.close();
    // Another device: the tab is there; tapping All then the tab shows only the WhatsApp chat.
    const b = await open();
    assert.deepEqual(await tabs(b.page), ['All', 'Unread', 'WhatsApp', 'Filter', '+']);
    await b.page.locator('.u-ml-tab[data-tab=all]').click(); await b.page.waitForTimeout(300);
    assert.deepEqual((await rows(b.page)).sort(), ['Bram', 'Zoe']);
    await b.page.locator('.u-ml-own', {hasText: 'WhatsApp'}).click(); await b.page.waitForTimeout(300);
    assert.deepEqual(await rows(b.page), ['Bram']);
    await flip(b.page, false); await b.page.waitForTimeout(1500);
    // (the WhatsApp filter itself stays on: Filter ▴ names it, as before the switch)
    assert.deepEqual(await b.page.evaluate(() => [...document.querySelectorAll('.u-ml-tabs .u-ml-tab')].map(t => t.dataset.tab)), ['all', 'unread', 'filter'], 'switch off again: no + and no saved tabs');
    assert.deepEqual(b.errors, []); await b.ctx.close();
    console.log('filter tabs on a real box server: saved, kept on the box, shown on another device, gone when off');
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
