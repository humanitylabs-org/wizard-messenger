// Issue 818 (switch unread-hold): hold the Unread tab for Mark all read, on Messenger's own bar (a browser tab, the
// desktop shell, a narrow window). Wizard's phone bar (WizardApp.tabs, wizard-ux) is tests/unread_hold_shell_browser.cjs.
// Stage: tests/unread_divider_stage.py (real ViewServer + UnifiedInbox store, 6 of 7 chats unread; incoming.json feeds a
// new message). Read POSTs change the stage's throw-away store, so start a fresh stage for each run.
//   AGENT_STAGE_DIR=<dir> python tests/unread_divider_stage.py <port>   (background)
//   AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web PLAYWRIGHT_MODULE=<playwright> node tests/unread_hold_browser.cjs [outdir]
// DESKTOP=1: a 1280 px window with a mouse (right-click, Shift+F10) instead of a 412 px phone (touch hold, Menu key).
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR;
if (!dir) { console.error('AGENT_STAGE_DIR is required'); process.exit(2); }
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const out = path.resolve(process.argv[2] || dir); fs.mkdirSync(out, {recursive: true});
const WEB = process.env.WIZARD_WEB_DIR, DESKTOP = !!process.env.DESKTOP;
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};
const nap = ms => new Promise(r => setTimeout(r, ms));

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({...(DESKTOP ? {viewport: {width: 1280, height: 800}} : {viewport: {width: 412, height: 860}, isMobile: true, hasTouch: true}), deviceScaleFactor: 2, colorScheme: 'dark'});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const f = WEB && path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
    return f && fs.existsSync(f) ? r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'text/plain', body: fs.readFileSync(f)}) : r.fulfill({status: 404, body: ''});
  });
  const page = await ctx.newPage(), errors = [], readAll = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('request', r => { if (r.url().endsWith('/api/unified/read-all')) readAll.push(r.url()); });
  const cdp = DESKTOP ? null : await ctx.newCDPSession(page);
  const unreadTab = () => page.locator('.u-ml-tab[data-tab=unread]');
  const state = () => page.evaluate(() => ({
    on: document.querySelector('.u-ml-tab.on')?.dataset.tab || '',
    menu: [...document.querySelectorAll('#u-overlay [role=menuitem]')].map(b => b.textContent.trim()),
    rows: [...document.querySelectorAll('#unified-inbox .u-ml-row')].filter(r => r.getBoundingClientRect().height > 0).length,
    unread: [...document.querySelectorAll('#unified-inbox .u-person')].filter(e => e.querySelector('.u-unread, .u-badge, .u-count') || e.classList.contains('unread')).length,
    badge: (n => n && !n.hidden ? n.textContent : '')(document.querySelector('.u-ml-tab[data-tab=unread] .u-ml-tab-n')),
  }));
  // A finger held on Unread for `ms`, then lifted (phone), or a right-click (desktop).
  const hold = async (ms = 800) => {
    const b = await unreadTab().boundingBox(), pt = [{x: b.x + b.width / 2, y: b.y + b.height / 2}];
    if (DESKTOP) { await page.mouse.click(pt[0].x, pt[0].y, {button: 'right'}); await nap(500); return state(); }
    await cdp.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: pt}); await nap(ms);
    const during = await state();
    await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []}); await nap(500);
    return during;
  };
  const tapAt = async l => { if (DESKTOP) await l.click(); else await l.tap(); await nap(400); };
  const away = async () => { await page.keyboard.press('Escape'); await nap(700); };
  const settingsMore = async () => {
    await tapAt(page.locator('.u-ml-pick')); await tapAt(page.locator('.u-fm-more'));
    await nap(400); const items = (await state()).menu; await away(); return items;
  };
  const flip = on => page.evaluate(async on => {
    const s = await (await fetch('api/view/session', {credentials: 'same-origin'})).json();
    const r = await fetch('api/view/switches', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json', 'X-Wizard-Switch': '1', 'X-Messenger-CSRF': s.result?.csrf_token || s.csrf_token}, body: JSON.stringify({id: 'unread-hold', on})});
    if (!r.ok) throw new Error('switch ' + r.status);
    document.dispatchEvent(new Event('visibilitychange'));
  }, on);

  await page.goto(st.origin + '/');
  await page.locator('.u-person').first().waitFor({timeout: 20000}); await nap(1500);
  const start = await state();
  assert.ok(start.unread >= 5, 'the stage starts with unread chats ' + JSON.stringify(start));

  // Switch off: a hold on Unread opens nothing and marks nothing; Mark all read is in Settings and more as before.
  let s0 = await hold(); await nap(300);
  assert.deepEqual(s0.menu, [], 'switch off: no menu on a hold');
  if (DESKTOP) await away();
  assert.equal((await state()).unread, start.unread);
  assert.ok((await settingsMore()).includes('Mark all read'), 'switch off: Mark all read stays in Settings and more');
  await tapAt(page.locator('.u-ml-tab[data-tab=all]'));

  await flip(true); await nap(1500);
  // Switch on: it left Settings and more (the hold carries it here).
  const more = await settingsMore();
  assert.ok(!more.includes('Mark all read') && more.includes('Settings'), 'switch on: Mark all read left Settings and more ' + JSON.stringify(more));
  // An active network filter (Filter ▴ > WhatsApp): the hold still clears every network.
  await tapAt(page.locator('.u-ml-pick')); await tapAt(page.locator('.u-fmenu .u-fm-micon[title="WhatsApp"]')); await away();
  const filtered = await state();
  // A tap still only selects Unread.
  await tapAt(unreadTab());
  let s1 = await state();
  assert.equal(s1.on, 'unread'); assert.deepEqual(s1.menu, []); assert.equal(s1.unread, filtered.unread, 'a tap marks nothing');
  // Hold (Unread already selected): the menu with Mark all read; holding and letting go marks nothing.
  const during = await hold();
  assert.deepEqual(during.menu, ['Mark all read'], 'the hold opens Mark all read ' + JSON.stringify(during));
  let s2 = await state(); assert.deepEqual(s2.menu, ['Mark all read'], 'still open after the release');
  assert.equal(s2.unread, filtered.unread, 'the hold itself marks nothing'); assert.equal(readAll.length, 0);
  await page.screenshot({path: path.join(out, (DESKTOP ? 'desktop' : 'phone') + '-unread-hold-menu.png')});
  // Dismissed: nothing changes.
  await away(); assert.deepEqual((await state()).menu, []); assert.equal(readAll.length, 0);
  // The keyboard: Menu key (phone run) or Shift+F10 (desktop run) on the focused Unread tab.
  await unreadTab().focus(); await page.keyboard.press(DESKTOP ? 'Shift+F10' : 'ContextMenu'); await nap(400);
  assert.deepEqual((await state()).menu, ['Mark all read'], 'the keyboard opens it too');
  await away();
  // From All (Unread not selected) too; picking Mark all read runs once and clears every chat, not only WhatsApp.
  await tapAt(page.locator('.u-ml-tab[data-tab=all]'));
  const s3 = await hold(); assert.deepEqual(s3.menu, ['Mark all read'], 'works from All too');
  if (!DESKTOP) assert.equal((await state()).on, 'all', 'the hold did not select Unread');
  await tapAt(page.getByRole('menuitem', {name: 'Mark all read'}));
  await page.locator('.u-toast', {hasText: 'marked read'}).waitFor({timeout: 5000});
  const toastText = await page.locator('.u-toast', {hasText: 'marked read'}).first().textContent();
  assert.equal(toastText, start.unread + ' chats marked read', 'inbox-wide: every unread chat');
  await nap(800); assert.equal(readAll.length, 1, 'one read-all call');
  await page.locator('.u-ml-pick').waitFor();
  await tapAt(page.locator('.u-ml-pick')); await tapAt(page.locator('.u-fmenu .u-fm-micon[title="WhatsApp"]')); await away(); // the filter off again
  await tapAt(page.locator('.u-ml-tab[data-tab=all]'));
  const cleared = await state(); assert.equal(cleared.unread, 0); assert.equal(cleared.badge, '0', 'the Unread count follows (Unread 0)');
  // Nothing unread: a hold offers nothing (it is a plain tap).
  const s4 = await hold(); assert.deepEqual(s4.menu, [], 'nothing to clear: no menu');
  if (DESKTOP) await away();
  // A message arriving afterwards is unread as usual.
  fs.writeFileSync(path.join(dir, 'incoming.json'), JSON.stringify({chat: 'cora', text: 'New after mark all read'}));
  await page.waitForFunction(() => [...document.querySelectorAll('#unified-inbox .u-person')].some(e => (e.querySelector('.u-unread, .u-badge, .u-count') || e.classList.contains('unread')) && e.textContent.includes('Cora')), null, {timeout: 40000});
  await tapAt(page.locator('.u-ml-tab[data-tab=all]'));
  assert.equal((await state()).unread, 1, 'the new message shows unread');
  assert.equal(readAll.length, 1);
  assert.deepEqual(errors, []);
  console.log('unread hold: ok (' + (DESKTOP ? 'desktop' : 'phone') + ', ' + start.unread + ' chats)');
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
