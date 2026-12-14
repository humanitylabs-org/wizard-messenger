// Issue 801: an e-mail address in a Slack message showed the e-mail domain's website card and "edited".
// AGENT_STAGE_DIR=<dir> python3 tests/email_preview_stage.py <port> (background), then
// AGENT_STAGE_DIR=<dir> SHELL_DIR=<wizard-ux>/web PLAYWRIGHT_MODULE=... node tests/email_preview_browser.cjs [outdir]
// On a phone (412 px) it opens the Slack chat and checks: the e-mail-only message has no card and no "edited"; the
// message with a real link keeps its card and no "edited"; a real text edit still says "edited".
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path');
const dir = process.env.AGENT_STAGE_DIR;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const out = path.resolve(process.argv[2] || dir); fs.mkdirSync(out, {recursive: true});
(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({viewport: {width: 412, height: 915}, deviceScaleFactor: 2, isMobile: true, hasTouch: true});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  const WEB = process.env.SHELL_DIR, TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};
  await ctx.route('**/wizard-os-home/**', r => {
    const f = WEB && path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
    if (!f || !fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
    return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(st.origin + '/');
  await page.locator('.u-person', {hasText: 'development'}).first().tap();
  await page.locator('.u-thread-body .u-row[data-id="$typo"]').waitFor({timeout: 30000});
  await page.waitForTimeout(1500);
  let failed = 0;
  const check = (ok, what) => { console.log((ok ? 'ok   ' : 'FAIL ') + what); if (!ok) failed++; };
  const row = id => page.locator(`.u-thread-body .u-row[data-id="${id}"]`);
  check(await row('$mail').locator('.u-link-card').count() === 0, 'e-mail only: no preview card');
  check(await row('$mail').locator('.u-edited').count() === 0, 'e-mail only: no "edited"');
  check(await row('$link').locator('.u-link-card').count() === 1, 'real link + e-mail: keeps its card');
  check(await row('$link').locator('.u-edited').count() === 0, 'real link + e-mail: no "edited" for the preview');
  check(await row('$typo').locator('.u-edited').count() === 1, 'real text edit: "edited"');
  check(errors.length === 0, 'no page errors ' + errors.join(' | '));
  await page.screenshot({path: path.join(out, 'email-preview.png')});
  await browser.close();
  console.log(failed ? `${failed} failed` : 'all ok');
  process.exit(failed ? 1 : 0);
})();
