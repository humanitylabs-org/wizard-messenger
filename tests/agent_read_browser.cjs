// Issue 895: which kind of AI reads each side of a Wizard chat. Real box server (real MarmotEngine, wnd stand-in):
//   AGENT_STAGE_DIR=<dir> [AGENT_STAGE=silent|none|cloud] python tests/agent_read_stage.py <port>   (background, fresh stage)
//   AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web [QA_W=412 QA_H=860] [SHOTS=<dir>] node tests/agent_read_browser.cjs
// silent: Bob's Wizard never said (an older Messenger): only "Your agent: ..." shows.
// none:   "Their agent: No agent" and "Your agent: No agent"; no line in the thread.
// cloud:  "Their agent: Cloud agent · ChatGPT, until …", "Your agent: Cloud agent · Claude", one thread line
//         "Bob Stone's agent now reads this chat via ChatGPT", and the contact sheet repeats it ("Reported by their Wizard").
const pw = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR;
if (!dir) { console.error('AGENT_STAGE_DIR is required'); process.exit(2); }
const WEB = process.env.WIZARD_WEB_DIR, TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png'};
const W = +(process.env.QA_W || 412), H = +(process.env.QA_H || 860), phone = W < 700, SHOTS = process.env.SHOTS;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));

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
    const strip = page.locator('.u-agent-strip');
    const text = (await strip.innerText()).replace(/\s+/g, ' ');
    const bubbles = await page.locator('.u-message').allInnerTexts();
    assert.ok(!bubbles.some(t => /Wizard agent:/.test(t)), 'no declaration as a bubble: ' + JSON.stringify(bubbles));
    const lines = await page.locator('.u-sysline').allInnerTexts();
    if (st.mode === 'silent') {
      assert.equal(text, 'Your agent: No agent');
    } else if (st.mode === 'none') {
      assert.match(text, /Their agent: No agent/); assert.match(text, /Your agent: No agent/);
      assert.ok(!lines.some(l => /agent/.test(l)), 'no line: ' + JSON.stringify(lines));
    } else {
      assert.match(text, /Their agent: Cloud agent · ChatGPT, until /); assert.match(text, /Your agent: Cloud agent · Claude/);
      assert.ok(lines.includes("Bob Stone's agent now reads this chat via ChatGPT"), JSON.stringify(lines));
    }
    if (SHOTS) await page.screenshot({path: path.join(SHOTS, W + '-' + st.mode + '.png')});
    if (st.mode !== 'silent') {
      await page.locator('.u-thread-head .u-who').click();
      const sheet = page.locator('.u-agent-read');
      await sheet.waitFor({timeout: 10000});
      const words = (await sheet.innerText()).replace(/\s+/g, ' ');
      assert.match(words, /Reported by their Wizard/);
      assert.match(words, st.mode === 'cloud' ? /Their agent: Cloud agent · ChatGPT/ : /Their agent: No agent/);
      await sheet.scrollIntoViewIfNeeded();
      if (SHOTS) await page.screenshot({path: path.join(SHOTS, W + '-' + st.mode + '-sheet.png')});
    }
    assert.deepEqual(errors, []);
    const sent = JSON.parse(fs.readFileSync(path.join(dir, 'sent.json'))).sent;
    assert.equal(sent.filter(t => t.startsWith('Wizard agent: ')).length, 1, 'this box told the chat once: ' + JSON.stringify(sent));
    console.log('PASS', W, st.mode, '|', text);
  } finally {
    await browser.close();
  }
})().catch(e => { console.error(e); process.exit(1); });
