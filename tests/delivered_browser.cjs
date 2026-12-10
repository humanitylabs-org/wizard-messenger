// Issue 721 (switch delivered-ticks): my sent message shows a grey ✓✓ once it reached the contact's phone, then the
// read ✓✓ (blue) once they read it, the way WhatsApp does. With the switch off nothing changes (✓ until read).
// Usage: AGENT_STAGE_DIR=<dir> python tests/peer_read_stage.py <port>   (venv python, PYTHONPATH=.:tests; background)
//        AGENT_STAGE_DIR=<dir> SHELL_DIR=<wizard-ux>/web node tests/delivered_browser.cjs
// The stage replays the delivery answer the way the pinned bridges send it (the bridge bot's
// com.beeper.message_send_status with delivered_to_users) through the real UnifiedInbox.ingest. SHOTS=<dir> saves
// phone shots (before.png = switch off, after.png = switch on). BEFORE=1 only prints what it saw.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const BEFORE = process.env.BEFORE === '1', width = +(process.env.WIDTH || 412), phone = width < 600;
const sleep = ms => new Promise(r => setTimeout(r, ms));
const wa = st.chats['!wa-cleo'];
const control = (what, room, event) => fetch(st.control + '/' + what + '?room=' + encodeURIComponent(room) + '&event=' + encodeURIComponent(event)).then(r => r.json());

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({viewport: {width, height: 860}, isMobile: phone, hasTouch: phone, colorScheme: 'dark'});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  if (process.env.STATIC_DIR) await ctx.route(/\/(unified\.js|unified\.css|app\.js)(\?|$)/, route => {
    const file = path.basename(new URL(route.request().url()).pathname);
    return route.fulfill({status: 200, contentType: file.endsWith('.js') ? 'text/javascript' : 'text/css', body: fs.readFileSync(path.join(process.env.STATIC_DIR, file))});
  });
  await ctx.route('**/wizard-os-home/**', r => {
    const file = path.join(process.env.SHELL_DIR || '', 'core', path.basename(new URL(r.request().url()).pathname));
    return r.fulfill({status: 200, contentType: file.endsWith('.css') ? 'text/css' : 'text/javascript', body: fs.existsSync(file) ? fs.readFileSync(file) : ''});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const shot = async name => { if (process.env.SHOTS) await page.screenshot({path: path.join(process.env.SHOTS, name + '.png')}); };
  // Each outgoing line's tick: its text, and 'read' / 'delivered' from its class.
  const statuses = async () => page.locator('.u-message.outgoing').evaluateAll(els => els.map(e => {
    const ic = e.querySelector('.u-status-ic') || e.closest('.u-row')?.querySelector('.u-status-ic');
    if (!ic) return '';
    return ic.textContent + (ic.classList.contains('read') ? ' read' : ic.classList.contains('delivered') ? ' delivered' : '');
  }));
  const colours = async () => page.locator('.u-message.outgoing .u-status-ic').evaluateAll(els => els.map(e => getComputedStyle(e).color));
  const back = async () => { if (phone) { await page.getByRole('button', {name: 'Back'}).first().click(); await sleep(700); } };
  const until = async (want, ms = 5000) => { const end = Date.now() + ms; let got; while (Date.now() < end) { got = await statuses(); if (JSON.stringify(got) === JSON.stringify(want)) return got; await sleep(200); } return got; };
  const setSwitch = on => page.evaluate(async on => (await fetch('api/view/switches', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json', 'X-Wizard-Switch': '1'}, body: JSON.stringify({id: 'delivered-ticks', on})})).status, on);
  const open = async label => {
    const row = page.locator('.u-ml-row', {hasText: label}).first();
    await page.locator('.u-ml-row, .u-message').first().waitFor({timeout: 20000}); await sleep(800);
    if (!await row.isVisible()) await back(); // a reloaded phone page comes back in the last chat
    await row.waitFor({timeout: 20000});
    await row.evaluate(e => e.click()); await page.locator('.u-message.outgoing').first().waitFor({timeout: 10000}); await sleep(1200);
  };
  const seen = {};
  await page.goto(st.origin + '/');

  // 1. Switch off: Cleo's phone got my first line; it stays one ✓ (today's behaviour).
  await open('Cleo');
  await control('delivered', '!wa-cleo', wa.events[1]);
  seen.off = await until(['✓', '✓'], 2500);
  await shot('before');
  // 2. Switch on: the delivered line shows ✓✓ (grey), the newer one stays ✓, with the chat open.
  seen.switchOn = BEFORE ? 0 : await setSwitch(true);
  await page.reload(); await open('Cleo');
  seen.on = await statuses();
  // 3. Her phone gets my second line too, live: both ✓✓ grey within a few seconds.
  const t0 = Date.now(); await control('delivered', '!wa-cleo', wa.events[2]);
  seen.live = await until(['✓✓ delivered', '✓✓ delivered']); seen.liveMs = Date.now() - t0;
  seen.greyColours = await colours();
  await shot('after');
  // 4. She reads the first line: it turns read (blue) ✓✓, the second stays delivered.
  await control('read', '!wa-cleo', wa.events[1]);
  seen.readOne = await until(['✓✓ read', '✓✓ delivered']);
  seen.mixedColours = await colours();
  await shot('after-read');
  // 5. The app opens again later: the marks stay.
  await page.reload(); await open('Cleo');
  seen.reloaded = await statuses();
  // 6. Switch off again: back to today's ticks (read ✓✓, unread ✓).
  if (!BEFORE) await setSwitch(false);
  await page.reload(); await open('Cleo');
  seen.offAgain = await statuses();
  console.log(JSON.stringify(seen));
  await browser.close();
  if (BEFORE) return;
  assert.deepEqual(seen.off, ['✓', '✓'], 'switch off: delivered changes nothing');
  assert.equal(seen.switchOn, 200);
  assert.deepEqual(seen.on, ['✓✓ delivered', '✓'], 'switch on: the delivered line shows ✓✓, the other ✓');
  assert.deepEqual(seen.live, ['✓✓ delivered', '✓✓ delivered'], 'a live delivery shows with the chat open');
  assert.ok(seen.liveMs < 5000, 'within a few seconds');
  assert.deepEqual(seen.readOne, ['✓✓ read', '✓✓ delivered'], 'read stays distinct from delivered');
  assert.notEqual(seen.mixedColours[0], seen.mixedColours[1], 'read and delivered look different');
  assert.deepEqual(seen.reloaded, ['✓✓ read', '✓✓ delivered'], 'still there after the app opens again');
  assert.deepEqual(seen.offAgain, ['✓✓ read', '✓'], 'switch off: today\'s ticks again');
  assert.deepEqual(errors, []);
  console.log('ok delivered_browser');
})().catch(e => { console.error(e); process.exit(1); });
