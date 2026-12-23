// Issue 946: the shipping view in Chromium against tests/text_format_stage.py (real ViewServer + UnifiedInbox).
// AGENT_STAGE_DIR=<dir> python tests/text_format_stage.py 29946 &   then
// AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux clone>/web PLAYWRIGHT_MODULE=<dir>/node_modules/playwright \
//   VIEWPORT=412x860 node tests/text_format_browser.cjs   (also 1440x900 and 900x800)
// A Telegram message's italic, bold, underline, strikethrough, spoiler, code, code block and quote show styled in the
// bubble; the chat list preview and copied text stay plain words; WhatsApp's *x* / _x_ markers still render.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR || process.exit(2);
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json'), 'utf8'));
const WEB = process.env.WIZARD_WEB_DIR, TYPES = {'.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.json': 'application/json'};
const [W, H] = (process.env.VIEWPORT || '412x860').split('x').map(Number), SHOT = process.env.SHOT || 'text-format';
(async () => {
  const browser = await chromium.launch(), out = {}, errors = [];
  const open = async () => {
    const ctx = await browser.newContext({viewport: {width: W, height: H}});
    await ctx.grantPermissions(['clipboard-read', 'clipboard-write'], {origin: st.origin});
    await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
    await ctx.route('**/wizard-os-home/**', r => {
      const u = new URL(r.request().url());
      if (!WEB) return r.continue({url: 'http://127.0.0.1:8796' + u.pathname});
      const f = path.join(WEB, u.pathname.replace(/^\/wizard-os-home\//, ''));
      if (!fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
      return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
    });
    const page = await ctx.newPage(); page.on('pageerror', e => errors.push(e.message));
    await page.goto(st.origin + '/'); await page.waitForTimeout(1500);
    return page;
  };
  let page = await open();
  out.preview = (await page.locator('.u-person', {hasText: 'Miguel'}).first().innerText()).replace(/\s+/g, ' ');
  await page.locator('.u-person', {hasText: 'Miguel'}).first().click(); await page.waitForTimeout(1500);
  const texts = await page.locator('.u-row .u-text').evaluateAll(ps => ps.map(p => {
    const tags = {};
    for (const [sel, k] of [['em', 'i'], ['strong', 'b'], ['u', 'u'], ['s', 's'], ['code.u-code', 'code'], ['code.u-code-block', 'pre'],
      ['.u-fmt-quote', 'quote'], ['.u-spoiler', 'spoiler'], ['a:not(.u-mention)', 'a'], ['.u-mention', 'mention']]) {
      const found = [...p.querySelectorAll(sel)].map(e => e.textContent); if (found.length) tags[k] = found;
    }
    return {text: p.textContent, tags, style: [...p.querySelectorAll('em,strong,u,s')].map(e => getComputedStyle(e).fontStyle + '/' + getComputedStyle(e).fontWeight + '/' + getComputedStyle(e).textDecorationLine)};
  }));
  out.texts = texts;
  const at = s => texts.find(t => t.text.startsWith(s)) || assert.fail('no bubble ' + s);
  await page.screenshot({path: path.join(dir, SHOT + '.png')});
  // 1. The issue's message: each style in the bubble, with the words unchanged.
  const main = at('This is italic');
  assert.equal(main.text, 'This is italic, bold, gone, secret and run me now');
  assert.deepEqual(main.tags, {i: ['italic'], b: ['bold'], s: ['gone'], spoiler: ['secret'], code: ['run me']});
  // The spoiler is hidden until tapped, then shows.
  const spoiler = page.locator('.u-spoiler').first();
  out.spoilerBefore = await spoiler.evaluate(e => [e.classList.contains('shown'), getComputedStyle(e).color, getComputedStyle(e).backgroundColor]);
  assert.equal(out.spoilerBefore[0], false);
  assert.equal(out.spoilerBefore[1], out.spoilerBefore[2], 'hidden spoiler text is painted over');
  await spoiler.click(); await page.waitForTimeout(200);
  out.spoilerAfter = await spoiler.evaluate(e => [e.classList.contains('shown'), getComputedStyle(e).color, getComputedStyle(e).backgroundColor]);
  assert.equal(out.spoilerAfter[0], true); assert.notEqual(out.spoilerAfter[1], out.spoilerAfter[2]);
  assert.equal(await page.locator('.u-menu').count(), 0, 'tapping a spoiler opens no menu');
  // 2. Links and @mention chips keep working inside and next to formatting.
  const links = at('Hi ');
  assert.deepEqual(links.tags.u, ['the docs']); assert.deepEqual(links.tags.mention, ['@Miguel']);
  assert.equal(links.text, 'Hi @Miguel, see the docs and https://aiwizards.com/mac');
  assert.equal(links.tags.a.length, 2); assert.ok(links.tags.a.includes('docs'));
  out.hrefs = await page.locator('.u-row .u-text a:not(.u-mention)').evaluateAll(as => as.map(a => a.href));
  assert.deepEqual(out.hrefs, ['https://aiwizards.com/docs', 'https://aiwizards.com/mac']);
  // Quotes and code blocks.
  const quote = at('Quote of the day');
  assert.deepEqual(quote.tags.quote, ['Stay hungry, stay foolish.']); assert.deepEqual(quote.tags.pre, ['print("hi")']);
  // 4. The edit keeps its formatting.
  assert.deepEqual(at('Plan for').tags, {i: ['today']});
  // 3. The chat list preview is plain words.
  assert.match(out.preview, /This is italic, bold, gone, secret and run me now/); assert.doesNotMatch(out.preview, /[<>*_~]/);
  // Copied text is plain words.
  await page.locator('.u-row .u-message', {hasText: 'This is italic'}).last().click({button: 'right'});
  await page.locator('.u-menu .u-act', {hasText: 'Copy'}).click(); await page.waitForTimeout(400);
  out.copied = await page.evaluate(() => navigator.clipboard.readText());
  assert.equal(out.copied, 'This is italic, bold, gone, secret and run me now');
  // WhatsApp's own markers still render.
  page = await open();
  await page.locator('.u-person', {hasText: 'Jan'}).first().click(); await page.waitForTimeout(1500);
  out.whatsapp = await page.locator('.u-row .u-text').last().evaluate(p => [p.textContent, p.innerHTML]);
  assert.equal(out.whatsapp[0], 'An important note and old');
  assert.match(out.whatsapp[1], /<strong>important<\/strong> <em>note<\/em> and <s>old<\/s>/);
  assert.deepEqual(errors, []);
  console.log(JSON.stringify(out, null, 1));
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
