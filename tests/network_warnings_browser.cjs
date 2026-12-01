// Issue 544 (switch network-warnings): when a network stops working for the owner's account, that network's open
// chats show a bar and the owner gets one Notifications alert when it starts and one when it works again.
// Staged by tests/bridge_refused_stage.py (issue 540's stage: real ViewServer + ConnectorInbox, a stand-in Instagram
// bridge saying CONNECTED, the bridge's error log where the real bridge writes it, a stand-in Notifications app that
// records every notify call in <dir>/notifications.json, and the account-alerts loop every 2 s).
//  1. Switch off, Instagram refuses the account (mautrix-meta's real 1357031 lines): no bar in Ana's Instagram chat,
//     no Notifications item.
//  2. Switch on: Ana's Instagram chat shows "Instagram isn’t working right now, messages won’t be delivered"; Zoe's
//     Telegram chat shows no bar; exactly one Notifications item, "Instagram is refusing your account. Open Instagram
//     to unlock it, then reconnect in Messenger", and no second one while it stays refused.
//  3. A new Instagram message comes through (the account works again): the bar in the open chat goes away by itself
//     (within about a minute) and one "Instagram works again" item follows.
// AGENT_STAGE_DIR=<dir> python tests/bridge_refused_stage.py <port> &
// AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web node tests/network_warnings_browser.cjs [shots dir]
// NO_ASSERT=1 prints what happened without failing (for a before run).
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR; assert.ok(dir, 'AGENT_STAGE_DIR is required');
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const out = path.resolve(process.argv[2] || path.join(dir, 'shots')); fs.mkdirSync(out, {recursive: true});
const WEB = process.env.WIZARD_WEB_DIR; assert.ok(WEB, 'WIZARD_WEB_DIR (wizard-ux/web) is required');
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};
const BAR = 'Instagram isn’t working right now, messages won’t be delivered';
const failures = [];
const check = (ok, what) => { console.log((ok ? 'ok   ' : 'FAIL ') + what); if (!ok) failures.push(what); };
const notes = () => { try { return JSON.parse(fs.readFileSync(st.notifications || path.join(dir, 'notifications.json'))); } catch { return []; } };
const sleep = ms => new Promise(r => setTimeout(r, ms));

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

async function home(page) {
  await page.goto(st.origin + '/');
  await page.locator('.u-person, .u-timeline').first().waitFor({timeout: 20000});
  // A reload reopens the last chat on a phone: go Back to the list.
  if (await page.locator('.u-timeline:visible').count()) await page.getByRole('button', {name: 'Back'}).first().tap();
  await page.locator('.u-person').first().waitFor({timeout: 20000});
  await page.waitForTimeout(1200);
}

async function openChat(page, name) {
  await page.locator('.u-person', {hasText: name}).first().tap();
  await page.locator('.u-timeline').waitFor({timeout: 15000});
  await page.waitForTimeout(1500);
}

const bar = page => page.evaluate(() => { const b = [...document.querySelectorAll('.u-net-down')].find(x => x.isConnected && !x.hidden && x.getClientRects().length); return b ? b.textContent : ''; });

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
  const setSwitch = on => page.evaluate(async on => (await fetch('api/switches', {method: 'POST', credentials: 'include', headers: {'Content-Type': 'application/json', 'X-Wizard-Switch': '1'}, body: JSON.stringify({id: 'network-warnings', on})})).status, on);
  try {
    // 1. Switch off.
    await home(page);
    check(await setSwitch(false) === 200, '1. switch network-warnings set off');
    refuse(8);
    await home(page);
    await openChat(page, 'Ana');
    check(await bar(page) === '', '1. switch off: no bar in the Instagram chat');
    await page.screenshot({path: path.join(out, 'off-instagram-chat.png')});
    await sleep(5000);
    check(notes().length === 0, '1. switch off: nothing posted to Notifications ' + JSON.stringify(notes()));

    // 2. Switch on.
    check(await setSwitch(true) === 200, '2. switch network-warnings set on');
    await home(page);
    await openChat(page, 'Ana');
    check(await bar(page) === BAR, '2. Instagram chat bar: ' + JSON.stringify(await bar(page)));
    await page.screenshot({path: path.join(out, 'on-instagram-chat.png')});
    await home(page);
    await openChat(page, 'Zoe');
    check(await bar(page) === '', '2. Telegram chat: no bar');
    for (let i = 0; i < 20 && !notes().length; i++) await sleep(500);
    await sleep(5000);  // more passes of the loop: still one
    let n = notes();
    check(n.length === 1, '2. exactly one Notifications item while refused: ' + n.length);
    check(n[0]?.message === 'Instagram is refusing your account. Open Instagram to unlock it, then reconnect in Messenger.', '2. alert text: ' + JSON.stringify(n[0]?.message));
    check(n[0]?.app === 'messenger' && n[0]?.priority === 'high', '2. alert is a high-priority Messenger notification');

    // 3. A new Instagram message: it works again.
    await home(page);
    await openChat(page, 'Ana');
    fs.writeFileSync(path.join(dir, 'incoming'), '1');
    let gone = false;
    for (let i = 0; i < 80 && !gone; i++) { await sleep(1000); gone = await bar(page) === ''; }
    check(gone, '3. the bar in the open Instagram chat went away by itself');
    await page.screenshot({path: path.join(out, 'recovered-instagram-chat.png')});
    for (let i = 0; i < 20 && notes().length < 2; i++) await sleep(500);
    n = notes();
    check(n.length === 2 && n[1]?.title === 'Instagram works again', '3. one "works again" item: ' + JSON.stringify(n.map(x => x.title)));
    check(!errors.length, 'no page errors ' + JSON.stringify(errors));
  } finally { await browser.close(); }
  if (failures.length && !process.env.NO_ASSERT) { console.error(failures.length + ' failed'); process.exit(1); }
  console.log('shots in ' + out);
})().catch(e => { console.error(e); process.exit(1); });
