// Issue 757 (see tests/channel_refused_stage.py): Telegram channels where the owner may not post.
// Usage: CHANNEL_STAGE_DIR=<dir> python tests/channel_refused_stage.py 18757 &
//        CHANNEL_STAGE_DIR=<dir> SHELL_DIR=<wizard-ux>/web node tests/channel_refused_browser.cjs
// BEFORE=1 only opens the agent draft in Wingman Connect, sends it and prints what happened (code before the fix).
// 1. Wingman Connect (levels say the owner can't post): one line in place of the box, no send is tried.
// 2. Old Portal (levels looked fine, the homeserver refuses): the agent's draft sent from the box comes back with a
//    toast, and messenger_draft_feedback never says it was sent. A stacked draft's Send keeps that draft.
// 3. Beta testers (owner may post): sending still works, and a stacked draft is closed (as sent) once it went.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.CHANNEL_STAGE_DIR;
const st = JSON.parse(fs.readFileSync(dir + '/state.json', 'utf8'));
const shots = process.env.SHOTS_DIR || dir, BEFORE = process.env.BEFORE === '1';
const sleep = ms => new Promise(r => setTimeout(r, ms));
const sent = room => JSON.parse(fs.readFileSync(dir + '/sent.json', 'utf8')).filter(s => s.room === room).map(s => s.body.body);
async function mcp(name, args) {
  const r = await fetch(st.origin + '/mcp', {method: 'POST', headers: {'Content-Type': 'application/json', Origin: st.origin, Authorization: 'Bearer ' + st.agent},
    body: JSON.stringify({jsonrpc: '2.0', id: 1, method: 'tools/call', params: {name, arguments: args || {}}})});
  const j = await r.json(); return {data: JSON.parse(j.result.content[0].text), error: !!j.result.isError};
}
const draftsIn = async person => ((await (await fetch(st.origin + '/api/drafts', {headers: {Authorization: 'Bearer ' + st.agent}})).json()).result?.drafts || [])
  .filter(d => d.person_id === person).map(d => d.text);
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

  if (BEFORE) {
    assert.equal((await mcp('messenger_create_draft', {chat_id: st.chan, text: 'Join us Thursday at 7pm'})).error, false);
    await open('Wingman Connect');
    await page.getByRole('button', {name: 'Send', exact: true}).last().click(); await sleep(2500);
    await page.screenshot({path: shots + '/before-757.png'});
    out.sent = sent('!chan'); out.drafts = await draftsIn(st.chan); out.feedback = (await mcp('messenger_draft_feedback')).data.stats;
    console.log(JSON.stringify(out, null, 1)); await browser.close(); return;
  }

  // 1. Read-only channel.
  assert.equal((await mcp('messenger_create_draft', {chat_id: st.chan, text: 'Join us Thursday at 7pm'})).error, false);
  await open('Wingman Connect');
  await page.getByText('Drafted by Oscar').first().waitFor();
  out.readOnly = (await page.locator('.u-readonly').textContent()).trim();
  assert.equal(out.readOnly, 'Only channel admins can post here');
  assert.equal(await page.getByRole('textbox', {name: 'Message'}).isVisible(), false);
  await page.screenshot({path: shots + '/after-757.png'});
  assert.deepEqual(sent('!chan'), []);
  // The bridge is asked once to re-read that channel (a channel the owner runs gets his post rights back).
  out.resync = JSON.parse(fs.readFileSync(dir + '/sent.json', 'utf8')).filter(s => s.room === 'bridge').map(s => s.path);
  assert.deepEqual(out.resync, ['/wizard/resync/%21chan']);

  // 2a. Refused send from the box: the agent's draft comes back, with a toast; never "sent_as_drafted".
  assert.equal((await mcp('messenger_create_draft', {chat_id: st.stale, text: 'Old news is good news'})).error, false);
  await open('Old Portal');
  await page.getByText('Drafted by Oscar').first().waitFor();
  await page.getByRole('button', {name: 'Send', exact: true}).last().click();
  out.boxToast = await toastSeen(/Only channel admins can post here/);
  assert.ok(out.boxToast, 'a toast says why');
  await sleep(1500);
  out.boxBack = await page.getByRole('textbox', {name: 'Message'}).inputValue();
  assert.equal(out.boxBack, 'Old news is good news');
  out.feedbackAfterBox = (await mcp('messenger_draft_feedback')).data.stats;
  assert.equal(out.feedbackAfterBox.sent_as_drafted, 0);
  await page.getByRole('textbox', {name: 'Message'}).fill(''); await sleep(2500);

  // 2b. Two agent drafts stack; Send on a stacked one is refused: that draft stays waiting, and a toast says so.
  const one = await mcp('messenger_create_draft', {chat_id: st.stale, text: 'First stacked draft'});
  const two = await mcp('messenger_create_draft', {chat_id: st.stale, text: 'Second stacked draft'});
  assert.equal(one.error || two.error, false);
  await open('Old Portal'); await sleep(1000);
  out.stackSends = await page.locator('.u-draft-send').count();
  assert.ok(out.stackSends > 0, 'stacked drafts show their own Send');
  await page.locator('.u-draft-send').first().click();
  out.stackToast = await toastSeen(/still in Old Portal/);
  assert.ok(out.stackToast, 'a toast says the draft is still there');
  await sleep(1500);
  out.staleDrafts = await draftsIn(st.stale);
  out.feedback = (await mcp('messenger_draft_feedback')).data.stats;
  assert.equal(out.feedback.sent_as_drafted, 0);
  assert.ok(out.staleDrafts.includes('First stacked draft') && out.staleDrafts.includes('Second stacked draft'), JSON.stringify(out.staleDrafts));

  // 3. A group the owner may post in still sends, and a stacked draft there is closed (as sent) once it went.
  await open('Beta testers');
  assert.equal(await page.locator('.u-readonly').count(), 0);
  await page.getByRole('textbox', {name: 'Message'}).fill('See you all there');
  await page.getByRole('button', {name: 'Send', exact: true}).last().click(); await sleep(1500);
  assert.deepEqual(sent('!group'), ['See you all there']);
  const g1 = await mcp('messenger_create_draft', {chat_id: st.group, text: 'Group draft one'});
  const g2 = await mcp('messenger_create_draft', {chat_id: st.group, text: 'Group draft two'});
  assert.equal(g1.error || g2.error, false);
  await open('Beta testers'); await sleep(1000);
  await page.locator('.u-draft-send').first().click(); await sleep(2500);
  out.groupSent = sent('!group');
  out.groupDrafts = await draftsIn(st.group);
  out.feedbackEnd = (await mcp('messenger_draft_feedback')).data.stats;
  assert.equal(out.groupSent.length, 2);
  assert.equal(out.groupDrafts.length, 1);
  assert.equal(out.feedbackEnd.sent_as_drafted, 1);
  out.errors = errors;
  assert.deepEqual(errors, []);
  console.log(JSON.stringify(out, null, 1));
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
