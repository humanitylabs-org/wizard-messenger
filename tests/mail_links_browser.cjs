// Issue 720: the shipping view in Chromium against tests/mail_links_stage.py (real ViewServer + UnifiedInbox).
// AGENT_STAGE_DIR=<dir> python tests/mail_links_stage.py 18720 &   then
// AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux clone>/web PLAYWRIGHT_MODULE=~/work/pw/node_modules/playwright \
//   node tests/mail_links_browser.cjs   (without WIZARD_WEB_DIR the shell client comes from the box's :8796)
// An email the bridge handed over as [a@b.com](mailto:a@b.com) shows as one mailto link, bare emails link too,
// tel: links show their label, and javascript:/data: links stay plain text. The chat list and Copy show no Markdown.
// RECORD=1 only prints what it saw (for a before shot on main) and skips the asserts.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR || process.exit(2);
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json'), 'utf8'));
const WEB = process.env.WIZARD_WEB_DIR, TYPES = {'.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.json': 'application/json'};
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
  out.texts = await page.locator('.u-row .u-text').evaluateAll(ps => ps.map(p => ({
    text: p.textContent, links: [...p.querySelectorAll('a')].map(a => [a.textContent, a.getAttribute('href')])})));
  await page.screenshot({path: path.join(dir, 'mail-links.png')});
  if (process.env.RECORD) { console.log(JSON.stringify(out, null, 1)); await browser.close(); return; }
  const [bad, mixed, issue] = out.texts;
  // 1. The issue's message: the address alone, one mailto link.
  assert.equal(issue.text, 'djcoffeepot@gmail.com');
  assert.deepEqual(issue.links, [['djcoffeepot@gmail.com', 'mailto:djcoffeepot@gmail.com']]);
  // 2. A bare address links too; tel: shows its label; an @ inside a web link stays part of that link.
  assert.equal(mixed.text, 'Write to jan.m+wiz@example.org, call +1 555 0100 or see https://aiwizards.com/a@b');
  assert.deepEqual(mixed.links, [['jan.m+wiz@example.org', 'mailto:jan.m+wiz@example.org'], ['+1 555 0100', 'tel:+15550100'],
    ['https://aiwizards.com/a@b', 'https://aiwizards.com/a@b']]);
  // 3. Other schemes are never links.
  assert.equal(bad.text, '[x](javascript:alert(1)) and [y](data:text/html,hi) stay text');
  assert.deepEqual(bad.links, []);
  // The chat list's preview shows the address, not Markdown.
  assert.match(out.preview, /djcoffeepot@gmail\.com/);
  assert.doesNotMatch(out.preview, /mailto|\]\(/);
  // Copy from the message menu gives what the bubble shows.
  await page.locator('.u-row .u-message', {hasText: 'djcoffeepot'}).last().click({button: 'right'});
  await page.locator('.u-menu .u-act', {hasText: 'Copy'}).click(); await page.waitForTimeout(400);
  out.copied = await page.evaluate(() => navigator.clipboard.readText());
  assert.equal(out.copied, 'djcoffeepot@gmail.com');
  assert.deepEqual(errors, []);
  console.log(JSON.stringify(out, null, 1));
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
