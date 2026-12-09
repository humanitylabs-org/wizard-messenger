// Issue 715: my sent messages never show ✓✓ once the other person read them.
// Usage: AGENT_STAGE_DIR=<dir> python tests/peer_read_stage.py <port>   (venv python, PYTHONPATH=.:tests; background)
//        AGENT_STAGE_DIR=<dir> SHELL_DIR=<wizard-ux>/web node tests/peer_read_browser.cjs
// The stage replays the contact's read receipt the way the pinned bridges send it (their ghost's m.read on our
// event) through the real UnifiedInbox.ephemeral. SHOTS=<dir> saves phone shots. BEFORE=1 only prints what it saw
// (for the code before the fix, STATIC_DIR=<old static> and an old box).
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const BEFORE = process.env.BEFORE === '1', width = +(process.env.WIDTH || 412), phone = width < 600;
const sleep = ms => new Promise(r => setTimeout(r, ms));
const wa = st.chats['!wa-cleo'], tg = st.chats['!tg-dev'];
const read = (room, event) => fetch(st.control + '/read?room=' + encodeURIComponent(room) + '&event=' + encodeURIComponent(event)).then(r => r.json());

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
  const ticks = async () => page.locator('.u-message.outgoing').evaluateAll(els => els.map(e => [e.textContent.replace(/\s+/g, ' ').trim().split(' ').slice(0, 4).join(' '), (e.querySelector('.u-status-ic') || e.closest('.u-row')?.querySelector('.u-status-ic'))?.textContent || '']));
  const statuses = async () => (await ticks()).map(t => t[1]);
  const back = async () => { if (phone) { await page.getByRole('button', {name: 'Back'}).first().click(); await sleep(700); } };
  const until = async (want, ms = 5000) => { const end = Date.now() + ms; let got; while (Date.now() < end) { got = await statuses(); if (JSON.stringify(got) === JSON.stringify(want)) return got; await sleep(200); } return got; };
  const open = async label => {
    const row = page.locator('.u-ml-row', {hasText: label}).first();
    await page.locator('.u-ml-row, .u-message').first().waitFor({timeout: 20000}); await sleep(800);
    if (!await row.isVisible()) await back(); // a reloaded phone page comes back in the last chat
    await row.waitFor({timeout: 20000});
    await row.evaluate(e => e.click()); await page.locator('.u-message.outgoing').first().waitFor({timeout: 10000}); await sleep(1200);
  };
  const seen = {};
  await page.goto(st.origin + '/');

  // 1. Cleo (WhatsApp) has not read yet: one ✓ on both of my lines.
  await open('Cleo');
  seen.unread = await statuses();
  // 2. Cleo reads my last line in WhatsApp: both turn ✓✓ within a few seconds, with the chat open.
  const t0 = Date.now(); await read('!wa-cleo', wa.events[2]);
  seen.live = await until(['✓✓', '✓✓']); seen.liveMs = Date.now() - t0;
  await shot(BEFORE ? 'before-open' : 'after-open');
  // 3. Leave and come back: still ✓✓ (the box remembers who read what).
  await back(); await open('Dev');
  // 4. Telegram, read up to my first line only: that one ✓✓, the newer one ✓.
  await read('!tg-dev', tg.events[1]);
  seen.telegram = await until(['✓✓', '✓']);
  await back(); await open('Cleo');
  seen.reopened = await statuses();
  // 5. A fresh page (the app opened again later): still ✓✓.
  await page.reload(); await open('Cleo');
  seen.reloaded = await statuses();
  await shot(BEFORE ? 'before' : 'after');
  // 6. A read that arrived while the chat was closed shows when it opens.
  await back(); await page.reload();
  await read('!tg-dev', tg.events[2]);
  await open('Dev');
  seen.whileClosed = await statuses();
  console.log(JSON.stringify(seen));
  await browser.close();
  if (BEFORE) return;
  assert.deepEqual(seen.unread, ['✓', '✓'], 'nothing read yet: one tick');
  assert.deepEqual(seen.live, ['✓✓', '✓✓'], 'read in WhatsApp: ✓✓ with the chat open');
  assert.ok(seen.liveMs < 5000, 'within a few seconds');
  assert.deepEqual(seen.telegram, ['✓✓', '✓'], 'Telegram: read up to the first line only');
  assert.deepEqual(seen.reopened, ['✓✓', '✓✓'], 'still ✓✓ after leaving and opening the chat again');
  assert.deepEqual(seen.reloaded, ['✓✓', '✓✓'], 'still ✓✓ after the app opens again');
  assert.deepEqual(seen.whileClosed, ['✓✓', '✓✓'], 'a read that came while the chat was closed shows on open');
  assert.deepEqual(errors, []);
  console.log('ok peer_read_browser');
})().catch(e => { console.error(e); process.exit(1); });
