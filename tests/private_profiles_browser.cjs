// Issue 885: a Wizard chat with the private-profiles switch on. Real box server (real MarmotEngine, wnd stand-in):
//   PROFILE_STAGE_DIR=<dir> [PROFILE_SWITCH=1] python tests/private_profiles_stage.py <port>   (background, fresh stage)
//   PROFILE_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web [QA_W=412 QA_H=860] [SHOTS=<dir>] node tests/private_profiles_browser.cjs
// On: the chat is listed and titled with the name Bob sent inside the chat (he has no public profile), his profile
// message is never a bubble, and the thread shows one line "Names and pictures now stay inside this chat".
// Off: the chat is named from his public profile as before and shows no such line.
const pw = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.PROFILE_STAGE_DIR;
if (!dir) { console.error('PROFILE_STAGE_DIR is required'); process.exit(2); }
const WEB = process.env.WIZARD_WEB_DIR, TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png'};
const W = +(process.env.QA_W || 412), H = +(process.env.QA_H || 860), phone = W < 700, SHOTS = process.env.SHOTS;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const LINE = 'Names and pictures now stay inside this chat';

(async () => {
  const browser = await pw.chromium.launch();
  const ctx = await browser.newContext({viewport: {width: W, height: H}, isMobile: phone, hasTouch: phone});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const f = WEB && path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
    return f && fs.existsSync(f) ? r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'text/plain', body: fs.readFileSync(f)}) : r.fulfill({status: 404, body: ''});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => { if (!/ResizeObserver/.test(e.message)) errors.push(e.message); });
  try {
    await page.goto(st.origin + '/');
    const bob = page.locator('.u-person', {hasText: 'Bob Stone'}).first();
    await bob.waitFor({timeout: 20000});
    await bob.click();
    await page.locator('.u-message', {hasText: 'Yes, 7pm'}).first().waitFor({timeout: 20000});
    await page.waitForTimeout(800);
    const bubbles = await page.locator('.u-message').allInnerTexts();
    assert.ok(!bubbles.some(t => /Wizard profile:/.test(t)), 'no profile message as a bubble: ' + JSON.stringify(bubbles));
    const line = page.locator('.u-sysline', {hasText: LINE});
    assert.equal(await line.count(), st.on ? 1 : 0, 'the one system line only with the switch on');
    if (SHOTS) await page.screenshot({path: path.join(SHOTS, W + '-' + (st.on ? 'on' : 'off') + '.png')});
    assert.deepEqual(errors, []);
    const sent = JSON.parse(fs.readFileSync(path.join(dir, 'sent.json'))).sent;
    assert.equal(sent.length, st.on ? 1 : 0, 'the owner\'s name went into the chat once, only with the switch on');
    console.log('PASS', W, st.on ? 'on' : 'off');
  } finally {
    await browser.close();
  }
})().catch(e => { console.error(e); process.exit(1); });
