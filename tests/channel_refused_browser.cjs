// Issue 757 (see tests/channel_refused_stage.py): Telegram channels where the owner may not post.
// Usage: CHANNEL_STAGE_DIR=<dir> python tests/channel_refused_stage.py 18757 &
//        CHANNEL_STAGE_DIR=<dir> SHELL_DIR=<wizard-ux>/web node tests/channel_refused_browser.cjs
// BEFORE=1 (with STATIC_DIR=<old static>) only sends Oscar's draft in Wingman Connect and prints what happened.
// 1. Wingman Connect (levels say the owner can't post): one line in place of the box, no send is tried, and the
//    bridge is asked once to re-read the channel.
// 2. Old Portal / Second Portal (levels looked fine, the homeserver refuses): Oscar's draft sent from the box comes
//    back with a toast; Send on a stacked draft keeps that draft. The agent feedback never says it was sent.
// 3. Beta testers / Family (owner may post): a stacked draft goes and closes as sent; a typed message goes.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.CHANNEL_STAGE_DIR;
const st = JSON.parse(fs.readFileSync(dir + '/state.json', 'utf8'));
const shots = process.env.SHOTS_DIR || dir, BEFORE = process.env.BEFORE === '1';
const sleep = ms => new Promise(r => setTimeout(r, ms));
const calls = () => JSON.parse(fs.readFileSync(dir + '/sent.json', 'utf8'));
const sent = room => calls().filter(s => s.room === room).map(s => s.body.body);
const owner = async p => (await (await fetch(st.origin + p, {headers: {Cookie: 'wizard_messenger_session=' + st.cookie, Origin: st.origin}})).json()).result;
const draftsIn = async person => ((await owner('/api/drafts')).drafts || []).filter(d => d.person_id === person).map(d => d.text);
const feedback = async () => (await owner('/api/unified/draft-watch')).stats;
(async () => {
  const out = {};
  const browser = await chromium.launch();
  const ctx = await browser.newContext({viewport: {width: 412, height: 844}, colorScheme: 'dark'});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  if (process.env.STATIC_DIR) await ctx.route(/\/(unified\.js|unified\.css|app\.js)(\?|$)/, route => {
    const file = path.basename(new URL(route.request().url()).pathname);
    return route.fulfill({status: 200, contentType: file.endsWith('.js') ? 'text/javascript' : 'text/css', body: fs.readFileSync(path.join(process.env.STATIC_DIR, file))});
  });
  await ctx.route('**/wizard-os-home/**', r => {
    const file = path.join(process.env.SHELL_DIR || '', 'core', path.basename(new URL(r.request().url()).pathname));
    return r.fulfill({status: 200, contentType: file.endsWith('.css') ? 'text/css' : 'text/javascript', body: fs.existsSync(file) ? fs.readFileSync(file) : ''});
  });
  const page = await ctx.newPage(), errors = []; page.on('pageerror', e => errors.push(e.message));
  const open = async name => {
    await page.goto(st.origin + '/'); await sleep(1200);
    // The app reopens the last chat after a reload: go Back to the list first.
    if (!(await page.locator('.u-person', {hasText: name}).first().isVisible())) { await page.getByRole('button', {name: 'Back'}).first().click(); await sleep(700); }
    await page.locator('.u-person', {hasText: name}).first().click(); await sleep(1500);
  };
  const toastSeen = async re => { for (let i = 0; i < 40; i++) { const t = await page.locator('.toast, .u-toast, [role=status]').allTextContents(); const hit = t.find(x => re.test(x)); if (hit) return hit.trim(); await sleep(150); } return null; };
  const boxSend = () => page.getByRole('button', {name: 'Send', exact: true}).last();

  if (BEFORE) {
    await open('Wingman Connect');
    await boxSend().click(); await sleep(2500);
    await page.screenshot({path: shots + '/before-757.png'});
    out.sent = sent('!chan'); out.drafts = await draftsIn(st.chan); out.feedback = await feedback();
    console.log(JSON.stringify(out, null, 1)); await browser.close(); return;
  }

  // 1. Read-only channel.
  await open('Wingman Connect');
  await page.getByText('Drafted by Oscar').first().waitFor();
  out.readOnly = (await page.locator('.u-readonly').textContent()).trim();
  assert.equal(out.readOnly, 'Only channel admins can post here');
  assert.equal(await page.getByRole('textbox', {name: 'Message'}).isVisible(), false);
  await page.screenshot({path: shots + '/after-757.png'});
  assert.deepEqual(sent('!chan'), []);
  out.resync = calls().filter(s => s.room === 'bridge').map(s => s.path);
  assert.deepEqual(out.resync, ['/wizard/resync/%21chan']);

  // 2a. Refused send from the box: Oscar's draft comes back, with a toast; never "sent_as_drafted".
  await open('Old Portal');
  await page.getByText('Drafted by Oscar').first().waitFor();
  await boxSend().click();
  out.boxToast = await toastSeen(/Only channel admins can post here/);
  assert.ok(out.boxToast, 'a toast says why');
  await sleep(1500);
  out.boxBack = await page.getByRole('textbox', {name: 'Message'}).inputValue();
  assert.equal(out.boxBack, 'Old news is good news');
  assert.equal((await feedback()).sent_as_drafted, 0);

  // 2b. Two stacked drafts; Send on one is refused: that draft stays waiting, and a toast says so.
  await open('Second Portal');
  out.stackSends = await page.locator('.u-draft-send').count();
  assert.ok(out.stackSends > 0, 'stacked drafts show their own Send');
  await page.locator('.u-draft-send').first().click();
  out.stackToast = await toastSeen(/still in Second Portal/);
  assert.ok(out.stackToast, 'a toast says the draft is still there');
  await sleep(1500);
  out.stackDrafts = await draftsIn(st.stale2);
  assert.deepEqual(out.stackDrafts.sort(), ['First stacked draft', 'Second stacked draft']);
  assert.equal((await feedback()).sent_as_drafted, 0);

  // 3. Chats the owner may post in: a stacked draft goes and closes as sent; a typed message goes.
  await open('Beta testers');
  assert.equal(await page.locator('.u-readonly').count(), 0);
  await page.locator('.u-draft-send').first().click(); await sleep(2500);
  out.groupSent = sent('!group');
  out.groupDrafts = await draftsIn(st.group);
  out.feedbackEnd = await feedback();
  assert.equal(out.groupSent.length, 1);
  assert.equal(out.groupDrafts.length, 1);
  assert.equal(out.feedbackEnd.sent_as_drafted, 1);
  await open('Family');
  await page.getByRole('textbox', {name: 'Message'}).fill('See you all there');
  await boxSend().click(); await sleep(1500);
  assert.deepEqual(sent('!free'), ['See you all there']);
  out.errors = errors;
  assert.deepEqual(errors, []);
  console.log(JSON.stringify(out, null, 1));
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
