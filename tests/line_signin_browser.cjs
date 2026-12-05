// Issue 637: LINE's E2EE keys went out of date. The owner gets ONE notification that LINE needs a sign-in (not one per
// undecryptable message), the locked messages in the chat say so and a tap opens the LINE sign-in card (email sign-in
// reaches LINE's PIN step), the notification's link opens that card too, and once LINE is connected again the locked
// messages are quiet placeholders. Staged by tests/line_signin_stage.py (real ViewServer + ConnectorInbox, stand-in
// beeper/line provisioning API in the ForceFullE2EELogin state, stand-in Notifications app, background loop every 2 s).
// AGENT_STAGE_DIR=<dir> python tests/line_signin_stage.py <port> &
// AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web node tests/line_signin_browser.cjs [shots dir]
// NO_ASSERT=1 prints what happened without failing (for a before run).
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR; assert.ok(dir, 'AGENT_STAGE_DIR is required');
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const out = path.resolve(process.argv[2] || path.join(dir, 'shots')); fs.mkdirSync(out, {recursive: true});
const WEB = process.env.WIZARD_WEB_DIR;
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};
const failures = [];
const check = (ok, what) => { console.log((ok ? 'ok   ' : 'FAIL ') + what); if (!ok) failures.push(what); };
const notes = () => { try { return JSON.parse(fs.readFileSync(st.notifications)); } catch { return []; } };
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function home(page, hash = '') {
  await page.goto(st.origin + '/' + hash);
  await page.locator('.u-person, .u-timeline, .c-card').first().waitFor({timeout: 20000});
  if (hash) return;
  if (await page.locator('.u-timeline:visible').count()) await page.getByRole('button', {name: 'Back'}).first().tap();
  await page.locator('.u-person').first().waitFor({timeout: 20000});
  await page.waitForTimeout(1500);
}
async function openChat(page) {
  await page.locator('.u-person', {hasText: 'Trip group'}).first().tap();
  await page.locator('.u-timeline').waitFor({timeout: 15000});
  await page.waitForTimeout(1500);
}
const lockedTexts = page => page.locator('.u-timeline .u-locked').evaluateAll(els => els.map(e => e.innerText.replace(/\s+/g, ' ').trim()));

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({viewport: {width: 412, height: 860}, deviceScaleFactor: 2, isMobile: true, hasTouch: true, colorScheme: 'dark'});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const f = WEB && path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
    if (!f || !fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
    return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
  });
  await ctx.addInitScript(() => {
    const mark = () => { const r = document.documentElement; if (!r) return false; r.dataset.wzHosted = ''; r.dataset.colorScheme = 'dark'; return true; };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  try {
    // 1. Three LINE messages fail to decrypt while the login needs a full reconnect: one notification, no per-message ones.
    await home(page);
    fs.writeFileSync(path.join(dir, 'locked'), '1');
    for (let i = 0; i < 30 && !notes().length; i++) await sleep(500);
    await sleep(6000);  // three more passes of the background loop: still one
    const n = notes();
    console.log('notifications:', JSON.stringify(n.map(x => [x.title, x.message, x.link])));
    check(n.length === 1, '1. exactly one notification: ' + n.length);
    check(n[0]?.title === 'LINE needs you to sign in again' && n[0]?.priority === 'high' && n[0]?.app === 'messenger', '1. it says LINE needs a sign-in');
    check(n[0]?.link === st.base + '#signin=line', '1. its tap opens the LINE sign-in: ' + n[0]?.link);
    check(!n.some(x => /Unable to decrypt/.test(x.message || '')), '1. no "[Unable to decrypt LINE message.]" notifications');

    // 2. The chat: every locked message says LINE needs a sign-in and offers it.
    await home(page);
    await openChat(page);
    const locked = await lockedTexts(page);
    console.log('locked:', JSON.stringify(locked));
    check(locked.length === 4 && locked.every(t => t === '🔒 LINE needs you to sign in again Sign in to LINE'), '2. four locked messages say LINE needs a sign-in');
    check(!(await page.locator('.u-timeline').innerText()).includes('[Unable to decrypt'), '2. no raw bridge sentence in the chat');
    await page.locator('.u-timeline .u-message').last().scrollIntoViewIfNeeded();
    await page.screenshot({path: path.join(out, 'after.png')});

    // 3. One tap: the LINE card, Needs sign-in, email sign-in reaches the PIN.
    await page.locator('.u-timeline .u-locked-signin').last().tap();
    const card = page.locator('.c-card[data-network=line]').first();
    await card.waitFor({timeout: 15000});
    const text = await card.innerText();
    console.log('card:', JSON.stringify(text));
    check(/Needs sign-in/i.test(text) && /encryption keys/i.test(text), '3. the tap opens the LINE card: Needs sign-in, keys out of date');
    await page.screenshot({path: path.join(out, 'after-tap-card.png')});
    await card.getByRole('button', {name: /email/i}).first().tap();
    await page.locator('form.c-form input[name=email]').waitFor({timeout: 30000});
    await page.locator('form.c-form input[name=email]').fill('owner@example.com');
    await page.locator('form.c-form input[name=password]').fill('not-a-real-password');
    await page.locator('form.c-form button[type=submit]').tap();
    await page.getByText('482913').first().waitFor({timeout: 15000}).catch(() => {});
    check(/482913/.test(await page.evaluate(() => document.body.innerText)), '3. the LINE PIN step shows the PIN');
    await page.screenshot({path: path.join(out, 'after-pin.png')});

    // 4. The notification's link opens the LINE card.
    const p2 = await ctx.newPage(); p2.on('pageerror', e => errors.push(e.message));
    await p2.goto(st.origin + '/' + new URL(n[0]?.link || 'https://x/#signin=line').hash);  // the stage's own address
    const card2 = p2.locator('.c-card[data-network=line]').first();
    check(await card2.waitFor({timeout: 20000}).then(() => true, () => false), '4. the notification link opens the LINE card');
    check(!(await p2.evaluate(() => location.hash)), '4. the link fragment is dropped (Back/reload never reopens it)');
    await p2.close();

    // 5. LINE connected again: locked messages are quiet placeholders without a sign-in button.
    fs.writeFileSync(path.join(dir, 'connected'), '1');
    await sleep(3000);
    await home(page);
    await openChat(page);
    const quiet = await lockedTexts(page);
    console.log('locked after:', JSON.stringify(quiet));
    check(quiet.length === 4 && quiet.every(t => t === '🔒 LINE couldn’t unlock this message (on LINE)'), '5. connected again: quiet locked placeholders');
    check(await page.locator('.u-locked-signin').count() === 0, '5. no sign-in button once LINE works');
    await page.screenshot({path: path.join(out, 'after-connected.png')});
    check(!errors.length, 'no page errors ' + JSON.stringify(errors));
  } finally { await browser.close(); }
  if (failures.length && !process.env.NO_ASSERT) { console.error(failures.length + ' failed'); process.exit(1); }
  console.log('PASS line_signin_browser; shots in ' + out);
})().catch(e => { console.error(e); process.exit(1); });
