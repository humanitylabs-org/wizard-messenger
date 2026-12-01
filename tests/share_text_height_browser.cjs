// Issue 536: text placed in the composer without typing (a share from Wizard Chats, a saved draft, the box's own
// draft) sizes the message box exactly like typed text: one line stays one line, a few lines fit, a long text stops
// at the 140 px cap and scrolls inside. Typing still grows and shrinks it.
// Synthetic API, no container and no shell (WizardApp.share is a stub):
//   PLAYWRIGHT_MODULE=... node tests/share_text_height_browser.cjs [outdir]
// STATIC_DIR=<other checkout>/static runs it against another build (the Before shots).
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'share-text-shots');
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const now = Date.now(), min = 60e3;
const mk = (id, name) => ({id, display_name: name, avatar: null, identities: [{id: id + '-i', network: 'whatsapp', kind: 'person', label: name}], labels: [], unread: 0, muted: false,
  low_priority: false, last: {text: 'Hi', timestamp: now - min, outgoing: false}, language: '', peer_read_ts: 0});
const people = [mk('ann', 'Ann Lee'), mk('bob', 'Bob Ray'), mk('cat', 'Cat Moe'), mk('dan', 'Dan Fox'), mk('eve', 'Eve Kim')];
const lines = n => Array.from({length: n}, (_, i) => 'Line ' + (i + 1) + ' of the reply').join('\n');
const CAP = 140, ONE = 44;

