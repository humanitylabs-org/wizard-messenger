// Issue 839: a Wizard-to-Wizard chat never shows the other side's raw 64-hex public key as the sender line, avatar
// letter, chat-list "Name:" prefix or reply quote; it shows their name. Real box server (tests/wizard_sender_stage.py:
// 'Ana Wizard' alone, 'Ben Wizard' merged with his WhatsApp chat so the thread draws sender lines and faces):
//   AGENT_STAGE_DIR=<dir> python tests/wizard_sender_stage.py <port>   (background)
//   AGENT_STAGE_DIR=<dir> [WIZARD_WEB_DIR=<wizard-ux>/web] [QA_W=412 QA_H=860] node tests/wizard_sender_browser.cjs [shot.png]
const pw = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR;
if (!dir) { console.error('AGENT_STAGE_DIR is required'); process.exit(2); }
const WEB = process.env.WIZARD_WEB_DIR, W = +(process.env.QA_W || 412), H = +(process.env.QA_H || 860);
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png'};
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const HEX = /[0-9a-f]{24,}/;

(async () => {
  const browser = await pw.chromium.launch();
  const ctx = await browser.newContext({viewport: {width: W, height: H}, isMobile: W < 700, hasTouch: W < 700});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const f = WEB && path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
    return f && fs.existsSync(f) ? r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'text/plain', body: fs.readFileSync(f)}) : r.fulfill({status: 404, body: ''});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  try {
    await page.goto(st.origin + '/');
    await page.locator('.u-person', {hasText: 'Ben Wizard'}).first().waitFor({timeout: 20000});
    await page.waitForTimeout(800);
    const list = await page.evaluate(() => document.querySelector('#unified-inbox')?.innerText || '');
    assert.ok(!HEX.test(list), 'chat list shows a raw key: ' + list.match(HEX)?.[0]);
    await page.locator('.u-person', {hasText: 'Ben Wizard'}).first().click();
    await page.locator('.u-message', {hasText: 'Much nicer here'}).first().waitFor({timeout: 10000});
    await page.waitForTimeout(600);
    const seen = await page.evaluate(() => ({
      senders: [...document.querySelectorAll('.u-sender')].map(n => n.textContent),
      faces: [...document.querySelectorAll('.u-row-av')].map(n => (n.title || '') + '|' + n.textContent.trim()),
      text: document.body.innerText}));
    if (process.argv[2]) await page.screenshot({path: process.argv[2]});
    console.log(JSON.stringify({senders: seen.senders, faces: seen.faces}));
    assert.ok(seen.senders.includes('Ben Wizard'), 'Wizard sender line names Ben: ' + JSON.stringify(seen.senders));
    assert.ok(seen.faces.includes('Ben Wizard|BW'), 'Wizard face shows Ben Wizard initials: ' + JSON.stringify(seen.faces));
    assert.ok(!HEX.test(seen.text), 'thread shows a raw key: ' + seen.text.match(HEX)?.[0]);
    assert.deepEqual(errors, []);
    console.log('PASS wizard sender names');
  } finally { await browser.close(); }
})().catch(e => { console.error('FAIL', e.message); process.exit(1); });
