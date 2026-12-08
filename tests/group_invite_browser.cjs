// WhatsApp group invites (issue 700): an invite shows as a card (group name, who invited, expiry) with Join group and
// Ignore, never the bridge's "Reply to this message with `!wa accept`" text; Join accepts it behind the scenes (no
// command line in the thread) and opens the new group once it arrives; an expired invite shows as expired, no button.
// AGENT_STAGE_DIR=<dir> python3 tests/group_invite_stage.py <port> &  then  node tests/group_invite_browser.cjs [outdir]
// SHOT_ONLY=1 just takes the phone-size screenshot (for a build without the card).
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR || path.join(require('node:os').tmpdir(), 'group-invite-stage');
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const WEB = process.env.WIZARD_WEB_DIR;  // a wizard-ux checkout's web/ serving /wizard-os-home/ (else the box's :8796)
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};
const out = path.resolve(process.argv[2] || process.env.EVIDENCE_DIR || dir); fs.mkdirSync(out, {recursive: true});

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({viewport: {width: 412, height: 860}, deviceScaleFactor: 2, isMobile: true, hasTouch: true});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const u = new URL(r.request().url());
    if (!WEB) return r.continue({url: 'http://127.0.0.1:8796' + u.pathname});
    const f = path.join(WEB, u.pathname.replace(/^\/wizard-os-home\//, ''));
    if (!fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
    return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(st.origin + '/');
  const jet = () => page.locator('.u-person').filter({has: page.locator('strong', {hasText: /^Jet$/})}).first();
  const row = jet();
  await row.waitFor({timeout: 20000});
  const listText = await row.innerText();
  await row.tap();
  await page.locator('.u-thread-body .u-row').first().waitFor();
  await page.waitForTimeout(900);
  await page.screenshot({path: path.join(out, 'invite-412.png')});
  const body = page.locator('.u-thread-body');
  const text = await body.innerText();
  console.log('list:', JSON.stringify(listText));
  console.log('thread:', JSON.stringify(text));
  if (process.env.SHOT_ONLY) { await browser.close(); return; }

  assert.doesNotMatch(listText, /!wa|Reply to this message/, 'chat list preview has no bridge command');
  assert.match(listText, /Group invite/, 'chat list says it is a group invite');
  assert.doesNotMatch(text, /!wa accept|Reply to this message|expires at \d{4}-/, 'no bridge text in the thread');
  const card = page.locator('.u-invite').filter({hasText: 'Miguel Ref : 2488088'});
  await card.waitFor();
  const cardText = await card.innerText();
  assert.match(cardText, /Jet/, 'card says who invited');
  assert.match(cardText, /Expires/, 'card says when it expires');
  assert.match(text, /Invitation to join my WhatsApp group/, 'the sender\'s own caption stays');
  const expired = page.locator('.u-invite').filter({hasText: 'Book club'});
  assert.match(await expired.innerText(), /expired/i, 'old invite says expired');
  assert.equal(await expired.locator('button').count(), 0, 'expired invite has no button');
  assert.equal(await card.locator('button', {hasText: 'Join group'}).count(), 1, 'Join group button');
  assert.equal(await card.locator('button', {hasText: 'Ignore'}).count(), 1, 'Ignore button');

  // An invite sent with no caption is a card too.
  const bare = page.locator('.u-invite').filter({hasText: 'Climbing'});
  await bare.waitFor();
  // Ignore folds the card at once (no reopen), Undo brings the buttons back; nothing goes to WhatsApp.
  await bare.locator('button', {hasText: 'Ignore'}).tap();
  await bare.locator('.u-invite-note', {hasText: 'Ignored'}).waitFor({timeout: 3000});
  assert.equal(await bare.locator('button', {hasText: 'Join group'}).count(), 0, 'ignored invite has no Join');
  await page.screenshot({path: path.join(out, 'ignored-412.png')});
  await bare.locator('button', {hasText: 'Undo'}).tap();
  await bare.locator('button', {hasText: 'Join group'}).waitFor({timeout: 3000});

  await card.locator('button', {hasText: 'Join group'}).tap();
  // The new group opens once its chat arrives.
  await page.locator('.u-thread-body', {hasText: 'welcome to the group!'}).waitFor({timeout: 20000});
  await page.waitForTimeout(600);
  await page.screenshot({path: path.join(out, 'joined-412.png')});
  // Back in Jet's chat: the card says joined, and no command line or bridge answer shows.
  await page.locator('.u-back:visible').first().tap();
  await jet().tap();
  await page.locator('.u-invite').first().waitFor();
  await page.waitForTimeout(600);
  const after = await page.locator('.u-thread-body').innerText();
  assert.doesNotMatch(after, /!wa accept|Successfully accepted|portal/, 'no command or bridge answer in the thread');
  assert.match(await page.locator('.u-invite').filter({hasText: 'Miguel Ref : 2488088'}).innerText(), /Joined/, 'card says joined');
  await page.screenshot({path: path.join(out, 'after-412.png')});
  assert.deepEqual(errors, [], 'no page errors');
  console.log('group invite browser: ok');
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
