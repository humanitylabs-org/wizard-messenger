// Issue 923: the first tap on Translate must show the translation even when the chat replaces the message object
// while the request is in flight (a change-feed update or the fresh fetch over a saved copy). A second tap after a
// lost result must fetch again instead of only flipping a flag, and a box model that is still downloading
// (`preparing: true`) is retried by the app itself, with the result shown without another tap.
// Container-free: PLAYWRIGHT_MODULE=... node tests/translate_replaced_browser.cjs [outdir]  (STATIC_DIR=<main>/static to see it fail)
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'translate-replaced-shots');
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const now = Date.now(), min = 60e3;
const person = {id: 'ann', display_name: 'Ann Lee', identities: [{id: 'ann-i', network: 'line', kind: 'person', label: 'Ann Lee'}], labels: [], unread: 0, muted: false, low_priority: false, last: {text: 'สวัสดี', timestamp: now - min, outgoing: false}, language: '', peer_read_ts: 0};
const MESSAGE = {id: '$thai', identity_id: 'ann-i', network: 'line', sender: 'Ann Lee', outgoing: false, original: 'สวัสดีครับ เจอกันพรุ่งนี้', msgtype: 'm.text', timestamp: now - min, timeline_order: 1, reactions: []};

// box: answers for the translate route in order ({ms, text} | {ms, error, preparing}).
// replace: during the first translate request, the change feed delivers a fresh copy of the same message.
// edit: after the first result, the message is edited (new original): a tap must fetch its translation again.
// desk: a desktop window size (the shell's wide and narrow layouts share this bubble code).
async function run(browser, {box, replace = false, edit = false, shot, desk = null}) {
  const ctx = await browser.newContext(desk ? {viewport: desk, colorScheme: 'dark'} : {viewport: {width: 412, height: 860}, deviceScaleFactor: 2, isMobile: true, hasTouch: true, colorScheme: 'dark'});
  await ctx.addInitScript(() => {
    const noop = () => {};
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop}};
    const mark = () => { const r = document.documentElement; if (!r) return false; r.dataset.wzHosted = ''; return true; };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
    delete window.Translator; delete window.LanguageDetector; // no built-in translator: the box answers
  });
  const page = await ctx.newPage(), errors = [], boxCalls = [];
  page.on('pageerror', e => errors.push(e.message));
  const ownKey = '11'.repeat(32), identity = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
  const answers = box.slice();
  let inFlight = null; const started = new Promise(r => { inFlight = r; });
  let fed = false, seq = 5, hold = null;
  const pushFeed = rows => { seq += 1; const h = hold; hold = null; h?.({seq, people: [person], removed: [], messages: {ann: rows.map(r => ({...r, seq}))}, typing: {}}); return !!h; };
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
    if (p === 'api/unified/people/ann') return ok({person, messages: [{...MESSAGE}], has_more: false, next_cursor: null, seq: 5, typing: []});
    if (p.endsWith('/translate')) {
      boxCalls.push(Date.now()); inFlight();
      const a = answers.shift() || {ms: 0, text: 'Hello (box)'};
      await new Promise(r => setTimeout(r, a.ms));
      return ok({id: '$thai', translated: a.error ? null : a.text, error: a.error || null, ...(a.preparing ? {preparing: true} : {})});
    }
    if (p.startsWith('api/unified/updates')) {
      if (replace && !fed && Number(url.searchParams.get('since')) >= 5) {
        fed = true; await started; await new Promise(r => setTimeout(r, 200));
        // The row as the box held it before the translation was stored: no `translated`.
        seq = 6; return ok({seq: 6, people: [person], removed: [], messages: {ann: [{...MESSAGE, seq: 6}]}, typing: {}});
      }
      const r = await new Promise(res => { hold = res; setTimeout(() => res(null), 20000); });
      return ok(r || {seq});
    }
    if (p.startsWith('api/')) return ok({});
    const file = path.join(root, p || 'index.html');
    if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
  });
  await page.goto('https://messenger.test/');
  await page.locator('.u-person', {hasText: 'Ann Lee'}).first().click({timeout: 20000});
  const row = page.locator('.u-row[data-id="$thai"]'); await row.waitFor({timeout: 15000});
  await row.getByRole('button', {name: 'Translate'}).click({timeout: 5000});
  const settled = () => page.waitForFunction(() => { const b = document.querySelector('.u-row[data-id="$thai"] .u-translate'); return b && !b.disabled; }, null, {timeout: 20000}).catch(() => {});
  await page.waitForTimeout(300); await settled();
  const read = async () => ({link: (await row.locator('.u-translate').textContent().catch(() => '')).trim(), text: (await row.locator('.u-text').textContent()).trim(), problem: await row.locator('.u-translate-error').allTextContents()});
  const result = {first: await read(), boxCalls, errors};
  if (shot) await page.screenshot({path: path.join(out, shot + '-first-tap.png')});
  // Show original, then Translate again: both taps must show what they say.
  if (result.first.link === 'Show original') {
    await row.getByRole('button', {name: 'Show original'}).click(); await page.waitForTimeout(150); result.original = await read();
    await row.getByRole('button', {name: 'Translate'}).click(); await page.waitForTimeout(150); await settled(); result.again = await read();
  }
  if (edit) {
    for (let i = 0; i < 50 && !pushFeed([{...MESSAGE, original: 'แก้ไขแล้ว พรุ่งนี้บ่ายสอง', edited: true}]); i++) await page.waitForTimeout(100);
    await page.waitForFunction(() => /แก้ไข/.test(document.querySelector('.u-row[data-id="$thai"] .u-text')?.textContent || ''), null, {timeout: 10000}).catch(() => {});
    result.edited = await read();
    await row.locator('.u-translate').click(); await page.waitForTimeout(300); await settled(); result.editedTap = await read();
  }
  await ctx.close();
  return result;
}

