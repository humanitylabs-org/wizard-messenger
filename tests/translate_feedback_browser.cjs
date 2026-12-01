// Issue 530: tapping Translate must register at once (a spinner + "Translating…", disabled against double taps), the
// translation then replaces it, and a failure brings the link back with one plain error and Retry. It must also be
// fast: a browser whose built-in translator still has to download a language pack ('downloadable') must not make the
// tap wait for that download; the box's own model answers instead.
// Container-free: PLAYWRIGHT_MODULE=... node tests/translate_feedback_browser.cjs [outdir]  (BEFORE=1 STATIC_DIR=<main>/static)
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'translate-feedback-shots');
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const now = Date.now(), min = 60e3;
const person = {id: 'ann', display_name: 'Ann Lee', identities: [{id: 'ann-i', network: 'line', kind: 'person', label: 'Ann Lee'}], labels: [], unread: 0, muted: false, low_priority: false, last: {text: 'สวัสดี', timestamp: now - min, outgoing: false}, language: '', peer_read_ts: 0};
const MESSAGES = [{id: '$thai', identity_id: 'ann-i', network: 'line', sender: 'Ann Lee', outgoing: false, original: 'สวัสดีครับ เจอกันพรุ่งนี้', msgtype: 'm.text', timestamp: now - min, timeline_order: 1, reactions: []}];

// device: null (no built-in translator), or the availability the stub reports; createMs: how long create() takes.
// box: list of answers for the box translate route, in order ({ms, error} or {ms, text}).
async function run(browser, {device = null, createMs = 0, box = [{ms: 300, text: 'Hello (box)'}], shot}) {
  const ctx = await browser.newContext({viewport: {width: 412, height: 860}, deviceScaleFactor: 2, isMobile: true, hasTouch: true, colorScheme: 'dark'});
  await ctx.addInitScript(([device, createMs]) => {
    const noop = () => {};
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop}};
    const mark = () => { const r = document.documentElement; if (!r) return false; r.dataset.wzHosted = ''; return true; };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
    window.deviceCalls = [];
    delete window.Translator; delete window.LanguageDetector;
    if (device) {
      window.LanguageDetector = {availability: async () => 'available', create: async () => ({detect: async t => [{detectedLanguage: 'th', confidence: 0.97}]})};
      window.Translator = {availability: async () => device, create: async pair => {
        deviceCalls.push(['create', pair.sourceLanguage + '>' + pair.targetLanguage]);
        await new Promise(r => setTimeout(r, createMs));
        return {translate: async () => 'Hello (device)'};
      }};
    }
  }, [device, createMs]);
  const page = await ctx.newPage(), errors = [], boxCalls = [];
  page.on('pageerror', e => errors.push(e.message));
  const ownKey = '11'.repeat(32), identity = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
  const answers = box.slice();
  await page.route('https://messenger.test/**', async route => {
    const req = route.request(), url = new URL(req.url()), p = url.pathname.slice(1);
    const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
    if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
    if (p === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: []})});
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity});
    if (p === 'api/contacts') return ok({contacts: []});
    if (p === 'api/invites') return ok({invites: []});
    if (p === 'api/dms') return ok({dms: []});
    if (p === 'api/unified/people') return ok({people: [person], seq: 5});
    if (p === 'api/unified/groups') return ok({groups: [], seq: 5});
    if (p === 'api/unified/people/ann') return ok({person, messages: MESSAGES, has_more: false, next_cursor: null, seq: 5, typing: []});
    if (p.endsWith('/translate')) {
      boxCalls.push(Date.now());
      const a = answers.shift() || {ms: 0, text: 'Hello (box)'};
      await new Promise(r => setTimeout(r, a.ms));
      return ok({id: '$thai', translated: a.error ? null : a.text, error: a.error || null});
    }
    if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
    if (p.startsWith('api/')) return ok({});
    const file = path.join(root, p || 'index.html');
    if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
  });
  await page.goto('https://messenger.test/');
  await page.locator('.u-person', {hasText: 'Ann Lee'}).first().click({timeout: 20000});
  const row = page.locator('.u-row[data-id="$thai"]'); await row.waitFor({timeout: 15000});
  await row.getByRole('button', {name: 'Translate'}).waitFor({timeout: 5000});
  // The tap, and what the bubble shows in the same task (before any network or model answer could arrive).
  const tapAt = Date.now();
  const sync = await page.evaluate(() => {
    const q = () => document.querySelector('.u-row[data-id="$thai"] .u-translate');
    q().click();
    const b = q(); return {text: b?.textContent.trim(), disabled: !!b?.disabled, busy: b?.getAttribute('aria-busy'), spinner: !!b?.querySelector('.u-translate-spin')};
  });
  if (shot) await page.screenshot({path: path.join(out, shot + '-pending.png')});
  // A second tap while it works must not start a second translation.
  const box2 = await row.locator('.u-translate').boundingBox().catch(() => null);
  if (box2) await page.mouse.click(box2.x + 10, box2.y + box2.height / 2);
  const result = {sync, boxCalls, errors};
  await page.waitForFunction(() => /Show original|Retry/.test(document.querySelector('.u-row[data-id="$thai"] .u-translate')?.textContent || ''), null, {timeout: 15000}).catch(() => {});
  result.doneMs = Date.now() - tapAt;
  result.link = (await row.locator('.u-translate').textContent().catch(() => '')).trim();
  result.text = (await row.locator('.u-text').textContent()).trim();
  result.problem = await row.locator('.u-translate-error').allTextContents();
  if (shot) await page.screenshot({path: path.join(out, shot + '-done.png')});
  if (result.link === 'Retry') {
    await row.getByRole('button', {name: 'Retry'}).click();
    await row.getByRole('button', {name: 'Show original'}).waitFor({timeout: 5000}).catch(() => {});
    result.retryText = (await row.locator('.u-text').textContent()).trim();
    result.retryProblem = await row.locator('.u-translate-error').count();
    if (shot) await page.screenshot({path: path.join(out, shot + '-retried.png')});
  }
  result.deviceCalls = await page.evaluate(() => window.deviceCalls);
  await ctx.close();
  return result;
}

