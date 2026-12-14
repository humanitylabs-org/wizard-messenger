// Issue 804: on a phone, a tap outside the who-reacted names (the Reactions sheet, or the small floating names box)
// only closes them: no message menu or other pop-up opens, and the next tap works normally. Back closes them without
// leaving the chat. Desktop keeps its hover names, right-click sheet and click-to-toggle.
// On a fresh pickers stage (real ViewServer + UnifiedInbox, one Telegram chat Zoe):
//   AGENT_STAGE_DIR=<dir> python tests/pickers_stage.py <port>   (background)
//   AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web VIEWPORT=phone|desktop node tests/reactor_outside_tap_browser.cjs
// SHOTS=<dir> writes screenshots.
const pw = require(process.env.PLAYWRIGHT_MODULE || 'playwright'), engine = pw[process.env.BROWSER || 'chromium'];
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR;
if (!dir) { console.error('AGENT_STAGE_DIR is required'); process.exit(2); }
const WEB = process.env.WIZARD_WEB_DIR;
if (!WEB) { console.error('WIZARD_WEB_DIR is required (the shared emoji set)'); process.exit(2); }
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const SHOTS = process.env.SHOTS; if (SHOTS) fs.mkdirSync(SHOTS, {recursive: true});
const PHONE = (process.env.VIEWPORT || 'desktop') === 'phone';
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png'};
const reactionSends = () => fs.readFileSync(st.sends, 'utf8').split('\n').filter(Boolean).map(l => JSON.parse(l))
  .filter(x => /\/send\/m\.reaction\/|\/redact\//.test(x.path));

(async () => {
  const browser = await engine.launch();
  const ctx = await browser.newContext(PHONE ? {viewport: {width: 412, height: 860}, isMobile: true, hasTouch: true, deviceScaleFactor: 2} : {viewport: {width: 1280, height: 860}});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const f = path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
    return fs.existsSync(f) ? r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'text/plain', body: fs.readFileSync(f)}) : r.fulfill({status: 404, body: ''});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const shot = async name => { if (SHOTS) await page.screenshot({path: path.join(SHOTS, (PHONE ? 'phone-' : 'desktop-') + name + '.png')}); };
  const ui = () => page.evaluate(() => ({
    names: [...document.querySelectorAll('.u-reactor-tooltip')].filter(t => !t.hidden).length,
    sheet: document.querySelector('.u-overlay .u-sheet')?.getAttribute('aria-label') || null,
    menu: !!document.querySelector('.u-menu'), chat: !!document.querySelector('.u-thread-body .u-message')}));
  const quiet = async (msg) => { await page.waitForTimeout(600); assert.deepEqual(await ui(), {names: 0, sheet: null, menu: false, chat: true}, msg); };
  const chip = () => page.locator('.u-thread-body .u-react').first();
  const bubble = () => page.locator('.u-thread-body .u-message').first();
  const tapAt = async (x, y) => { await page.touchscreen.tap(x, y); };
  const centre = async loc => { const b = await loc.boundingBox(); return [b.x + b.width / 2, b.y + b.height / 2]; };
  async function hold(loc) {
    const [x, y] = await centre(loc), cdp = await ctx.newCDPSession(page);
    await cdp.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: [{x, y}]}); await page.waitForTimeout(600);
    await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []}); await cdp.detach();
  }

  await page.goto(st.origin + '/');
  await page.locator('.u-person', {hasText: 'Zoe'}).first().waitFor({timeout: 20000});
  if (PHONE) await page.locator('.u-person', {hasText: 'Zoe'}).first().tap(); else await page.locator('.u-person', {hasText: 'Zoe'}).first().click();
  await bubble().waitFor(); await page.waitForTimeout(500);
  // My own 👍 on Zoe's message (from the message menu, as a person would).
  if (PHONE) await bubble().tap(); else await bubble().click({button: 'right'});
  await page.locator('.u-menu .u-quick').waitFor(); await page.waitForTimeout(400);
  const pick = page.locator('.u-menu .u-quick .u-qr-btn:not(.more)', {hasText: '👍'}).first();
  if (PHONE) await pick.tap(); else await pick.click();
  await chip().waitFor(); await page.waitForTimeout(500);
  // Leave and reopen the chat, so the reaction is an old one like on a real box (no freshly painted chip).
  if (PHONE) {
    await page.evaluate(() => window.MessengerUnified.back()); await page.waitForTimeout(400);
    await page.locator('.u-person', {hasText: 'Zoe'}).first().tap(); await chip().waitFor(); await page.waitForTimeout(800);
  }

  if (PHONE) {
    // 1/2. Tap the chip: the Reactions sheet shows who reacted. One tap outside it (on the dimmed chat above, where the
    // message is) closes it and nothing else: no floating names come back, no menu opens.
    for (const [open, how] of [[() => chip().tap(), 'tap'], [() => hold(chip()), 'hold']]) {
      await open(); await page.locator('.u-reactor-list').waitFor(); await page.waitForTimeout(300);
      assert.equal((await ui()).sheet, 'Reactions', how + ' opens the sheet');
      if (how === 'tap') await shot('sheet-open');
      const [bx, by] = await centre(bubble()); await tapAt(bx, Math.max(90, by - 200));
      await quiet('first outside tap after ' + how + ' only closes the sheet');
      if (how === 'tap') await shot('after-outside-tap');
    }
    // A second tap then works normally: the message opens its menu.
    await bubble().tap(); await page.locator('.u-menu').waitFor({timeout: 5000});
    await page.evaluate(() => window.MessengerUnified.back()); await page.waitForTimeout(400);
    console.log('ok sheet: outside tap closes it alone, next tap works');

    // 1. The floating names (keyboard focus on a touchscreen): a finger on a bubble, empty thread or the composer
    // closes them, and that tap does nothing else.
    for (const where of ['bubble', 'empty', 'composer']) {
      await chip().evaluate(b => b.blur()); await page.keyboard.press('Shift'); await chip().focus(); await page.waitForTimeout(200);
      assert.equal((await ui()).names, 1, 'keyboard focus shows the names (' + where + ')');
      if (where === 'bubble') { const b = await bubble().boundingBox(); await tapAt(b.x + 12, b.y + 8); }
      else if (where === 'empty') await tapAt(206, 200);
      else { const b = await page.locator('.u-composer textarea').boundingBox(); await tapAt(b.x + 30, b.y + b.height / 2); }
      await quiet('outside tap on ' + where + ' only closes the names');
      assert.notEqual(await page.evaluate(() => document.activeElement?.tagName), 'TEXTAREA', 'the composer tap was consumed');
    }
    console.log('ok floating names: outside tap closes them alone');

    // 3. Back closes the names / sheet and stays in the chat.
    await chip().tap(); await page.locator('.u-reactor-list').waitFor();
    assert.equal(await page.evaluate(() => window.MessengerUnified.back()), true); await quiet('Back closes the sheet, chat stays');
    await chip().evaluate(b => b.blur()); await page.keyboard.press('Shift'); await chip().focus(); await page.waitForTimeout(200); assert.equal((await ui()).names, 1);
    assert.equal(await page.evaluate(() => window.MessengerUnified.back()), true); await quiet('Back closes the names, chat stays');
    console.log('ok Back closes names and sheet in the chat');
  } else {
    // 4. Desktop unchanged: hover shows the names, leaving hides them, a click toggles my reaction, right-click opens the sheet.
    await chip().hover(); await page.waitForTimeout(300); assert.equal((await ui()).names, 1, 'hover shows names');
    await shot('hover-names');
    await page.mouse.move(640, 120); await page.waitForTimeout(300); assert.equal((await ui()).names, 0, 'leaving hides names');
    await chip().click({button: 'right'}); await page.locator('.u-reactor-list').waitFor();
    assert.equal(await page.evaluate(() => window.MessengerUnified.back()), true); await page.waitForTimeout(300);
    assert.equal((await ui()).sheet, null, 'Back closes the sheet');
    const before = reactionSends().length;
    await chip().click(); await page.waitForTimeout(800);
    assert.equal(reactionSends().length, before + 1, 'a click on the chip still toggles my reaction');
    assert.equal(await page.locator('.u-thread-body .u-react').count(), 0, 'my 👍 is taken back');
    console.log('ok desktop hover, right-click and click-to-toggle unchanged');
  }
  assert.deepEqual(errors.filter(e => !/ResizeObserver loop/.test(e)), []);
  await browser.close();
  console.log('PASS', PHONE ? 'phone' : 'desktop');
})().catch(e => { console.error(e); process.exit(1); });
