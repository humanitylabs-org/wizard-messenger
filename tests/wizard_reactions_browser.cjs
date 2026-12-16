// Issue 846: emoji reactions in a Wizard-to-Wizard chat. Real box server (tests/wizard_reactions_stage.py):
//   AGENT_STAGE_DIR=<dir> python tests/wizard_reactions_stage.py <port>   (background, restart between runs)
//   AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web [QA_W=412 QA_H=860] node tests/wizard_reactions_browser.cjs [shot.png]
// Ana's ❤️ shows on her first line; the message menu (tap on a phone, right-click on a computer) offers the reaction
// row; a pick adds a chip and goes to the engine; another pick replaces it; taking it back removes it.
const pw = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR;
if (!dir) { console.error('AGENT_STAGE_DIR is required'); process.exit(2); }
const WEB = process.env.WIZARD_WEB_DIR, TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png'};
const W = +(process.env.QA_W || 412), H = +(process.env.QA_H || 860), phone = W < 700;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const calls = () => { try { return JSON.parse(fs.readFileSync(path.join(dir, 'engine-calls.json'))); } catch { return []; } };

(async () => {
  const browser = await pw.chromium.launch();
  const ctx = await browser.newContext({viewport: {width: W, height: H}, isMobile: phone, hasTouch: phone});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const f = WEB && path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
    return f && fs.existsSync(f) ? r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'text/plain', body: fs.readFileSync(f)}) : r.fulfill({status: 404, body: ''});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  try {
    await page.goto(st.origin + '/');
    await page.locator('.u-person', {hasText: 'Ana Wizard'}).first().click({timeout: 20000});
    const first = page.locator('.u-row', {hasText: 'Hi from my Wizard'}).first(), second = page.locator('.u-row', {hasText: 'React to this one'}).first();
    await second.waitFor({timeout: 10000});
    await first.locator('.u-reactions').waitFor({timeout: 10000});
    const peer = (await first.locator('.u-reactions').innerText()).replace(/\s+/g, ' ').trim();
    assert.match(peer, /❤️\s*1?/, 'Ana\'s reaction shows: ' + peer);
    const bubble = second.locator('.u-message').first();
    const open = () => phone ? bubble.tap() : bubble.click({button: 'right'});
    await open();
    const quick = page.locator('.u-menu .u-quick .u-qr-btn:not(.more)');
    await quick.first().waitFor({timeout: 5000});
    const pick = (await quick.first().innerText()).trim();
    await quick.first().click();
    await second.locator('.u-reactions').waitFor({timeout: 5000});
    await page.waitForTimeout(500);
    if (process.argv[2]) await page.screenshot({path: process.argv[2]});
    const mine = (await second.locator('.u-reactions').innerText()).trim();
    assert.ok(mine.includes(pick), 'my reaction ' + pick + ' shows: ' + mine);
    assert.deepEqual(calls().at(-1), {message_id: '02'.repeat(32), emoji: pick});
    // Another emoji replaces mine (the engine's React adds, so mine is taken back first): one chip, one from me,
    // also after a reload re-reads the engine.
    await open();
    const other = page.locator('.u-menu .u-quick .u-qr-btn:not(.more):not(.mine)').first(), swap = (await other.innerText()).trim();
    await other.click();
    await page.waitForFunction(k => { const r = [...document.querySelectorAll('.u-row')].find(n => n.textContent.includes('React to this one')); return r?.querySelector('.u-reactions')?.textContent.includes(k); }, swap, {timeout: 5000});
    assert.deepEqual(calls().slice(-2), [{message_id: '02'.repeat(32), remove: true}, {message_id: '02'.repeat(32), emoji: swap}]);
    await page.reload();  // a phone may reopen the chat it was in; else open it from the list
    await Promise.race([second.waitFor({timeout: 20000}), page.locator('.u-person', {hasText: 'Ana Wizard'}).first().click({timeout: 20000})]).catch(() => {});
    await second.locator('.u-reactions').waitFor({timeout: 10000}); await page.waitForTimeout(800);
    const chips = await second.locator('.u-react').allInnerTexts();
    assert.deepEqual(chips.map(c => c.trim()), [swap], 'one reaction from me after a replace: ' + JSON.stringify(chips));
    // A computer clicks my chip to take it back; a phone's chip tap lists who reacted, so it picks the lit emoji again.
    if (phone) { await open(); await page.locator('.u-menu .u-quick .u-qr-btn.mine').first().click({timeout: 5000}); }
    else await second.locator('.u-react').first().click();
    await page.waitForFunction(() => { const r = [...document.querySelectorAll('.u-row')].find(n => n.textContent.includes('React to this one')); return r && !r.querySelector('.u-reactions'); }, null, {timeout: 5000});
    assert.deepEqual(calls().at(-1), {message_id: '02'.repeat(32), remove: true});
    // Who reacted: Ana by name, never her public key.
    if (phone) { await first.locator('.u-react').first().tap(); await page.getByText('Ana Wizard', {exact: true}).last().waitFor({timeout: 5000}); }
    else { await first.locator('.u-react').first().hover(); await page.locator('.u-reactor-tooltip:not([hidden])', {hasText: 'Ana Wizard'}).waitFor({timeout: 5000}); }
    assert.ok(!/[0-9a-f]{24,}/.test(await page.evaluate(() => document.body.innerText)), 'no raw key on screen');
    assert.deepEqual(errors, []);
    console.log('PASS wizard reactions ' + W + 'x' + H + ' picked ' + pick + ' peer ' + peer);
  } catch (e) { if (process.env.FAIL_SHOT) await page.screenshot({path: process.env.FAIL_SHOT}); throw e; } finally { await browser.close(); }
})().catch(e => { console.error('FAIL', e.message); process.exit(1); });
