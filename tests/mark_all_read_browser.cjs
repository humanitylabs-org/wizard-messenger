// Issue 585 (switch mark-all-read): Mark all read in the chat list's ⋯ menu clears every unread chat at once.
// Stage: tests/unread_divider_stage.py (real ViewServer + UnifiedInbox store, 6 of 7 chats unread). Read POSTs go to
// the stage's throw-away store, so start a fresh stage for each run.
// AGENT_STAGE_DIR=<dir> python3 tests/unread_divider_stage.py <port> &  then
// AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web PLAYWRIGHT_MODULE=<playwright> node tests/mark_all_read_browser.cjs [outdir]
// DESKTOP=1 runs it in a 1280 px window instead of a 412 px phone.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR || path.join(require('node:os').tmpdir(), 'unread-stage');
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const out = path.resolve(process.argv[2] || dir); fs.mkdirSync(out, {recursive: true});
const WEB = process.env.WIZARD_WEB_DIR, DESKTOP = !!process.env.DESKTOP;
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({...(DESKTOP ? {viewport: {width: 1280, height: 800}} : {viewport: {width: 412, height: 860}, isMobile: true, hasTouch: true}), deviceScaleFactor: 2, colorScheme: 'dark'});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const u = new URL(r.request().url());
    if (!WEB) return r.continue({url: 'http://127.0.0.1:8796' + u.pathname});
    const f = path.join(WEB, u.pathname.replace(/^\/wizard-os-home\//, ''));
    if (!fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
    return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
  });
  const page = await ctx.newPage(), errors = [], answers = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('response', r => { if (r.url().endsWith('/api/unified/read-all')) r.json().then(j => answers.push(j)).catch(() => {}); });
  const tap = l => DESKTOP ? l.click() : l.tap();
  const boot = async () => { await page.locator('.u-person').first().waitFor({timeout: 20000}); await page.waitForTimeout(1500); };
  const unread = () => page.evaluate(() => [...document.querySelectorAll('.u-person')].filter(e => e.querySelector('.u-unread, .u-badge, .u-count') || e.classList.contains('unread')).length);
  const menu = async () => {
    await tap(page.locator('.u-inbox-more').first()); await page.waitForTimeout(700);
    const items = await page.getByRole('menuitem').allTextContents();
    return items.map(s => s.trim());
  };
  const closeMenu = async () => { await page.keyboard.press('Escape'); await page.waitForTimeout(600); };
  const setSwitch = on => page.evaluate(async on => (await fetch('api/view/switches', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Wizard-Switch': '1'}, body: JSON.stringify({id: 'mark-all-read', on})})).status, on);

  await page.goto(st.origin + '/'); await boot();
  const start = await unread();
  assert.ok(start >= 5, 'stage starts with unread chats (' + start + ')');

  // 1. Switch off: the menu is exactly as before and nothing is cleared.
  assert.equal(await setSwitch(false), 200);
  await page.reload(); await boot();
  let items = await menu();
  assert.ok(!items.includes('Mark all read'), 'off: no Mark all read in ' + JSON.stringify(items));
  await page.screenshot({path: path.join(out, 'mark-all-read-off.png')});
  await closeMenu();
  assert.equal(await unread(), start);

  // 2. Switch on: the item is there while something is unread; one tap clears every row and the box keeps it.
  assert.equal(await setSwitch(true), 200);
  await page.reload(); await boot();
  items = await menu();
  assert.ok(items.includes('Mark all read'), 'on: Mark all read in ' + JSON.stringify(items));
  await page.screenshot({path: path.join(out, 'mark-all-read-on.png')});
  await tap(page.getByRole('menuitem', {name: 'Mark all read'}));
  await page.locator('.u-toast', {hasText: 'marked read'}).waitFor({timeout: 5000});
  assert.equal(await page.locator('.u-toast', {hasText: 'marked read'}).first().textContent(), start + ' chats marked read');
  assert.equal(await unread(), 0, 'every row cleared at once');
  await page.waitForTimeout(800);
  assert.equal(answers.length, 1); assert.equal(answers[0].result.chats, start);
  await page.screenshot({path: path.join(out, 'mark-all-read-done.png')});

  // 3. A reload (or another device) reads the box: still nothing unread, and the item is gone with nothing left.
  await page.reload(); await boot();
  assert.equal(await unread(), 0, 'still read after a reload');
  items = await menu();
  assert.ok(!items.includes('Mark all read'), 'nothing unread: no item ' + JSON.stringify(items));
  await closeMenu();
  assert.deepEqual(errors, []);
  console.log('mark all read: ok (' + start + ' chats, ' + (DESKTOP ? 'desktop' : 'phone') + ')');
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
