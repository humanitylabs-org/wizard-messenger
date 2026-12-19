// Issue 912: Messenger's browser journey on this device's copy (wizard-ux WizOffline offline kit, replica messenger-).
// Staged by tests/offline_stage.py (real ViewServer + UnifiedInbox, 8 made-up chats). Phone size (412 px), Chromium:
//  1. first open saves the list and every recent chat's messages on the device, and the offline worker takes control;
//  2. a message that arrives while the page is open is on the device before its chat is opened;
//  3. a message that arrived while Messenger was closed: the newer preview makes it download in the background, and
//     opening that chat shows it in the first frame while the box is slowed to 4 s (no load step);
//  4. airplane mode: a cold reload shows the saved list within 1 s with the calm offline line, no Connecting screen,
//     and a saved chat opens with its history; Back returns to the list; minutes offline keep the saved chats;
//     After a locked answer a cold open paints nothing until the box answers again;
//  5. another owner's copy is dropped and their offline shell starts again; sign-out (Lock) clears the device copy, the offline caches and the worker,
//     and an offline reload then shows no chats;
//  6. desktop, wide (1440) and narrow (900) windows opened online only once: the same saved list and offline line.
// AGENT_STAGE_DIR=<dir> python3 tests/offline_stage.py <port> &  then  node tests/offline_browser.cjs
// WIZARD_WEB_DIR=<wizard-ux>/web serves the shell's /wizard-os-home/ files. SHOTS=<dir> saves phone screenshots.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert'), fs = require('node:fs'), path = require('node:path');
const dir = process.env.AGENT_STAGE_DIR, SHOTS = process.env.SHOTS, WEB = process.env.WIZARD_WEB_DIR;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const KEY = 'messenger-unified-cache-v2';
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.json': 'application/json', '.svg': 'image/svg+xml'};
const sleep = ms => new Promise(r => setTimeout(r, ms));
const inject = (chat, body) => fs.appendFileSync(st.inject, JSON.stringify({chat, body}) + '\n');
const saved = page => page.evaluate(k => JSON.parse(localStorage.getItem(k) || 'null'), KEY);
async function until(what, fn, ms = 15000) {
  const end = Date.now() + ms;
  for (;;) { const v = await fn(); if (v) return v; if (Date.now() > end) throw new Error('timed out: ' + what); await sleep(150); }
}
const savedHas = async (page, text) => { const c = await saved(page); return !!c && Object.values(c.threads || {}).some(t => t.messages.some(m => (m.original ?? m.text) === text)); };
const row = (page, name) => page.locator('.u-person').filter({has: page.getByText(name, {exact: true})}).first();
const results = [], airplane = new Set();
const offline = async (c, on) => { if (on) airplane.add(c); else airplane.delete(c); await c.setOffline(on); };
const ok = (name, cond, detail = '') => { results.push({name, ok: !!cond, detail}); console.log((cond ? 'PASS ' : 'FAIL ') + name + (detail ? '  ' + detail : '')); };

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({viewport: {width: 412, height: 915}, deviceScaleFactor: 1, isMobile: true, hasTouch: true});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  // The Wizard's shared files (app client, kit) from a wizard-ux checkout, as the box's /wizard-os-home/ serves them.
  // Routed requests still honour airplane mode, so offline only the worker's saved copies answer.
  await ctx.route('**/wizard-os-home/**', r => {
    if (airplane.has(ctx)) return r.abort('internetdisconnected'); // a routed answer must not outlive airplane mode
    const f = path.join(WEB || '/nonexistent', new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
    if (!WEB || !fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
    return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
  });
  await ctx.addInitScript(() => {
    window.__t = {};
    const look = () => { if (!window.__t.row && document.querySelector('.u-person')) window.__t.row = performance.now(); };
    new MutationObserver(look).observe(document, {childList: true, subtree: true});
  });
  const errors = [];
  let page = await ctx.newPage(); page.on('pageerror', e => errors.push(e.message));
  try {
    // 1. First open.
    await page.goto(st.origin + '/');
    await row(page, 'Friend 1').waitFor({timeout: 30000});
    const controlled = await until('offline worker', () => page.evaluate(() => !!navigator.serviceWorker?.controller), 20000).catch(() => false);
    ok('offline worker controls the page (messenger- shell cached)', controlled && await page.evaluate(async () => (await caches.keys()).some(k => k.startsWith('messenger-shell-'))));
    const all = await until('all chats saved', async () => { const c = await saved(page); return c && Object.keys(c.threads || {}).length >= st.chats && c; }).catch(() => null);
    ok('first open keeps every recent chat on the device', !!all, all ? Object.keys(all.threads).length + ' chats, ' + Object.values(all.threads).reduce((n, t) => n + t.messages.length, 0) + ' messages' : '');

    // 2. A message while the page is open: on the device before the chat is opened.
    inject(6, 'live while open 912');
    ok('a new message is downloaded before its chat is opened', await until('live saved', () => savedHas(page, 'live while open 912')).catch(() => false));

    // 3. A message that arrived while Messenger was closed (the phone idle).
    await page.close();
    inject(4, 'arrived while away 912');
    await sleep(800);
    page = await ctx.newPage(); page.on('pageerror', e => errors.push(e.message));
    await page.goto(st.origin + '/');
    await until('newer preview', async () => (await row(page, 'Friend 5').textContent().catch(() => '')).includes('arrived while away 912'));
    ok('the newer preview downloads that chat in the background', await until('away saved', () => savedHas(page, 'arrived while away 912')).catch(() => false));
    await page.route('**/api/unified/people/**', async r => { await sleep(4000); await r.continue().catch(() => {}); });
    const t0 = Date.now(); await row(page, 'Friend 5').click();
    await page.getByText('arrived while away 912', {exact: true}).last().waitFor({timeout: 3000}).catch(() => {});
    const shownIn = Date.now() - t0;
    ok('opening it shows the new message at once (box slowed to 4 s)', shownIn < 1000, shownIn + ' ms');
    await page.unroute('**/api/unified/people/**');
    await page.evaluate(() => window.MessengerUnified.back());
    await row(page, 'Friend 5').waitFor({timeout: 3000});

    // 3b. The tester's reopen race: every box call 300 ms away (an ordinary phone link) and chat downloads 4 s away, so
    // only the reopen's catch-up can bring the message. Tapped the moment the newer preview shows, the chat's first
    // frame already has the new message (the preview and its messages arrive in one answer).
    await sleep(600); // the copy is saved 400 ms after the last change
    await page.close();
    inject(6, 'reopen race 912');
    await sleep(800);
    page = await ctx.newPage(); page.on('pageerror', e => errors.push(e.message));
    await page.route('**/api/**', async r => { await sleep(/\/api\/unified\/people\//.test(r.request().url()) ? 4000 : 300); await r.continue().catch(() => {}); });
    await page.goto(st.origin + '/');
    await until('race preview', async () => (await row(page, 'Friend 7').textContent().catch(() => '')).includes('reopen race 912'), 15000);
    await row(page, 'Friend 7').click();
    const firstFrame = await page.evaluate(() => new Promise(done => requestAnimationFrame(() => done([...document.querySelectorAll('.u-thread-body .u-row')].some(el => el.textContent.includes('reopen race 912'))))));
    ok('reopen: tapped as the newer preview shows, the first frame has the new message (300 ms link)', firstFrame);
    await page.unroute('**/api/**');
    await page.evaluate(() => window.MessengerUnified.back());
    await row(page, 'Friend 7').waitFor({timeout: 3000});
    if (SHOTS) await page.screenshot({path: path.join(SHOTS, 'online.png')});

    // 4. Airplane mode, cold reload.
    await offline(ctx, true);
    await page.reload({waitUntil: 'commit'}).catch(() => {});
    await row(page, 'Friend 1').waitFor({timeout: 5000}).catch(() => {});
    const first = await page.evaluate(() => window.__t.row || null).catch(() => null);
    ok('offline: the saved chat list shows within 1 s', first !== null && first < 1000, first === null ? 'never' : Math.round(first) + ' ms after navigation');
    await page.waitForTimeout(2500);
    const look = await page.evaluate(() => ({gate: !document.getElementById('gate')?.hidden, line: document.getElementById('offline-line')?.hidden === false ? document.getElementById('offline-line').textContent : '', rows: document.querySelectorAll('.u-person').length}));
    ok('offline: no Connecting screen, a calm offline line instead', !look.gate && /Offline/.test(look.line) && look.rows >= st.chats, JSON.stringify(look));
    const said = await page.evaluate(() => document.getElementById('activity-announcement')?.textContent || '');
    ok('offline: screen readers hear no Reconnecting over the saved chats', !/restarting|reconnecting|opening/i.test(said), JSON.stringify(said));
    if (SHOTS) await page.screenshot({path: path.join(SHOTS, 'offline.png')});
    await row(page, 'Friend 3').click();
    if (SHOTS) await page.waitForTimeout(400).then(() => page.screenshot({path: path.join(SHOTS, 'offline-chat.png')}));
    const history = await page.getByText('lunch tomorrow?', {exact: true}).last().waitFor({timeout: 2000}).then(() => true, () => false);
    ok('offline: a saved chat opens with its history', history);
    await page.waitForTimeout(300);
    const clear = await page.evaluate(() => {
      const line = document.getElementById('offline-line').getBoundingClientRect(), bubbles = [...document.querySelectorAll('.u-timeline .u-row')];
      const last = bubbles.at(-1)?.getBoundingClientRect();
      return !!last && (last.bottom <= line.top || last.top >= line.bottom);
    });
    ok('offline: the offline line covers no message', clear);
    ok('offline: earlier messages say they need a connection (no endless loading line)', await page.getByText('Earlier messages need a connection').isVisible().catch(() => false));
    const backTaken = await page.evaluate(() => window.WizardApp?.back ? !!window.__wizardCloseOverlay?.() : null);
    await page.waitForTimeout(400);
    ok('offline: the phone Back closes the chat and returns to the list', backTaken === true && await row(page, 'Friend 3').isVisible().catch(() => false) && !(await page.locator('.u-thread-body').isVisible().catch(() => false)), 'Back taken: ' + backTaken);

    // 4a. Minutes with no box: past the quick retries the saved chats stay (no "Couldn't reach Messages" card).
    await page.clock.install();
    await page.reload({waitUntil: 'commit'}).catch(() => {});
    await row(page, 'Friend 1').waitFor({timeout: 5000}).catch(() => {});
    for (let i = 0; i < 160; i++) { await page.clock.runFor(6000); await sleep(60); } // each retry waits on a few timers
    const longer = await page.evaluate(() => ({gate: !document.getElementById('gate')?.hidden, rows: document.querySelectorAll('.u-person').length, line: document.getElementById('offline-line')?.hidden === false}));
    ok('offline for minutes: the saved chats stay, retries carry on behind them', !longer.gate && longer.rows >= st.chats && longer.line, JSON.stringify(longer));

    // 4b. After a locked answer (a passphrase Messages after a restart) a cold open paints nothing until it is unlocked.
    await page.evaluate(() => localStorage.setItem('messenger.lockedSeen', '1'));
    await page.reload().catch(() => {}); await page.waitForTimeout(2000);
    const lockedRows = await page.evaluate(() => document.querySelectorAll('.u-person').length).catch(() => -1);
    ok('offline after a locked answer: saved chats are not shown before unlocking', lockedRows === 0, lockedRows + ' rows');

    // 5. Owner change, then sign-out.
    await offline(ctx, false);
    await page.reload(); await row(page, 'Friend 1').waitFor({timeout: 15000});
    ok('unlocked (the box answered): saved chats paint again on the next open', !(await page.evaluate(() => localStorage.getItem('messenger.lockedSeen'))));
    const owner = (await until('owner noted', async () => (await saved(page))?.owner, 8000).catch(() => '')) || '';
    await page.evaluate(k => { const c = JSON.parse(localStorage.getItem(k)); c.owner = 'someone-else'; c.lists.people.unshift({...c.lists.people[0], id: 'other-owner-chat', display_name: 'Not mine 912'}); localStorage.setItem(k, JSON.stringify(c)); }, KEY);
    await page.reload(); await row(page, 'Friend 1').waitFor({timeout: 15000});
    await until('owner swap', async () => (await saved(page))?.owner === owner, 8000).catch(() => {});
    const after = await saved(page);
    ok("another owner's copy is dropped", !!owner && after?.owner === owner && !JSON.stringify(after).includes('Not mine 912'), 'owner ' + (owner ? 'set' : 'missing'));
    const reshell = await until('worker again', () => page.evaluate(async () => (await navigator.serviceWorker.getRegistrations()).length > 0 && (await caches.keys()).some(k => k.startsWith('messenger-shell-'))), 15000).catch(() => false);
    ok('after the owner change the new owner gets an offline shell again (no reload)', reshell);
    await page.evaluate(() => window.MessengerUnified.signout(true));
    const cleared = await until('cleared', () => page.evaluate(async k => !localStorage.getItem(k) && !(await caches.keys()).some(n => n.startsWith('messenger-')) && !(await navigator.serviceWorker.getRegistrations()).length, KEY), 8000).catch(() => false);
    ok('sign-out clears the device copy, the offline caches and the worker', cleared);
    // Signed in again on the same page: the offline shell comes back without a reload.
    await page.evaluate(() => window.MessengerUnified.authenticated(''));
    const again = await until('shell again', () => page.evaluate(async () => (await navigator.serviceWorker.getRegistrations()).length > 0), 15000).catch(() => false);
    ok('signed in again on the same page: the offline shell starts again', again);
    await page.evaluate(() => window.MessengerUnified.signout(true));
    await until('cleared again', () => page.evaluate(async k => !localStorage.getItem(k) && !(await navigator.serviceWorker.getRegistrations()).length, KEY), 8000).catch(() => {});
    await offline(ctx, true);
    await page.reload().catch(() => {});
    await page.waitForTimeout(1500);
    const rowsAfter = await page.evaluate(() => document.querySelectorAll('.u-person').length).catch(() => 0);
    ok('offline after sign-out: no saved chats are shown', rowsAfter === 0, rowsAfter + ' rows');

    // 6. Desktop, wide and narrow window (one UI), each opened online only once: the same saved list and offline line.
    for (const [w, h] of [[1440, 900], [900, 800]]) {
      const desk = await browser.newContext({viewport: {width: w, height: h}});
      await desk.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
      await desk.route('**/wizard-os-home/**', r => {
        if (airplane.has(desk)) return r.abort('internetdisconnected');
        const f = path.join(WEB || '/nonexistent', new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
        return WEB && fs.existsSync(f) ? r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)}) : r.fulfill({status: 404, body: ''});
      });
      const dp = await desk.newPage(); dp.on('pageerror', e => errors.push(e.message));
      await dp.goto(st.origin + '/'); await row(dp, 'Friend 1').waitFor({timeout: 30000});
      await until('desk saved', async () => { const c = await saved(dp); return c && Object.keys(c.threads || {}).length >= st.chats; }).catch(() => {});
      await until('desk worker', () => dp.evaluate(() => !!navigator.serviceWorker?.controller), 20000).catch(() => {});
      await dp.waitForTimeout(1500); // the shared files are asked for once more through the worker
      await offline(desk, true);
      await dp.reload().catch(() => {});
      await row(dp, 'Friend 1').waitFor({timeout: 5000}).catch(() => {});
      await dp.waitForTimeout(2500);
      const d = await dp.evaluate(() => ({gate: !document.getElementById('gate')?.hidden, line: document.getElementById('offline-line')?.hidden === false, rows: document.querySelectorAll('.u-person').length})).catch(() => ({}));
      if (SHOTS) await dp.screenshot({path: path.join(SHOTS, `offline-${w}.png`)});
      ok(`desktop ${w}x${h} offline: saved list and the offline line, no Connecting screen`, !d.gate && d.line && d.rows >= st.chats, JSON.stringify(d));
      await desk.close();
    }
  } catch (e) { ok('journey ran', false, e.message); }
  ok('no page errors', !errors.length, errors.slice(0, 3).join(' | '));
  await browser.close();
  const failed = results.filter(r => !r.ok);
  console.log(failed.length ? `${failed.length} of ${results.length} failed` : `all ${results.length} passed`);
  process.exit(failed.length ? 1 : 0);
})();
