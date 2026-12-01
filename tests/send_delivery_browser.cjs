// Issue 541: a message its network never took must not look sent (bubble, chat list), and Retry sends it again.
// Usage: AGENT_STAGE_DIR=<dir> python tests/send_delivery_stage.py <port> &   (venv python, PYTHONPATH=.:tests)
//        AGENT_STAGE_DIR=<dir> SHELL_DIR=<wizard-ux>/web node tests/send_delivery_browser.cjs
// SHOTS=<dir> saves phone shots (thread and chat list once the send is Not delivered). BEFORE=1 only takes those
// shots and prints what it saw (for the code before the fix, STATIC_DIR=<old static> and an old stage).
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const BEFORE = process.env.BEFORE === '1', width = +(process.env.WIDTH || 412), phone = width < 600;
const sleep = ms => new Promise(r => setTimeout(r, ms));
const answer = a => fs.writeFileSync(path.join(dir, 'answer.txt'), a);
const sends = () => JSON.parse(fs.readFileSync(path.join(dir, 'sent.json'))).mx.filter(c => c[1] === 'PUT' && c[0].includes('/send/'));

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({viewport: {width, height: 860}, isMobile: phone, hasTouch: phone, colorScheme: 'dark'});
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
  const back = async () => { if (phone) { await page.getByRole('button', {name: 'Back'}).first().click(); await sleep(600); } };
  const listRow = () => page.locator('.u-person', {hasText: 'Emma Stone'}).first();
  await page.goto(st.origin + '/');
  await listRow().click(); await sleep(900);

  // 1-3. The network never answers: the bubble waits (clock), then says Not delivered with Retry.
  answer('none');
  await page.getByRole('textbox', {name: 'Message'}).fill('Arrived a bit early');
  await page.getByRole('button', {name: 'Send', exact: true}).last().click();
  await own('Arrived a bit early').first().waitFor();
  await sleep(700);
  const waiting = await status('Arrived a bit early');
  console.log('right after Send:', waiting);
  await sleep(6500);
  const after = {icon: await status('Arrived a bit early'), retry: await own('Arrived a bit early').locator('.u-retry').allTextContents()};
  console.log('after the deadline:', JSON.stringify(after));
  await shot(BEFORE ? 'before-thread' : 'after-thread');
  await back();
  const list = {ticks: await listRow().locator('.u-ticks').allTextContents(), snippet: (await listRow().locator('.u-snippet').textContent()).trim()};
  console.log('chat list:', JSON.stringify(list));
  if (phone) await shot(BEFORE ? 'before-list' : 'after-list');
  if (BEFORE) { await browser.close(); return; }
  assert.equal(waiting, '◷', 'a message the network has not confirmed shows the clock, not a tick');
  assert.equal(after.icon, '!');
  assert.deepEqual(after.retry, ['Not delivered · no answer from Instagram · Retry']);
  assert.deepEqual(list.ticks, ['!'], 'the chat list never shows a sent tick for it');
  assert.match(list.snippet, /^Not delivered: Arrived a bit early/);

  // 4. Retry sends it again (the network takes it now): one bubble, sent.
  if (phone) { await listRow().click(); await sleep(900); }
  answer('ok');
  const before = sends().length;
  await own('Arrived a bit early').locator('.u-retry').click();
  await sleep(2500);
  assert.equal(sends().length, before + 1, 'Retry sent it once more');
  assert.equal(await own('Arrived a bit early').count(), 1, 'the new copy took the failed bubble\'s place');
  assert.equal(await status('Arrived a bit early'), '✓');
  assert.equal(await own('Arrived a bit early').locator('.u-retry').count(), 0);
  await shot('after-retry');

  // 2. The network refuses: Not delivered at once, with the bridge's own reason.
  answer('fail');
  await page.getByRole('textbox', {name: 'Message'}).fill('Testing');
  await page.getByRole('button', {name: 'Send', exact: true}).last().click();
  await sleep(2500);
  assert.equal(await status('Testing'), '!');
  assert.deepEqual(await own('Testing').locator('.u-retry').allTextContents(), ['Not delivered · Instagram did not accept it · Retry']);
  assert.equal(await page.locator('.u-message', {hasText: 'was not bridged'}).count(), 0, 'the bridge notice is not a chat line');

  // 1. A message the network takes shows sent.
  answer('ok');
  await page.getByRole('textbox', {name: 'Message'}).fill('See you there');
  await page.getByRole('button', {name: 'Send', exact: true}).last().click();
  await sleep(2500);
  assert.equal(await status('See you there'), '✓');
  await back();
  assert.deepEqual(await listRow().locator('.u-ticks').allTextContents(), ['✓']);
  assert.deepEqual(errors, []);
  console.log('ok: waiting clock, Not delivered (no answer / refused) with Retry, chat list, Retry resend');
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
