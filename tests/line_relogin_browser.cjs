// Issue 773 (see tests/line_relogin_stage.py): after signing in to the same LINE account again, existing chats send.
// Usage: RELOGIN_STAGE_DIR=<dir> python tests/line_relogin_stage.py 18773   (venv python, PYTHONPATH=.:tests; background)
//        RELOGIN_STAGE_DIR=<dir> SHELL_DIR=<wizard-ux>/web node tests/line_relogin_browser.cjs
// SHOTS=<dir> saves phone shots (412 px). BEFORE=1 only reports what happens (old code) instead of asserting.
// 1. While the LINE login is signed out (and nothing else can reach Aiko), Aiko's chat says so in place of the box;
//    its "Sign in to LINE again to send here." opens LINE's sign-in card.
// 2. The owner signs in to the same LINE account again (<dir>/relogin) while Aiko's chat is open: within 3 s (no
//    5-minute wait) its message box comes back by itself; the group (opened while signed out) shows the box when
//    opened again; a typed message goes into each chat's own room. The send API takes it too (forward sheet, agents).
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.RELOGIN_STAGE_DIR;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const BEFORE = process.env.BEFORE === '1';
const sleep = ms => new Promise(r => setTimeout(r, ms));
const sends = () => JSON.parse(fs.readFileSync(path.join(dir, 'sent.json')));
const SIGNED_OUT = 'This LINE account is signed out. Sign in to LINE again to send here.';

(async () => {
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
  const rows = name => page.locator('.u-person', {hasText: name});
  const back = async () => { await page.getByRole('button', {name: 'Back'}).first().click(); await sleep(700); };
  const open = async name => { await rows(name).first().click(); await sleep(1200); };
  const readonly = async () => (await page.locator('.u-readonly').count()) ? (await page.locator('.u-readonly').first().textContent()).trim() : '';
  const box = () => page.getByRole('textbox', {name: 'Message'});
  const typeSend = async words => {
    await box().fill(words);
    await page.getByRole('button', {name: 'Send', exact: true}).last().click();
    await sleep(1500);
  };
  await page.goto(st.origin + '/'); await sleep(1500);
  const out = {};

  // 1. Signed out, nothing else reaches Aiko or the group: the line in place of the box.
  await open('Trip group');
  out.groupSignedOut = await readonly();
  await back();
  await open('Aiko');
  out.signedOut = await readonly();
  if (!BEFORE) { assert.equal(out.signedOut, SIGNED_OUT); assert.equal(out.groupSignedOut, SIGNED_OUT); }
  await shot(BEFORE ? 'before-773-signed-out' : 'after-773-signed-out');
  if (!BEFORE) {
    // 1b. "Sign in to LINE again to send here." in that line opens LINE's sign-in (its card in Accounts).
    await page.locator('.u-readonly .u-locked-signin').tap();
    const card = page.locator('.c-card[data-network=line]').first();
    await card.waitFor({timeout: 15000});
    out.signInCard = (await card.innerText()).split('\n')[0];
    await shot('after-773-sign-in');
    for (let i = 0; i < 4 && await page.locator('#u-overlay').count(); i++) { await page.locator('#u-overlay').getByRole('button', {name: 'Close'}).first().click(); await sleep(600); }
    assert.equal(await page.locator('#u-overlay').count(), 0, 'Accounts closes again');
    out.backInChat = await readonly() === SIGNED_OUT;
  }

  // 2. Sign in to the same LINE account again while Aiko's chat stays open: its box comes back by itself.
  fs.writeFileSync(path.join(dir, 'relogin'), '');
  const t0 = Date.now();
  while (Date.now() - t0 < 6000 && await readonly()) await sleep(250);
  out.aikoAfter = await readonly();
  out.seconds = Math.round((Date.now() - t0) / 100) / 10;
  if (BEFORE) await shot('before-773');
  if (BEFORE) { await back(); await open('Trip group'); out.tripAfter = await readonly(); console.log(JSON.stringify(out, null, 1)); await browser.close(); return; }
  assert.equal(out.aikoAfter, '', 'no signed-out line in Aiko\'s chat after signing in again');
  assert.equal(await box().isVisible(), true);
  await sleep(800);
  out.netDown = await page.locator('.u-net-down:not([hidden])').count();
  assert.equal(out.netDown, 0, 'the "LINE isn\'t working" bar goes as well');
  assert.ok(out.seconds <= 3, 'sendable within 3 s of signing in again');
  await shot('after-773');
  await typeSend('Yes, got them');
  assert.deepEqual(sends().map(s => s.room), ['!aiko']);
  await back();

  // The group, opened while signed out (its saved copy said so), shows the box when opened again.
  await open('Trip group');
  out.tripAfter = await readonly();
  assert.equal(out.tripAfter, '', 'no signed-out line in the group after signing in again');
  await typeSend('Saturday works');
  assert.deepEqual(sends().map(s => s.room), ['!aiko', '!trip']);
  await shot('after-773-group');

  // The send API takes it as well.
  const cookie = {Cookie: 'wizard_messenger_session=' + st.cookie, Origin: st.origin};
  const session = (await (await fetch(st.origin + '/api/view/session', {headers: cookie})).json()).result;
  const res = await (await fetch(st.origin + '/api/unified/people/' + st.trip + '/send', {method: 'POST',
    headers: {...cookie, 'Content-Type': 'application/json', 'X-Messenger-CSRF': session.csrf_token},
    body: JSON.stringify({client_id: 'client-773-api', text: 'See you'})})).json();
  out.api = res.error || res.result?.state;
  assert.ok(!res.error, 'the send API accepts it: ' + JSON.stringify(res.error));
  assert.deepEqual(sends().map(s => s.room), ['!aiko', '!trip', '!trip']);
  assert.deepEqual(errors, []);
  console.log(JSON.stringify(out, null, 1));
  console.log('ok: signed-out line before, existing LINE chat and group send straight after signing in again');
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