async function run(browser, {width, height, scheme, mobile}) {
  const tag = width + '-' + scheme;
  const ctx = await browser.newContext({viewport: {width, height}, deviceScaleFactor: 2, colorScheme: scheme, hasTouch: mobile, isMobile: mobile});
  await ctx.addInitScript(() => {
    const noop = () => {};
    window.__receive = null;
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop},
      share: {receive(o) { window.__receive = o.receive; return true; }, targets: () => Promise.resolve(true), check: () => Promise.resolve(0)}};
    const mark = () => { const r = document.documentElement; if (!r) return false; r.dataset.wzHosted = ''; return true; };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
  });
  const page = await ctx.newPage(), errors = [], sends = [];
  page.on('pageerror', e => errors.push(e.message));
  // The box keeps a 3-line draft for Eve (written on another device): opening her chat restores it.
  const boxDraft = {id: 'd1', person_id: 'eve', identity_id: 'eve-i', text: lines(3), state: 'draft', revision: 1, attachments: [], updated: now};
  const ownKey = '11'.repeat(32), identity = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
  await page.route('https://messenger.test/**', async route => {
    const req = route.request(), url = new URL(req.url()), p = url.pathname.slice(1), method = req.method();
    const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
    if (/\/(send|messages)$/.test(p) && method !== 'GET') sends.push(p);
    if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
    if (p === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: []})});
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity});
    if (p === 'api/contacts') return ok({contacts: []});
    if (p === 'api/invites') return ok({invites: []});
    if (p === 'api/dms') return ok({dms: []});
    if (p.startsWith('api/unified/agent-chat')) return ok({entries: [], unread: 0, urgent: false, reports_unread: 0, sweep_open: false, read_at: 0});
    if (p === 'api/unified/people') return ok({people, seq: 5});
    if (p === 'api/unified/groups') return ok({groups: [], seq: 5});
    if (p === 'api/unified/directory') return ok({people, groups: []});
    const pm = /^api\/unified\/people\/(\w+)$/.exec(p);
    if (pm && method === 'GET') { const person = people.find(x => x.id === pm[1]); return ok({person, messages: [{id: '$hi-' + pm[1], identity_id: person.id + '-i', network: 'whatsapp', sender: person.display_name, outgoing: false, original: 'Hi', msgtype: 'm.text', timestamp: now - min, reactions: []}], has_more: false, next_cursor: null, seq: 5, typing: []}); }
    if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
    if (p === 'api/drafts' && method === 'GET') return ok({drafts: [boxDraft]});
    if (p === 'api/drafts' && method === 'POST') { const b = JSON.parse(req.postData()); return ok({draft: {id: 'n' + Date.now(), person_id: b.person_id, identity_id: b.identity_id, text: b.text, state: 'draft', revision: 1, attachments: [], updated: Date.now()}}); }
    if (p.startsWith('api/drafts/')) { if (method === 'DELETE') return ok({}); const b = method === 'POST' ? JSON.parse(req.postData()) : {}; return ok({draft: {...boxDraft, id: p.split('/')[2], text: b.text ?? boxDraft.text, revision: 2}}); }
    if (p.startsWith('api/')) return ok({});
    const file = path.join(root, p || 'index.html');
    if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
  });
  await page.goto('https://messenger.test/');
  await page.locator('.u-person', {hasText: 'Ann Lee'}).first().waitFor({timeout: 20000});
  await page.waitForTimeout(1200);
  const box = () => page.locator('.u-composer textarea');
  const measure = async () => {
    await box().waitFor({timeout: 10000});
    await page.waitForTimeout(400); // a few frames, as an owner would see it
    return box().evaluate(t => ({h: Math.round(t.getBoundingClientRect().height), sh: t.scrollHeight, ch: t.clientHeight, value: t.value}));
  };
  const back = async () => { await page.evaluate(() => window.MessengerUnified?.back?.()); await page.waitForTimeout(300); if (await box().count()) { await page.goBack(); await page.waitForTimeout(300); } };
  const fits = (m, label) => {
    // Fitted: the whole text shows (no hidden overflow) and the box is taller than one line.
    assert.ok(m.h > ONE + 10 && m.h <= CAP + 1, label + ': box grows past one line: ' + JSON.stringify(m));
    assert.ok(m.sh <= m.ch + 1, label + ': all lines show, nothing hidden: ' + JSON.stringify(m));
  };
  const result = {};
  const share = (text, target, id) => page.evaluate(([text, target, id]) => window.__receive({id, kind: 'text', text, target}), [text, target, id]);

  // 1. One line shared to Ann: the box stays one line tall.
  assert.equal(await share('Just one line', 'ann', 's1'), true);
  let m = await measure(); result.one = m.h;
  assert.equal(m.value, 'Just one line');
  assert.ok(m.h <= ONE + 1, 'one shared line keeps the box at one line: ' + JSON.stringify(m));
  await back();

  // 2. Five lines shared to Bob: the box opens fitted to all five lines.
  assert.equal(await share(lines(5), 'bob', 's2'), true);
  m = await measure(); result.five = m.h;
  fits(m, 'five shared lines');
  await page.screenshot({path: path.join(out, tag + '-five-lines.png')});
  await back();

  // 3. Thirty lines through the Send to… picker (no person picked in Wizard): capped at 140 px, scrolls inside.
  const third = share(lines(30), null, 's3');
  await page.locator('.u-directory-row', {hasText: 'Cat Moe'}).waitFor({timeout: 10000});
  await page.locator('.u-directory-row', {hasText: 'Cat Moe'}).click();
  assert.equal(await third, true);
  m = await measure(); result.thirty = m.h;
  assert.ok(Math.abs(m.h - CAP) <= 1, 'thirty shared lines cap the box at 140 px: ' + JSON.stringify(m));
  assert.ok(m.sh > m.ch + 100, 'the rest scrolls inside the box: ' + JSON.stringify(m));
  await page.screenshot({path: path.join(out, tag + '-thirty-lines.png')});
  await back();

  // 4. Reopening Bob's chat with his saved 5-line draft: fitted again.
  await page.locator('.u-person', {hasText: 'Bob Ray'}).first().click();
  m = await measure(); result.reopen = m.h;
  assert.equal(m.value, lines(5));
  fits(m, 'reopened saved draft');
  await back();

  // 5. The box's own draft (Eve, 3 lines, kept on the box) restored into an empty composer: fitted.
  await page.locator('.u-person', {hasText: 'Eve Kim'}).first().click();
  await page.waitForFunction(() => document.querySelector('.u-composer textarea')?.value.includes('Line 3'), null, {timeout: 10000});
  m = await measure(); result.server = m.h;
  fits(m, 'box draft restored');
  await back();

  // 6. Typing still grows and shrinks the box.
  await page.locator('.u-person', {hasText: 'Dan Fox'}).first().click();
  await box().waitFor();
  await box().click();
  await page.keyboard.type('a');
  const typed1 = (await measure()).h;
  for (let i = 0; i < 4; i++) { await page.keyboard.press('Shift+Enter'); await page.keyboard.type('b'); }
  const typed5 = (await measure()).h;
  await box().fill(''); await box().dispatchEvent('input');
  const cleared = (await measure()).h;
  result.typed = [typed1, typed5, cleared];
  assert.ok(typed1 <= ONE + 1 && typed5 > typed1 + 40 && cleared <= ONE + 1, 'typing grows and shrinks as before: ' + result.typed);

  assert.deepEqual(sends, [], 'nothing is ever sent');
  assert.deepEqual(errors, []);
  await ctx.close();
  return result;
}

(async () => {
  const browser = await chromium.launch();
  const report = {};
  for (const v of [{width: 412, height: 860, scheme: 'dark', mobile: true}, {width: 412, height: 860, scheme: 'light', mobile: true}, {width: 1280, height: 860, scheme: 'dark', mobile: false}]) {
    report[v.width + '-' + v.scheme] = await run(browser, v);
  }
  console.log(JSON.stringify({report, shots: out}, null, 2));
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
