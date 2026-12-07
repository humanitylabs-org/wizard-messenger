// Issue 674: the shipping view in Chromium against tests/reaction_read_stage.py (real ViewServer + UnifiedInbox).
// AGENT_STAGE_DIR=<dir> python tests/reaction_read_stage.py 18674 &   then
// AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux clone>/web PLAYWRIGHT_MODULE=~/work/pw/node_modules/playwright \
//   node tests/reaction_read_browser.cjs   (without WIZARD_WEB_DIR the shell client comes from the box's :8796)
// Opening a chat whose only news is a reaction to my message (or an @mention) posts one read receipt, on that event;
// a chat with nothing new posts none, also when opened again.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR || process.exit(2);
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json'), 'utf8'));
const WEB = process.env.WIZARD_WEB_DIR, TYPES = {'.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.json': 'application/json'};
const control = async (what, room = '!tg-dev') => (await (await fetch(`${st.control}/${what}?room=${encodeURIComponent(room)}`)).json()).receipts;
(async () => {
  const browser = await chromium.launch(), out = {};
  const ctx = await browser.newContext({viewport: {width: 412, height: 860}});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const u = new URL(r.request().url());
    if (!WEB) return r.continue({url: 'http://127.0.0.1:8796' + u.pathname});
    const f = path.join(WEB, u.pathname.replace(/^\/wizard-os-home\//, ''));
    if (!fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
    return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
  });
  const page = await ctx.newPage(), errors = []; page.on('pageerror', e => errors.push(e.message));
  const open = async label => {
    await page.goto(st.origin + '/'); await page.waitForTimeout(1200);
    if (!(await page.locator('.u-person', {hasText: label}).count())) { await page.goBack().catch(() => {}); await page.waitForTimeout(800); }
    await page.locator('.u-person', {hasText: label}).first().click(); await page.waitForTimeout(1500);
  };
  await open('Quiet'); await open('Quiet');
  out.nothingNew = await control('state'); assert.deepEqual(out.nothingNew, []);
  await control('react');
  await open('Dev');
  out.afterReaction = await control('state');
  assert.equal(out.afterReaction.length, 1); assert.match(out.afterReaction[0], /^%21tg-dev\/receipt\/m\.read\/%24react-/);
  await page.screenshot({path: path.join(dir, 'reaction-open.png')});
  await open('Dev'); await page.mouse.wheel(0, 2000); await page.waitForTimeout(800);
  out.openedAgain = await control('state'); assert.equal(out.openedAgain.length, 1);
  // A reaction that comes while the chat is open and at the bottom reads at once (as Telegram's own app does).
  await control('react'); await page.waitForTimeout(3000);
  out.whileOpen = await control('state'); assert.equal(out.whileOpen.length, 2);
  await control('mention', '!tg-quiet'); await open('Quiet');
  out.mention = await control('state'); assert.equal(out.mention.length, 3); assert.match(out.mention[2], /^%21tg-quiet\/receipt\/m\.read\/%24mention-/);
  assert.deepEqual(errors, []);
  console.log(JSON.stringify(out, null, 1));
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
