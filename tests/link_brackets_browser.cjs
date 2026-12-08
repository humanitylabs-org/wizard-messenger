// Issue 703: the shipping view in Chromium against tests/link_brackets_stage.py (real ViewServer + UnifiedInbox).
// AGENT_STAGE_DIR=<dir> python tests/link_brackets_stage.py 18703 &   then
// AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux clone>/web PLAYWRIGHT_MODULE=~/work/pw/node_modules/playwright \
//   node tests/link_brackets_browser.cjs   (without WIZARD_WEB_DIR the shell client comes from the box's :8796)
// A link the bridge left as <url> or <url|label> shows and copies as the plain URL, in code blocks, inline code and
// ordinary text, and in the chat list; real < and > in code stay.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR || process.exit(2);
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json'), 'utf8'));
const WEB = process.env.WIZARD_WEB_DIR, TYPES = {'.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.json': 'application/json'};
const CMD = 'curl -fsSL https://aiwizards.com/mac | bash\ncurl -fsSL https://aiwizards.com/mac | bash -s uninstall\n';
(async () => {
  const browser = await chromium.launch(), out = {};
  const ctx = await browser.newContext({viewport: {width: 412, height: 860}});
  await ctx.grantPermissions(['clipboard-read', 'clipboard-write'], {origin: st.origin});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const u = new URL(r.request().url());
    if (!WEB) return r.continue({url: 'http://127.0.0.1:8796' + u.pathname});
    const f = path.join(WEB, u.pathname.replace(/^\/wizard-os-home\//, ''));
    if (!fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
    return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
  });
  const page = await ctx.newPage(), errors = []; page.on('pageerror', e => errors.push(e.message));
  await page.goto(st.origin + '/'); await page.waitForTimeout(1500);
  out.preview = (await page.locator('.u-person', {hasText: 'Miguel'}).first().innerText()).replace(/\s+/g, ' ');
  await page.locator('.u-person', {hasText: 'Miguel'}).first().click(); await page.waitForTimeout(1500);
  const texts = await page.locator('.u-row .u-text').evaluateAll(ps => ps.map(p => ({
    text: p.textContent, code: [...p.querySelectorAll('code')].map(c => c.textContent), links: [...p.querySelectorAll('a')].map(a => [a.textContent, a.href])})));
  out.texts = texts;
  await page.screenshot({path: path.join(dir, 'link-brackets.png')});
  // 1. The issue's code block, exactly: the command with the plain URL.
  assert.equal(texts[3].code[0], CMD);
  // 2. Inline code.
  assert.deepEqual(texts[1].code, ['curl -fsSL https://aiwizards.com/mac | bash']);
  // 3. Ordinary text: links, no stray brackets; <url|label> shows its label.
  assert.equal(texts[2].text, 'Install page: https://aiwizards.com/mac and the docs');
  assert.deepEqual(texts[2].links, [['https://aiwizards.com/mac', 'https://aiwizards.com/mac'], ['the docs', 'https://aiwizards.com/docs']]);
  // 4. Real code keeps its < and >.
  assert.equal(texts[0].code[0], "if (a < b) { el.innerHTML = '<div>' }\n");
  // The chat list's preview line has no bracket either.
  assert.doesNotMatch(out.preview, /[<>]/);
  // Copy from the message menu gives the commands alone, as shown, ready for a terminal.
  await page.locator('.u-row .u-message', {hasText: 'bash -s uninstall'}).last().click({button: 'right'});
  await page.locator('.u-menu .u-act', {hasText: 'Copy'}).click(); await page.waitForTimeout(400);
  out.copied = await page.evaluate(() => navigator.clipboard.readText());
  assert.equal(out.copied, CMD);
  await page.locator('.u-row .u-message', {hasText: 'Install page'}).last().click({button: 'right'});
  await page.locator('.u-menu .u-act', {hasText: 'Copy'}).click(); await page.waitForTimeout(400);
  out.copiedText = await page.evaluate(() => navigator.clipboard.readText());
  assert.equal(out.copiedText, 'Install page: https://aiwizards.com/mac and the docs (https://aiwizards.com/docs)');
  assert.deepEqual(errors, []);
  console.log(JSON.stringify(out, null, 1));
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
