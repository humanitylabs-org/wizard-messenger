// Issue 540: Instagram shows as connected while Instagram refuses every request; no warning anywhere.
// Staged by tests/bridge_refused_stage.py: real ViewServer + ConnectorInbox on a data folder made by the real setup, a
// stand-in Instagram bridge whose /whoami says CONNECTED, and the bridge's error log where the real bridge writes it.
//  1. While the account works: no warning dot, Settings shows Instagram with its green connected dot.
//  2. mautrix-meta's own "Failed to handle frame ... 1357031" lines for a few minutes on several chats (what a locked
//     account makes the bridge log): the Settings button (or the ⋯ holding it) gets the warning dot and says Instagram
//     needs reconnecting; Settings shows Instagram's tile with a warning dot and "Needs reconnecting"; tapping it shows
//     the plain reason, the sign-in buttons and Disconnect.
//  3. A new Instagram message comes through: the warning goes away by itself.
// AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web python tests/bridge_refused_stage.py <port> &
// AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web node tests/bridge_refused_browser.cjs [shots dir]
// NO_ASSERT=1 prints what happened without failing (for a before run).
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR; assert.ok(dir, 'AGENT_STAGE_DIR is required');
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const out = path.resolve(process.argv[2] || path.join(dir, 'shots')); fs.mkdirSync(out, {recursive: true});
const WEB = process.env.WIZARD_WEB_DIR; assert.ok(WEB, 'WIZARD_WEB_DIR (wizard-ux/web) is required');
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};
const REASON = 'Instagram is refusing this account. Open Instagram to unlock it, then reconnect.';
const failures = [];
const check = (ok, what) => { console.log((ok ? 'ok   ' : 'FAIL ') + what); if (!ok) failures.push(what); };

function refuse(minutes) {
  // mautrix-meta v0.2610.0's own lines: dgw persistentstream receiveFrame + igconnector getAndResyncThread.
  const now = Date.now(), lines = [];
  for (let i = 0; i < minutes * 2; i++) {
    const t = new Date(now - (minutes * 60 - i * 30) * 1000).toISOString().replace('Z', '123456Z');
    lines.push(JSON.stringify({level: 'error', stream_id: 1, error: `failed to get thread info for 34028236684171${1000 + i % 5}: 1357031: The content you requested cannot be displayed right now`, time: t, message: 'Failed to handle frame'}));
  }
  fs.mkdirSync(path.dirname(st.instagram_log), {recursive: true});
  fs.appendFileSync(st.instagram_log, lines.join('\n') + '\n');
}

async function warnState(page) {
  return page.evaluate(() => {
    const shown = el => !!el && !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
    const btns = [...document.querySelectorAll('.u-settings-btn, .u-hc-more')].filter(shown);
    return {warn: btns.some(b => b.classList.contains('warn')), labels: btns.map(b => b.getAttribute('aria-label'))};
  });
}

async function openSettings(page) {
  const gear = page.locator('.u-settings-btn:visible');
  if (await gear.count()) await gear.first().tap();
  else {
    await page.locator('.u-hc-more:visible, .u-inbox-more:visible').first().tap();
    await page.getByRole('menuitem', {name: /^Settings/}).first().tap();
  }
  await page.locator('.u-sheet .c-tile[data-network="instagram"]').waitFor({timeout: 15000});
  await page.waitForTimeout(400);
}

async function closeSettings(page) {
  await page.keyboard.press('Escape');
  await page.waitForTimeout(300);
  if (await page.locator('.u-sheet:visible').count()) await page.reload();
  await page.locator('.u-person').first().waitFor({timeout: 20000});
  await page.waitForTimeout(800);
}

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({viewport: {width: 412, height: 860}, deviceScaleFactor: 2, isMobile: true, hasTouch: true, colorScheme: 'dark'});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const f = path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
    if (!fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
    return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
  });
  await ctx.addInitScript(() => {
    const mark = () => { const r = document.documentElement; if (!r) return false; r.dataset.wzHosted = ''; r.dataset.colorScheme = 'dark'; return true; };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const tile = () => page.locator('.u-sheet .c-tile[data-network="instagram"]');
  try {
    await page.goto(st.origin + '/');
    await page.locator('.u-person').first().waitFor({timeout: 20000});
    await page.waitForTimeout(1200);

    // 1. Working account.
    let w = await warnState(page);
    check(!w.warn, '1. no warning dot while Instagram works ' + JSON.stringify(w.labels));
    await openSettings(page);
    check(await tile().locator('.c-tile-dot.warn').count() === 0 && await tile().locator('.c-tile-dot').count() === 1, '1. Settings: Instagram tile has the connected dot');
    await page.screenshot({path: path.join(out, 'working-settings.png')});
    await closeSettings(page);

    // 2. Instagram refuses every request for 8 minutes, the bridge still says CONNECTED.
    refuse(8);
    await page.reload(); await page.locator('.u-person').first().waitFor({timeout: 20000}); await page.waitForTimeout(1500);
    w = await warnState(page);
    check(w.warn, '2. warning dot on Settings/⋯ ' + JSON.stringify(w.labels));
    check(w.labels.some(l => /Instagram.*needs reconnecting/.test(l || '')) || w.labels.some(l => /Inbox options/.test(l || '')), '2. its label names Instagram (or it is the ⋯ holding Settings)');
    await page.screenshot({path: path.join(out, 'refused-inbox.png')});
    await openSettings(page);
    check(await tile().locator('.c-tile-dot.warn').count() === 1, '2. Settings: Instagram tile has the warning dot');
    check(/Needs reconnecting/.test(await tile().innerText()), '2. Settings: Instagram tile says Needs reconnecting');
    check((await tile().getAttribute('aria-label') || '').includes(REASON), '2. tile label carries the reason');
    await page.screenshot({path: path.join(out, 'refused-settings.png')});
    await tile().tap();
    const card = page.locator('.u-sheet .c-card[data-network="instagram"]');
    await card.waitFor({timeout: 10000});
    check(/Needs reconnecting/.test(await card.locator('.c-pill').innerText()), '2. card: Needs reconnecting');
    check((await card.innerText()).includes(REASON), '2. card: plain reason');
    check(await card.getByRole('button', {name: /Sign in with browser/}).count() === 1, '2. card: sign in again');
    check(await card.getByRole('button', {name: 'Disconnect Instagram DMs'}).count() === 1, '2. card: Disconnect');
    await page.screenshot({path: path.join(out, 'refused-card.png')});
    await closeSettings(page);

    // 3. A new Instagram message comes through: it works again.
    fs.writeFileSync(path.join(dir, 'incoming'), '1');
    for (let i = 0; i < 20 && fs.existsSync(path.join(dir, 'incoming')); i++) await page.waitForTimeout(250);
    await page.reload(); await page.locator('.u-person').first().waitFor({timeout: 20000}); await page.waitForTimeout(1500);
    w = await warnState(page);
    check(!w.warn, '3. warning gone after a new Instagram message ' + JSON.stringify(w.labels));
    await openSettings(page);
    check(await tile().locator('.c-tile-dot.warn').count() === 0, '3. Settings: Instagram connected again');
    await page.screenshot({path: path.join(out, 'recovered-settings.png')});
    check(!errors.length, 'no page errors ' + JSON.stringify(errors));
  } finally { await browser.close(); }
  if (failures.length && !process.env.NO_ASSERT) { console.error(failures.length + ' failed'); process.exit(1); }
  console.log('shots in ' + out);
})().catch(e => { console.error(e); process.exit(1); });
