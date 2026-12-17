// Issue 883: relays drop Wizard-to-Wizard messages after 30 days. Real box server (real MarmotEngine, wnd stand-in):
//   RELAY_STAGE_DIR=<dir> python tests/relay_expiry_stage.py <port>   (background, a fresh stage per run)
//   RELAY_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web [QA_W=412 QA_H=860] [SHOTS=<dir>] node tests/relay_expiry_browser.cjs
// This Wizard was off for 40 days. Bob's chat shows one plain gap line between the old and the new messages; Carol's
// chat (no longer readable) is listed with "You were away too long. Ask Carol Diaz to add you again" and Ask, which
// sends a fresh invitation (no local retention) and replaces the old chat; Dan's unanswered invitation says it may
// have expired, with Invite again (his old chat stays); Eve's invitation to me shows as expired, no Accept.
const pw = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.RELAY_STAGE_DIR;
if (!dir) { console.error('RELAY_STAGE_DIR is required'); process.exit(2); }
const WEB = process.env.WIZARD_WEB_DIR, TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png'};
const W = +(process.env.QA_W || 412), H = +(process.env.QA_H || 860), phone = W < 700, SHOTS = process.env.SHOTS;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const created = () => { try { return JSON.parse(fs.readFileSync(path.join(dir, 'sent.json'))).created; } catch { return []; } };
const waitCreated = async n => { for (let i = 0; i < 40 && created().length < n; i++) await new Promise(r => setTimeout(r, 200)); return created(); };
const shot = async (page, name) => { if (SHOTS) await page.screenshot({path: path.join(SHOTS, W + '-' + name + '.png')}); };
const GAP = 'Messages from the time this Wizard was off for more than 30 days could not be fetched';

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
  const person = text => page.locator('.u-person', {hasText: text}).first();
  const back = async () => { if (phone) { await page.goBack(); await page.waitForTimeout(600); } };
  try {
    await page.goto(st.origin + '/');
    await person('Carol Diaz').waitFor({timeout: 20000});
    await page.waitForTimeout(800);
    assert.match(await person('Carol Diaz').innerText(), /You were away too long/);
    assert.match(await person('Dan Moss').innerText(), /Invitation may have expired/);
    assert.match(await person('Eve Hart').innerText(), /Invitation expired/);
    await shot(page, 'list');
    // Bob: the old and the new messages, one plain line between them.
    await person('Bob Stone').click();
    const line = page.locator('.u-sysline', {hasText: GAP});
    await line.waitFor({timeout: 20000});
    assert.equal(await line.count(), 1, 'one gap line');
    const order = await page.locator('.u-sysline, .u-message').evaluateAll(els => els.map(e => e.classList.contains('u-sysline') ? 'GAP' : e.innerText.trim()));
    const at = order.indexOf('GAP');
    assert.ok(at > 0 && order.slice(0, at).some(t => /Back from the trip/.test(t)) && order.slice(at + 1).some(t => /I am back/.test(t)), 'the gap line sits between the old and new messages: ' + JSON.stringify(order));
    await shot(page, 'gap');
    await back();
    // Carol: no longer readable; the line and Ask, never a silent empty chat.
    await person('Carol Diaz').click();
    const away = page.locator('#messages .system-line.renew');
    await away.waitFor({timeout: 20000});
    assert.match(await away.innerText(), /You were away too long\. Ask Carol Diaz to add you again/);
    assert.ok(await page.locator('#draft').isDisabled(), 'nothing to write into an unreadable chat');
    await shot(page, 'away');
    await away.getByRole('button', {name: 'Ask'}).click();
    await page.waitForFunction(() => document.querySelector('#chat-subline')?.textContent === 'Invite sent', null, {timeout: 10000});
    const fresh = await waitCreated(1);
    assert.equal(fresh.length, 1, 'one fresh invitation');
    assert.deepEqual(fresh[0].members, ['4'.repeat(64)]);
    assert.equal(fresh[0].retention, null, 'no local retention on the fresh chat');
    await shot(page, 'asked');
    await back();
    // Dan: my invitation from 31 days ago, never answered.
    await person('Dan Moss').click();
    const expired = page.locator('#messages .system-line.renew');
    await expired.waitFor({timeout: 20000});
    assert.match(await expired.innerText(), /Dan Moss has not answered in 30 days, so the invitation may have expired\./);
    await shot(page, 'invite-expired');
    await expired.getByRole('button', {name: 'Invite again'}).click();
    await page.waitForFunction(() => document.querySelector('#chat-subline')?.textContent === 'Invite sent', null, {timeout: 10000});
    assert.equal((await waitCreated(2)).length, 2);
    await back();
    // Eve: her invitation to me is expired; Ignore stays, Accept is gone.
    await person('Eve Hart').click();
    await page.locator('#invite-actions').waitFor({timeout: 20000});
    assert.match(await page.locator('#invite-actions-text').innerText(), /This invitation expired/);
    assert.ok(await page.locator('#accept-invite').isHidden(), 'no Accept on an expired invitation');
    assert.ok(await page.locator('#decline-invite').isVisible());
    await shot(page, 'their-invite');
    await back();
    if (!phone) assert.equal(await page.locator('.u-person', {hasText: 'You were away too long'}).count(), 0, 'Carol\'s old chat was replaced');
    assert.deepEqual(errors, []);
    console.log('relay expiry ' + W + 'x' + H + ': ok');
  } catch (e) {
    await shot(page, 'fail');
    console.error(e); process.exitCode = 1;
  } finally { await browser.close(); }
})();