(async () => {
  const browser = await chromium.launch();
  const failures = [];
  const check = (name, fn) => { try { fn(); console.log('ok   ' + name); } catch (e) { failures.push(name); console.log('FAIL ' + name + ': ' + e.message); } };
  try {
    const pack = await run(browser, {device: 'downloadable', createMs: 8000, shot: 'pack'});
    console.log(JSON.stringify(pack));
    check('the tap shows Translating… with a spinner at once, disabled', () => {
      assert.equal(pack.sync.text, 'Translating…'); assert.equal(pack.sync.disabled, true); assert.equal(pack.sync.spinner, true);
    });
    check('a language pack to download does not hold the tap: the box answers in about a second', () => {
      assert.equal(pack.text, 'Hello (box)'); assert.ok(pack.doneMs < 1500, 'took ' + pack.doneMs + ' ms');
    });
    check('a second tap while working starts nothing more', () => assert.equal(pack.boxCalls.length, 1));
    check('no page errors', () => assert.deepEqual(pack.errors, []));

    const ready = await run(browser, {device: 'available', createMs: 50});
    console.log(JSON.stringify(ready));
    check('an installed device pack still translates on the device, box not asked', () => {
      assert.equal(ready.text, 'Hello (device)'); assert.equal(ready.boxCalls.length, 0); assert.equal(ready.sync.text, 'Translating…');
    });

    const fail = await run(browser, {box: [{ms: 400, error: 'Translation unavailable. You can send the original instead.'}, {ms: 100, text: 'Hello (box)'}], shot: 'fail'});
    console.log(JSON.stringify(fail));
    check('a failure brings the link back as Retry with one plain error', () => {
      assert.equal(fail.sync.text, 'Translating…'); assert.equal(fail.link, 'Retry');
      assert.deepEqual(fail.problem, ['Translation unavailable. You can send the original instead.']);
    });
    check('Retry translates and clears the error', () => { assert.equal(fail.retryText, 'Hello (box)'); assert.equal(fail.retryProblem, 0); });
  } finally { await browser.close(); }
  if (failures.length) { console.error('translate feedback browser: ' + failures.length + ' failed'); process.exit(1); }
  console.log('translate feedback browser: ok');
})().catch(e => { console.error(e); process.exit(1); });
