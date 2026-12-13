// Issue 774 (switch signin-link): a signed-out chat's line links to that network's sign-in.
// Stage: tests/signin_link_stage.py (Aiko's LINE chat lives only on a signed-out LINE login).
// Usage: SIGNIN_LINK_STAGE_DIR=<dir> python tests/signin_link_stage.py 18774   (background; venv python, PYTHONPATH=.:tests)
//        SIGNIN_LINK_STAGE_DIR=<dir> SHELL_DIR=<wizard-ux>/web node tests/signin_link_browser.cjs
// SHOTS=<dir> saves phone shots (signin-link-off.png, signin-link-on.png, signin-link-opened.png).
// 1. Switch off: the line is plain text, nothing to tap (as before).
// 2. Switch on (set on the box, picked up by the open chat): "Sign in to LINE again" is a link; the sentence reads
//    the same. Tapping it opens Accounts on LINE's sign-in card.
// 3. Switch off again: the open chat's line goes back to plain text.
// 4. Switch on before the chat opens (a fresh page): the link is drawn with the chat.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.SIGNIN_LINK_STAGE_DIR;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const sleep = ms => new Promise(r => setTimeout(r, ms));
const SAID = 'This LINE account is signed out. Sign in to LINE again to send here.';

(async () => {
  const cookie = {Cookie: 'wizard_messenger_session=' + st.cookie, Origin: st.origin};
  const session = (await (await fetch(st.origin + '/api/view/session', {headers: cookie})).json()).result;
  const flip = async on => {
    const r = await fetch(st.origin + '/api/view/switches', {method: 'POST', headers: {...cookie, 'Content-Type': 'application/json',
      'X-Messenger-CSRF': session.csrf_token, 'X-Wizard-Switch': '1'}, body: JSON.stringify({id: 'signin-link', on})});
    assert.equal(r.status, 200, await r.text());
  };
  await flip(false);
  const browser = await chromium.launch();
  const ctx = await browser.newContext({viewport: {width: 412, height: 860}, isMobile: true, hasTouch: true, colorScheme: 'dark'});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const file = path.join(process.env.SHELL_DIR || '', 'core', path.basename(new URL(r.request().url()).pathname));
    return r.fulfill({status: 200, contentType: file.endsWith('.css') ? 'text/css' : 'text/javascript', body: fs.existsSync(file) ? fs.readFileSync(file) : ''});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const shot = async name => { if (process.env.SHOTS) await page.screenshot({path: path.join(process.env.SHOTS, name + '.png')}); };
  const line = page.locator('.u-readonly');
  const link = line.getByRole('button', {name: 'Sign in to LINE again'});
  const resync = async () => { await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange'))); await sleep(1200); };
  await page.goto(st.origin + '/'); await sleep(1500);
  await page.locator('.u-person', {hasText: 'Aiko'}).first().click(); await sleep(1200);

  // 1. Off: plain text, as before.
  assert.equal((await line.textContent()).trim(), SAID);
  assert.equal(await line.locator('button, a').count(), 0, 'switch off: nothing to tap');
  await shot('signin-link-off');

  // 2. On: the same sentence, with its sign-in part a link that opens LINE's sign-in card.
  await flip(true); await resync();
  assert.equal(await link.count(), 1, 'switch on: the sign-in words are a link');
  assert.equal((await line.textContent()).trim(), SAID, 'the sentence reads the same');
  const box = await link.boundingBox();
  assert.ok(box && box.height >= 32, 'the link is big enough to tap on a phone: ' + JSON.stringify(box));
  await shot('signin-link-on');
  await link.tap(); await sleep(1500);
  const overlay = page.locator('.u-settings');
  assert.equal(await overlay.count(), 1, 'Accounts opened');
  await page.getByText('LINE', {exact: false}).first().waitFor({timeout: 5000});
  const card = await overlay.innerText();
  assert.ok(/LINE/.test(card) && /Back to accounts/.test(card) && !/TELEGRAM/.test(card), 'LINE\'s own sign-in card is open: ' + card.slice(0, 300));
  await shot('signin-link-opened');
  await page.locator('#u-overlay').getByRole('button', {name: 'Close'}).first().click(); await sleep(800);

  // 3. Off again: the open chat's line is plain text again.
  await flip(false); await resync();
  if (!(await line.count())) { await page.locator('.u-person', {hasText: 'Aiko'}).first().click(); await sleep(1200); }
  assert.equal(await line.locator('button, a').count(), 0, 'switch off again: plain text');
  assert.equal((await line.textContent()).trim(), SAID);

  // 4. On before the chat opens (a fresh page): the link is there from the start.
  await flip(true); await page.reload(); await sleep(2500);
  if (!(await line.count())) { await page.locator('.u-person', {hasText: 'Aiko'}).first().click(); await sleep(1200); }  // a reload reopens the chat
  assert.equal(await link.count(), 1, 'switch on at load: the link is drawn with the chat');
  await flip(false);
  assert.deepEqual(errors, []);
  console.log('ok: signed-out line is plain with the switch off and links to LINE\'s sign-in with it on');
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