(async () => {
  const browser = await chromium.launch();
  const failures = [];
  const check = (name, fn) => { try { fn(); console.log('ok   ' + name); } catch (e) { failures.push(name); console.log('FAIL ' + name + ': ' + e.message); } };
  try {
    const raced = await run(browser, {box: [{ms: 1500, text: 'Hello (box)'}], replace: true, shot: 'replaced'});
    console.log(JSON.stringify(raced));
    check('first tap shows the translation although the message was replaced mid-request', () => {
      assert.equal(raced.first.text, 'Hello (box)'); assert.equal(raced.first.link, 'Show original'); assert.deepEqual(raced.first.problem, []);
    });
    check('Show original then Translate flip the bubble, one box call in all', () => {
      assert.equal(raced.original?.text, MESSAGE.original); assert.equal(raced.original?.link, 'Translate');
      assert.equal(raced.again?.text, 'Hello (box)'); assert.equal(raced.boxCalls.length, 1);
    });
    check('no page errors', () => assert.deepEqual(raced.errors, []));

    for (const desk of [{width: 1440, height: 900}, {width: 900, height: 800}]) {
      const wide = await run(browser, {box: [{ms: 1500, text: 'Hello (box)'}], replace: true, desk, shot: 'replaced-' + desk.width});
      check('desktop ' + desk.width + ': first tap shows the translation although the message was replaced', () => {
        assert.equal(wide.first.text, 'Hello (box)'); assert.equal(wide.first.link, 'Show original'); assert.deepEqual(wide.errors, []);
      });
    }

    const edited = await run(browser, {box: [{ms: 100, text: 'Hello (box)'}, {ms: 100, text: 'Edited: tomorrow at two'}], edit: true});
    console.log(JSON.stringify(edited));
    check('an edited message offers Translate, and that tap fetches the new translation instead of doing nothing', () => {
      assert.equal(edited.edited?.link, 'Translate'); assert.equal(edited.editedTap?.text, 'Edited: tomorrow at two'); assert.equal(edited.boxCalls.length, 2);
    });

    const preparing = await run(browser, {box: [{ms: 100, error: 'The translation model is still downloading.', preparing: true}, {ms: 100, error: 'The translation model is still downloading.', preparing: true}, {ms: 100, text: 'Hello (box)'}], shot: 'preparing'});
    console.log(JSON.stringify(preparing));
    check('a model still downloading is retried by the app and the translation shows with no second tap', () => {
      assert.equal(preparing.first.text, 'Hello (box)'); assert.equal(preparing.first.link, 'Show original'); assert.equal(preparing.boxCalls.length, 3);
      assert.deepEqual(preparing.first.problem, []);
    });
  } finally { await browser.close(); }
  if (failures.length) { console.error('translate replaced browser: ' + failures.length + ' failed'); process.exit(1); }
  console.log('translate replaced browser: ok');
})().catch(e => { console.error(e); process.exit(1); });
