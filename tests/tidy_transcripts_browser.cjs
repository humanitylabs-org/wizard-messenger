// Issue 861: Transcribe on a voice note saves a tidied transcript (paragraphs, punctuation, capitals) with no switch,
// on the real page served by the real ViewServer (tests/tidy_transcripts_stage.py: synthetic Wizard chat 'Ana Wizard',
// stand-in Wizard Tinfoil app). Wizard's speech-to-text (WizardApp.voice.transcribe) is stubbed with one raw block;
// everything else is production code. Phone 390x844, desktop 1440x900 and narrow desktop 900x800 each transcribe
// one voice note and must show two paragraphs. EXPECT=old only takes the shots (the raw block before the fix).
// AGENT_STAGE_DIR=<dir> python tests/tidy_transcripts_stage.py <port> &  then
// WIZARD_WEB_DIR=<wizard-ux>/web node tests/tidy_transcripts_browser.cjs [outdir]
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR || process.exit(2);
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const out = path.resolve(process.argv[2] || dir); fs.mkdirSync(out, {recursive: true});
const SIZES = {phone: {width: 390, height: 844}, wide: {width: 1440, height: 900}, narrow: {width: 900, height: 800}};
const mustFix = process.env.EXPECT !== 'old';
const WEB = process.env.WIZARD_WEB_DIR || process.exit(2);
const RAW = 'hey its me so about saturday i can come at five then on sunday we could go hiking';
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};

async function run(browser, name, viewport) {
  const phone = viewport.width < 640;
  const ctx = await browser.newContext({viewport, deviceScaleFactor: 1, colorScheme: 'dark', ...(phone ? {isMobile: true, hasTouch: true} : {})});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const f = path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
    if (!fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
    return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
  });
  await ctx.addInitScript(raw => {
    const voice = {transcribe: async () => ({text: raw})};
    // The shell's frozen WizardApp (wizard-ux app-client.js) with only its speech-to-text swapped for the raw block.
    let app;
    Object.defineProperty(window, 'WizardApp', {configurable: true, get: () => app,
      set: v => { app = Object.create(v); Object.defineProperty(app, 'voice', {value: voice}); }});
    if (!window.WizardApp) window.WizardApp = {ready() {}, update: {hold: () => ({release() {}})}, back: {register() {}}, on() {}, nav: {}, toast() {}, badge: {set() {}}};
  }, RAW);
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(st.origin + '/');
  const row = page.locator('.u-person', {hasText: 'Ana Wizard'}).first(); await row.waitFor({timeout: 20000});
  if (phone) await row.tap(); else await row.click();
  await page.locator('.u-thread-body .u-row').first().waitFor();
  await page.waitForTimeout(800);
  const button = page.locator('.u-transcribe').last();
  await button.waitFor({timeout: 8000});
  const before = await page.locator('.u-transcript:not([hidden])').count();
  await button.scrollIntoViewIfNeeded();
  if (phone) await button.tap(); else await button.click();
  await page.waitForFunction(n => document.querySelectorAll('.u-transcript:not([hidden])').length > n, before, {timeout: 15000});
  await page.waitForTimeout(400);
  const shown = page.locator('.u-transcript:not([hidden])').last();
  await shown.scrollIntoViewIfNeeded();
  const text = await shown.evaluate(p => p.textContent);
  const lines = await shown.evaluate(p => Math.round(p.getBoundingClientRect().height / parseFloat(getComputedStyle(p).lineHeight || '20')));
  await page.screenshot({path: path.join(out, name + '.png')});
  const r = {name, text, lines, errors};
  if (!mustFix) return r;
  assert.ok(/\n\n/.test(text), name + ': two paragraphs ' + JSON.stringify(text));
  assert.ok(/^Hey /.test(text) && /\.$/.test(text), name + ': capitals and punctuation ' + JSON.stringify(text));
  assert.equal(text.replace(/[^a-z0-9]/gi, '').toLowerCase(), RAW.replace(/[^a-z0-9]/gi, ''), name + ': same words');
  assert.deepEqual(errors, [], name + ' page errors');
  return r;
}

(async () => {
  const browser = await chromium.launch({headless: true});
  try {
    for (const [name, vp] of Object.entries(SIZES)) console.log(JSON.stringify(await run(browser, name, vp)));
    const calls = JSON.parse(fs.existsSync(path.join(dir, 'tinfoil.json')) ? fs.readFileSync(path.join(dir, 'tinfoil.json')) : '[]');
    console.log('tinfoil calls', calls.length);
    if (mustFix) {
      assert.ok(calls.length >= 1 && calls.every(c => c.path === '/v1/chat/completions' && c.user === RAW), 'went through the Tinfoil app ' + JSON.stringify(calls));
      console.log('ALL PASS tidy_transcripts_browser');
    }
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
