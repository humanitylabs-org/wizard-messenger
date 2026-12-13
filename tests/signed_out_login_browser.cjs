// Issue 762 (see tests/signed_out_login_stage.py): WhatsApp chats of an old login that is signed out.
// Usage: SIGNED_OUT_STAGE_DIR=<dir> python tests/signed_out_login_stage.py 18762 &   (venv python, PYTHONPATH=.:tests)
//        SIGNED_OUT_STAGE_DIR=<dir> SHELL_DIR=<wizard-ux>/web node tests/signed_out_login_browser.cjs
// SHOTS=<dir> saves phone shots. BEFORE=1 (old code: old stage + STATIC_DIR=<old static>) only sends in Ana's chat
// and prints what happened.
// 1. Ana (a room on each login): one Ana chat in the list; a message typed in it goes through the live room.
// 2. A send refused there (the forward sheet and agents use the same API) says the account is signed out.
// 3. Ana's chat from the old login is merged into the live one (one row, both histories).
// 4. Retry on Ana's message that failed in the old room sends it through the live room and it shows sent.
// 1b. Ben (old login only): one line in place of the box, no send is tried.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.SIGNED_OUT_STAGE_DIR;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const BEFORE = process.env.BEFORE === '1';
const sleep = ms => new Promise(r => setTimeout(r, ms));
const sends = () => JSON.parse(fs.readFileSync(path.join(dir, 'sent.json')));

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({viewport: {width: 412, height: 860}, isMobile: true, hasTouch: true, colorScheme: 'dark'});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  if (process.env.STATIC_DIR) await ctx.route(/\/(unified\.js|unified\.css|app\.js)(\?|$)/, route => {
    const file = path.basename(new URL(route.request().url()).pathname);
    return route.fulfill({status: 200, contentType: file.endsWith('.js') ? 'text/javascript' : 'text/css', body: fs.readFileSync(path.join(process.env.STATIC_DIR, file))});
  });
  await ctx.route('**/wizard-os-home/**', r => {
    const file = path.join(process.env.SHELL_DIR || '', 'core', path.basename(new URL(r.request().url()).pathname));
    return r.fulfill({status: 200, contentType: file.endsWith('.css') ? 'text/css' : 'text/javascript', body: fs.existsSync(file) ? fs.readFileSync(file) : ''});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const shot = async name => { if (process.env.SHOTS) await page.screenshot({path: path.join(process.env.SHOTS, name + '.png')}); };
  const own = text => page.locator('.u-row', {has: page.locator('.u-message.outgoing', {hasText: text})});
  const status = async text => (await own(text).last().locator('.u-status-ic').textContent()).trim();
  const rows = name => page.locator('.u-person', {hasText: name});
  const back = async () => { await page.getByRole('button', {name: 'Back'}).first().click(); await sleep(700); };
  const typeSend = async words => {
    await page.getByRole('textbox', {name: 'Message'}).fill(words);
    await page.getByRole('button', {name: 'Send', exact: true}).last().click();
    await sleep(2200);
  };
  await page.goto(st.origin + '/'); await sleep(1200);
  const out = {anaRows: await rows('Ana Lima').count()};
  await rows('Ana Lima').first().click(); await sleep(1200);

  if (BEFORE) {
    await typeSend('See you at 7');
    out.sentTo = sends().map(s => s.room);
    out.retry = await own('See you at 7').locator('.u-retry').allTextContents();
    await shot('before-762');
    console.log(JSON.stringify(out, null, 1)); await browser.close(); return;
  }

  // 3. One Ana chat holding both rooms' history.
  assert.equal(out.anaRows, 1, 'the old login\'s Ana chat is filed under the live one');
  assert.equal(await page.locator('.u-message', {hasText: 'Hi from Ana Lima (old number)'}).count(), 1);
  assert.equal(await page.locator('.u-message', {hasText: 'Hi from Ana Lima'}).count(), 2, 'both rooms\' history in one chat');

  // 1. A typed message goes through the live room and shows sent.
  await typeSend('See you at 7');
  assert.deepEqual(sends().map(s => s.room), ['!ana_new']);
  assert.equal(await status('See you at 7'), '✓');
  await shot('after-762');

  // 4. Retry on the message that failed in the old room: sent through the live room, one bubble, sent.
  await own('Photos from Sunday').locator('.u-retry').click(); await sleep(2500);
  assert.deepEqual(sends().map(s => s.room), ['!ana_new', '!ana_new']);
  assert.equal(await own('Photos from Sunday').count(), 1);
  assert.equal(await status('Photos from Sunday'), '✓');

  // 1b. Ben has no chat on the live login: the box says the account is signed out, nothing is sent.
  await back();
  await rows('Ben Ortiz').first().click(); await sleep(1200);
  out.ben = (await page.locator('.u-readonly').textContent()).trim();
  assert.equal(out.ben, 'This WhatsApp account is signed out. Sign in to WhatsApp again to send here.');
  assert.equal(await page.getByRole('textbox', {name: 'Message'}).isVisible(), false);
  await shot('after-762-ben');
  assert.equal(sends().length, 2);

  // 2. The API refuses a send there in the same words (the forward sheet and agents get this answer).
  const cookie = {Cookie: 'wizard_messenger_session=' + st.cookie, Origin: st.origin};
  const session = (await (await fetch(st.origin + '/api/view/session', {headers: cookie})).json()).result;
  const refused = await (await fetch(st.origin + '/api/unified/people/' + st.ben + '/send', {method: 'POST',
    headers: {...cookie, 'Content-Type': 'application/json', 'X-Messenger-CSRF': session.csrf_token},
    body: JSON.stringify({client_id: 'client-762-api', text: 'hello'})})).json();
  out.refused = refused.error;
  assert.deepEqual(refused.error, {code: 'account_signed_out', message: 'This WhatsApp account is signed out. Sign in to WhatsApp again to send here.'});
  assert.equal(sends().length, 2);
  assert.deepEqual(errors, []);
  console.log(JSON.stringify(out, null, 1));
  console.log('ok: one live Ana chat, sends and Retry through the live room, signed-out line for Ben');
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
