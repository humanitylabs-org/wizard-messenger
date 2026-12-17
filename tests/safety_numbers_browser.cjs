// Issue 887: safety numbers for Wizard chats. Two real box servers (real MarmotEngine + UnifiedInbox, wnd stand-in):
//   SAFETY_STAGE_DIR=<dir> python tests/safety_numbers_stage.py <portA> a   (background)
//   SAFETY_STAGE_DIR=<dir> python tests/safety_numbers_stage.py <portB> b   (background, same dir)
//   SAFETY_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web [QA_W=412 QA_H=860] [SHOTS=<dir>] node tests/safety_numbers_browser.cjs
// Ana (a) and Bob (b) open Contact info › Verify safety number in their chat: both show the same 60-digit number.
// Ana picks a photo of Bob's QR code: the chat is verified, the check shows in the header and the list. Bob's leaf key
// changes: Ana's chat shows "Bob Stone's safety number changed. Verify again" and loses the check; typing Bob's new
// number verifies it again. A wrong number is refused.
const pw = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.SAFETY_STAGE_DIR;
if (!dir) { console.error('SAFETY_STAGE_DIR is required'); process.exit(2); }
const WEB = process.env.WIZARD_WEB_DIR, TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png'};
const W = +(process.env.QA_W || 412), H = +(process.env.QA_H || 860), phone = W < 700, SHOTS = process.env.SHOTS;
const stA = JSON.parse(fs.readFileSync(path.join(dir, 'state-a.json'))), stB = JSON.parse(fs.readFileSync(path.join(dir, 'state-b.json')));
const shot = async (page, name) => { if (SHOTS) await page.screenshot({path: path.join(SHOTS, W + '-' + name + '.png')}); };
const CHANGED = "Bob Stone's safety number changed. Verify again";

(async () => {
  const browser = await pw.chromium.launch();
  const open = async st => {
    const ctx = await browser.newContext({viewport: {width: W, height: H}, isMobile: phone, hasTouch: phone});
    await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
    await ctx.route('**/wizard-os-home/**', r => {
      const f = WEB && path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
      return f && fs.existsSync(f) ? r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'text/plain', body: fs.readFileSync(f)}) : r.fulfill({status: 404, body: ''});
    });
    const page = await ctx.newPage(); page.errors = [];
    page.on('pageerror', e => { if (!/ResizeObserver/.test(e.message)) page.errors.push(e.message); });
    await page.goto(st.origin + '/');
    return page;
  };
  const person = (page, text) => page.locator('.u-person', {hasText: text}).first();
  const sheetOf = async (page, name) => {
    const head = page.locator('.u-thread-head .u-who', {hasText: name});
    await Promise.race([person(page, name).waitFor({timeout: 20000}), head.waitFor({timeout: 20000})]);
    if (!await head.isVisible()) await person(page, name).click();
    await head.click();
    await page.getByRole('button', {name: 'Verify safety number'}).click();
    await page.locator('.u-safety-number').first().waitFor({timeout: 10000});
    return (await page.locator('.u-safety-number').first().innerText()).replace(/\s+/g, ' ').trim();
  };
  const a = await open(stA), b = await open(stB);
  try {
    // 1. Both sides show the identical 60-digit number and a QR code.
    const numA = await sheetOf(a, 'Bob Stone'), numB = await sheetOf(b, 'Ana Ruiz');
    assert.match(numA, /^(\d{5} ){11}\d{5}$/, '12 groups of 5 digits: ' + numA);
    assert.equal(numA, numB, 'same number on both sides');
    assert.equal(await a.locator('canvas.u-safety-qr').count(), 1, 'a QR code');
    await shot(a, 'sheet');
    // Ana scans Bob's code (a photo of it, as on a desktop; the camera path uses the same reader).
    const qrFile = path.join(dir, 'bob-qr.png');
    await b.locator('canvas.u-safety-qr').screenshot({path: qrFile});
    await a.locator('.u-safety-card input[type=file]:not([capture])').setInputFiles(qrFile);
    await a.locator('.u-safety-card h3 .u-verified-mark').waitFor({timeout: 10000});
    assert.equal(await a.getByRole('button', {name: 'Clear verification'}).count(), 1);
    await shot(a, 'verified-sheet');
    await a.locator('.u-sheet header [aria-label=Close]').click();
    await a.locator('.u-thread-head .u-who-text strong .u-verified-mark').waitFor({timeout: 5000});
    await shot(a, 'verified-header');
    if (phone) { await a.goBack(); await a.waitForTimeout(600); }
    await a.locator('.u-person', {hasText: 'Bob Stone'}).locator('.u-verified-mark').waitFor({timeout: 5000});
    await shot(a, 'verified-list');
    // 2. Bob's leaf key changes: the line shows and the check goes.
    const keys = JSON.parse(fs.readFileSync(path.join(dir, 'keys.json')));
    keys['b'.repeat(64)] = '3c'.repeat(32); fs.writeFileSync(path.join(dir, 'keys.json'), JSON.stringify(keys));
    await a.waitForTimeout(3000);
    await a.reload();
    await person(a, 'Bob Stone').waitFor({timeout: 20000});
    await a.waitForTimeout(800);
    assert.equal(await a.locator('.u-person', {hasText: 'Bob Stone'}).locator('.u-verified-mark').count(), 0, 'no check in the list after the change');
    await person(a, 'Bob Stone').click();
    const line = a.locator('.u-sysline', {hasText: CHANGED});
    await line.waitFor({timeout: 10000});
    assert.equal(await line.count(), 1, 'one changed line');
    assert.equal(await a.locator('.u-thread-head .u-verified-mark').count(), 0, 'no check in the header');
    await shot(a, 'changed');
    // A wrong number is refused; Bob's new number verifies it again.
    await a.locator('.u-thread-head .u-who').click();
    await a.getByRole('button', {name: 'Verify safety number'}).click();
    const newA = (await a.locator('.u-safety-number').first().innerText()).replace(/\s+/g, ' ').trim();
    assert.notEqual(newA, numA, 'the number changed');
    await a.getByLabel('Their safety number').fill(numA);
    await a.getByRole('button', {name: 'Check'}).click();
    await a.locator('#u-error', {hasText: "doesn't match"}).waitFor({timeout: 5000});
    await b.reload();
    const newB = await sheetOf(b, 'Ana Ruiz');
    assert.equal(newA, newB, 'both sides show the new number');
    await a.getByLabel('Their safety number').fill(newB);
    await a.getByRole('button', {name: 'Check'}).click();
    await a.locator('.u-safety-card h3 .u-verified-mark').waitFor({timeout: 10000});
    await a.locator('.u-sheet header [aria-label=Close]').click();
    await a.locator('.u-thread-head .u-who-text strong .u-verified-mark').waitFor({timeout: 5000});
    assert.deepEqual(a.errors.concat(b.errors), [], 'no page errors');
    console.log('ok', W, numA);
  } catch (e) {
    await shot(a, 'fail-a'); await shot(b, 'fail-b');
    console.error(e); process.exitCode = 1;
  } finally { await browser.close(); }
})();
