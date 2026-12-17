// Issue 879: Edit and Delete for everyone on my own messages in a Wizard-to-Wizard chat. Real box server:
//   EDIT_STAGE_DIR=<dir> python tests/wizard_edit_stage.py <port>   (background, a fresh stage per run)
//   EDIT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web [QA_W=412 QA_H=860] [SHOTS=<dir>] node tests/wizard_edit_browser.cjs
// My own text in Bob's Wizard chat offers Edit and Delete for everyone (tap on a phone, right-click on a computer);
// Bob's message offers neither. Edit puts the words in the box, Send changes the line to the new words with
// "edited" and goes to the engine once; Delete for everyone asks first, then the line shows as deleted. Bob's own
// later edit reaches this box too. A Telegram chat still offers Edit on my message.
const pw = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.EDIT_STAGE_DIR;
if (!dir) { console.error('EDIT_STAGE_DIR is required'); process.exit(2); }
const WEB = process.env.WIZARD_WEB_DIR, TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png'};
const W = +(process.env.QA_W || 412), H = +(process.env.QA_H || 860), phone = W < 700, SHOTS = process.env.SHOTS;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const wizard = () => { try { return JSON.parse(fs.readFileSync(path.join(dir, 'sent.json'))).wizard; } catch { return []; } };
const mid = n => n.toString(16).padStart(64, '0');
const shot = async (page, name) => { if (SHOTS) await page.screenshot({path: path.join(SHOTS, W + '-' + name + '.png')}); };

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
  const row = text => page.locator('.u-row', {hasText: text}).last();
  const items = async text => {
    const bubble = row(text).locator('.u-message').first();
    if (phone) await bubble.tap(); else await bubble.click({button: 'right'});
    await page.locator('.u-menu .u-act').first().waitFor({timeout: 5000});
    return (await page.locator('.u-menu .u-act').allInnerTexts()).map(t => t.trim());
  };
  const pick = label => page.locator('.u-menu .u-act', {hasText: new RegExp('^\\s*' + label + '\\s*$')}).first().click();
  const close = async () => { await page.keyboard.press('Escape'); await page.locator('.u-menu').waitFor({state: 'detached', timeout: 5000}).catch(() => {}); await page.waitForTimeout(450); };
  try {
    await page.goto(st.origin + '/');
    await page.locator('.u-person', {hasText: 'Bob Stone'}).first().click({timeout: 20000});
    await row('See you there').waitFor({timeout: 20000}); await page.waitForTimeout(800);
    const own = await items('Lunch at noon?');
    await shot(page, 'menu');
    assert.ok(own.includes('Edit') && own.includes('Delete for everyone'), 'my Wizard message offers Edit and Delete for everyone: ' + own);
    await close();
    const theirs = await items('Typo here');
    assert.ok(!theirs.includes('Edit') && !theirs.includes('Delete for everyone'), 'Bob\'s message offers neither: ' + theirs);
    await close();
    // Edit: the words go in the box, Send changes the line.
    await items('Lunch at noon?'); await pick('Edit');
    const box = page.getByRole('textbox', {name: 'Message'});
    assert.equal(await box.inputValue(), 'Lunch at noon?');
    await box.fill('Lunch at 1?');
    await page.locator('.u-send').first().click();
    await row('Lunch at 1?').locator('.u-edited').waitFor({timeout: 5000});
    await page.waitForTimeout(800);
    assert.deepEqual(wizard().filter(a => a.op === 'edit'), [{op: 'edit', group: 'c'.repeat(64), message_id: mid(2), text: 'Lunch at 1?'}]);
    assert.equal(await page.locator('.u-row', {hasText: 'Lunch at noon?'}).count(), 0, 'the old words are gone');
    assert.equal(await box.inputValue(), '', 'the box is empty again');
    await shot(page, 'edited');
    // Delete for everyone asks first, then the line shows as deleted.
    await items('Wrong chat, sorry'); await pick('Delete for everyone');
    await page.getByRole('button', {name: 'Delete', exact: true}).last().click({timeout: 5000});
    await page.locator('.u-row', {hasText: 'Wrong chat, sorry'}).waitFor({state: 'detached', timeout: 5000});
    await page.locator('.u-deleted', {hasText: 'You deleted this message'}).first().waitFor({timeout: 5000});
    await page.waitForTimeout(800);
    assert.deepEqual(wizard().filter(a => a.op === 'delete'), [{op: 'delete', group: 'c'.repeat(64), message_id: mid(3)}]);
    // Bob edits his own message on his side: it reaches this box with "edited".
    fs.mkdirSync(path.join(dir, 'peer'), {recursive: true});
    fs.writeFileSync(path.join(dir, 'peer', '1.json'), JSON.stringify({n: 5, text: 'Typo fixed'}));
    await row('Typo fixed').locator('.u-edited').waitFor({timeout: 20000});
    // After a reload everything stays as it is.
    await page.reload();
    await Promise.race([row('See you there').waitFor({timeout: 20000}), page.locator('.u-person', {hasText: 'Bob Stone'}).first().click({timeout: 20000})]).catch(() => {});
    await row('Lunch at 1?').locator('.u-edited').waitFor({timeout: 20000});
    assert.equal(await page.locator('.u-row', {hasText: 'Wrong chat, sorry'}).count(), 0);
    await shot(page, 'after-reload');
    // Telegram (bridged) is unchanged: my message there offers Edit too.
    if (phone) { await page.goBack().catch(() => {}); await page.waitForTimeout(700); if (!await page.locator('.u-person', {hasText: 'Alice Park'}).first().isVisible()) { await page.locator('.u-back').filter({visible: true}).first().click(); await page.waitForTimeout(700); } }
    await page.locator('.u-person', {hasText: 'Alice Park'}).first().click({timeout: 20000});
    await row('Sure, see you at Rosa').waitFor({timeout: 20000}); await page.waitForTimeout(600);
    const tg = await items('Sure, see you at Rosa');
    assert.ok(tg.includes('Edit') && tg.includes('Delete for everyone'), 'Telegram still offers Edit: ' + tg);
    await close();
    assert.deepEqual(errors, []);
    console.log('PASS wizard edit ' + W + 'x' + H + ' menu: ' + own.join(', '));
  } catch (e) { if (process.env.FAIL_SHOT) await page.screenshot({path: process.env.FAIL_SHOT}); throw e; } finally { await browser.close(); }
})().catch(e => { console.error('FAIL', e.message); process.exit(1); });
