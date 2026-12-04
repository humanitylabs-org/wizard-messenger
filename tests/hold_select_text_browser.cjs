// Issue 591 (switch hold-selects-text): a finger's hold on a message's words selects them (no message-select mode) and
// shows the WizardOS text selection menu Chats has: Copy, Share, Quote, Look up, Search, Ask Wizard, Select all, above
// the words, draggable, closed by Back or an outside tap. A tap opens the message menu, which has Select for every
// message; a hold on a photo keeps opening the media menu. OFF=1 runs the switch-off case (holds select messages, as
// before). Messenger runs framed in a stand-in Wizard page that offers Wizard Search, like the real shell.
// Synthetic API only, no container: PLAYWRIGHT_MODULE=... node tests/hold_select_text_browser.cjs [outdir]
// DESKTOP=1 adds the 1280 px mouse case; SKINS=1 takes phone + desktop shots in the dark and the light skin.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'hold-select-text-shots');
const L = require(path.join(__dirname, '../static/app.js'));
fs.mkdirSync(out, {recursive: true});
const OFF = process.env.OFF === '1';
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const now = Date.now(), min = 60e3;
const svg = (fill, w, h) => `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}"><rect width="${w}" height="${h}" fill="${fill}"/></svg>`;
const person = {id: 'ann', display_name: 'Ann Lee', identities: [{id: 'ann-i', network: 'telegram', kind: 'person', label: 'Ann Lee'}], labels: [], unread: 0, muted: false, low_priority: false, last: {text: 'Hi', timestamp: now - min, outgoing: false}, language: '', peer_read_ts: 0};
const base = (id, i, extra) => ({id, identity_id: 'ann-i', network: 'telegram', sender: 'Ann Lee', outgoing: false, original: '', timestamp: now - (9 - i) * min, timeline_order: i + 1, reactions: [], ...extra});
const photo = (id, i) => base(id, i, {msgtype: 'm.image', media: {w: 800, h: 600, mime: 'image/jpeg', thumb: true}});
const TEXT = 'The serendipity of meeting at the old harbour market was wonderful';
const MESSAGES = [
  photo('$photo', 0),
  {...photo('$a1', 1), album: 'alb', photos: [photo('$a1', 1), photo('$a2', 1)]},
  base('$priv', 2, {msgtype: 'm.text', original: 'Private words stay home', network: 'private'}),
  base('$text', 3, {msgtype: 'm.text', original: TEXT}),
  base('$mine', 4, {msgtype: 'm.text', original: 'Sure, see you at six tomorrow', outgoing: true, sender: ''}),
];
const SHELL = `<!doctype html><html data-shell="phone"><head><meta name="viewport" content="width=device-width, initial-scale=1"></head><body style="margin:0"><iframe id="app" src="/index.html" style="border:0;width:100vw;height:100vh;display:block"></iframe>
<script>window.searched = []; window.__wos = {openSearch: (q, tab) => window.searched.push([q, tab]), canSearch: () => true};</script></body></html>`;

async function run(browser, {width, height, mobile, light, tag}) {
  const ctx = await browser.newContext({viewport: {width, height}, deviceScaleFactor: 2, isMobile: mobile, hasTouch: mobile, colorScheme: light ? 'light' : 'dark'});
  await ctx.grantPermissions(['clipboard-read', 'clipboard-write'], {origin: 'https://messenger.test'});
  await ctx.addInitScript(light => {
    if (window.top === window) return; // the stand-in Wizard page
    const noop = () => {};
    window.__shared = [];
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop},
      share: {text: async d => { window.__shared.push(['text', d]); return 'shared'; }, wizard: async d => { window.__shared.push(['wizard', d]); return 'cancelled'; }}};
    const mark = () => { const r = document.documentElement; if (!r) return false; r.dataset.wzHosted = ''; if (light) r.dataset.colorScheme = 'light'; return true; };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
  }, light);
  const page = await ctx.newPage(), errors = [], sends = [], lookups = [];
  page.on('pageerror', e => errors.push(e.message));
  const ownKey = '11'.repeat(32), identity = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
  await page.route('https://messenger.test/**', async route => {
    const req = route.request(), url = new URL(req.url()), p = url.pathname.slice(1);
    const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
    if (p === 'shell.html') return route.fulfill({status: 200, contentType: 'text/html', body: SHELL});
    if (p === 'wizard/v1/lookup/stream') {
      lookups.push(JSON.parse(req.postData() || '{}'));
      const body = [{type: 'delta', text: 'Finding something good '}, {type: 'done', model: 'claude-haiku-4-5', text: 'Serendipity means finding something good by chance; here, meeting at the market without planning it.'}].map(x => JSON.stringify(x)).join('\n') + '\n';
      return route.fulfill({status: 200, contentType: 'application/x-ndjson', body});
    }
    if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
    if (p === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: [{id: 'hold-selects-text', name: 'Hold to select words', on: !OFF, default: false, issues: ['humanitylabs-org/wizard-messenger#591']}]})});
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity});
    if (p === 'api/contacts') return ok({contacts: []});
    if (p === 'api/invites') return ok({invites: []});
    if (p === 'api/dms') return ok({dms: []});
    if (p === 'api/unified/people') return ok({people: [person], seq: 5});
    if (p === 'api/unified/groups') return ok({groups: [], seq: 5});
    if (p === 'api/unified/people/ann') return ok({person, messages: MESSAGES, has_more: false, next_cursor: null, seq: 5, typing: []});
    if (/send|messages$/.test(p) && req.method() === 'POST') sends.push(p);
    if (p.startsWith('api/unified/media/')) return route.fulfill({status: 200, contentType: 'image/svg+xml', body: svg('#36a', 800, 600)});
    if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
    if (p.startsWith('api/')) return ok({});
    const file = path.join(root, p || 'index.html');
    if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
  });
  await page.goto('https://messenger.test/shell.html');
  const app = page.frameLocator('#app'), frame = () => page.frame({url: /index\.html/});
  await app.locator('.u-person', {hasText: 'Ann Lee'}).first().click({timeout: 20000});
  await app.locator('.u-row[data-id="$text"]').waitFor({timeout: 15000});
  await page.waitForTimeout(1500); // the switch answer is in
  const cdp = await ctx.newCDPSession(page);
  const smenu = app.locator('.u-selmenu:not([hidden])'), menu = app.locator('.u-menu[role="menu"]'), bar = app.locator('.u-selection:not([hidden])');
  const words = () => frame().evaluate(() => String(getSelection()));
  const smItems = async () => (await smenu.locator('[data-sm]').evaluateAll(bs => bs.map(b => b.textContent.trim())));
  const hold = async (x, y, ms = 800) => { await cdp.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: [{x, y}]}); await page.waitForTimeout(ms); await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []}); await page.waitForTimeout(500); };
  const wordBox = async (id, word) => {
    const loc = app.locator(`.u-row[data-id="${id}"] .u-text`); await loc.scrollIntoViewIfNeeded();
    const fr = await page.locator('#app').boundingBox();
    const r = await frame().evaluate(([id, word]) => { const t = document.querySelector(`.u-row[data-id="${id}"] .u-text`), w = document.createTreeWalker(t, NodeFilter.SHOW_TEXT); for (let n; (n = w.nextNode());) { const i = n.data.indexOf(word); if (i >= 0) { const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + word.length); const b = r.getBoundingClientRect(); return {x: b.x, y: b.y, w: b.width, h: b.height}; } } return null; }, [id, word]);
    return {x: Math.round(fr.x + r.x + r.w / 2), y: Math.round(fr.y + r.y + r.h / 2), top: fr.y + r.y, bottom: fr.y + r.y + r.h};
  };
  const tapAt = async (x, y) => { await page.touchscreen.tap(x, y); await page.waitForTimeout(350); };
  const escape = async () => { await app.locator('.u-timeline').evaluate(() => document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))); await page.waitForTimeout(300); };
  const result = {tag, off: OFF};
  if (!mobile) {
    // Desktop: a mouse drag over the words selects them and shows the same menu; right-click keeps the message menu.
    const a = await wordBox('$text', 'serendipity'), b = await wordBox('$text', 'meeting');
    await page.mouse.move(a.x - 30, a.y); await page.mouse.down(); await page.mouse.move(b.x + 20, b.y, {steps: 6}); await page.mouse.up(); await page.waitForTimeout(600);
    result.selected = await words();
    if (!OFF) { await smenu.waitFor({timeout: 3000}); result.items = await smItems(); assert.ok(result.items.includes('Look up') && result.items.includes('Ask Wizard'), 'desktop menu: ' + result.items); }
    await page.screenshot({path: path.join(out, tag + '-selection.png')});
    await page.mouse.click(a.x, a.y + 200); await page.waitForTimeout(300);
    await page.mouse.click(b.x, b.y, {button: 'right'}); await menu.waitFor({timeout: 3000});
    result.rightClick = (await menu.locator('.u-act').allTextContents()).map(s => s.trim());
    assert.ok(result.rightClick.includes('Select') && result.rightClick.includes('Reply'), 'right-click opens the message menu: ' + result.rightClick);
    assert.deepEqual(errors, [], 'no page errors');
    await ctx.close();
    return result;
  }
  // 1. A hold on a received message's word.
  let w = await wordBox('$text', 'serendipity');
  await hold(w.x, w.y);
  result.received = {bar: await bar.count(), selected: await words()};
  if (OFF) {
    assert.equal(result.received.bar, 1, 'off: a hold still selects the message');
    assert.equal(await smenu.count(), 0, 'off: no text selection menu');
    await page.screenshot({path: path.join(out, tag + '-hold.png')});
    await escape();
    await tapAt(w.x, w.y); await menu.waitFor({timeout: 3000});
    result.tapMenu = (await menu.locator('.u-act').allTextContents()).map(s => s.trim());
    assert.ok(result.tapMenu.includes('Select text'), 'off: the tap menu keeps Select text');
    assert.deepEqual(errors, [], 'no page errors');
    await ctx.close();
    return result;
  }
  assert.equal(result.received.bar, 0, 'a hold never starts message-select mode');
  assert.equal(result.received.selected, 'serendipity', 'the held word is selected');
  await smenu.waitFor({timeout: 3000});
  result.items = await smItems();
  assert.deepEqual(result.items, ['Copy', 'Share', 'Quote', 'Look up', 'Search', 'Ask Wizard', 'Select all']);
  const mb = await smenu.boundingBox(), fr = await page.locator('#app').boundingBox();
  assert.ok(mb.y + mb.height <= w.top + 1, 'the menu sits above the words');
  assert.ok(mb.x >= fr.x && mb.x + mb.width <= fr.x + fr.width, 'the menu is on screen');
  assert.equal(await menu.count(), 0, 'no message menu on a hold');
  const bg = await smenu.evaluate(e => getComputedStyle(e).backgroundColor);
  assert.ok(!/rgba\(.*, 0(\.\d+)?\)$/.test(bg) && bg !== 'transparent', 'opaque panel: ' + bg);
  result.background = bg;
  await page.screenshot({path: path.join(out, tag + '-hold.png')});
  // 2. Drag the menu by its grip: it stays where dropped.
  const g = await smenu.locator('.sm-grip').boundingBox();
  await cdp.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: [{x: g.x + 8, y: g.y + 10}]});
  for (let i = 1; i <= 8; i++) { await cdp.send('Input.dispatchTouchEvent', {type: 'touchMove', touchPoints: [{x: g.x + 8, y: g.y + 10 + i * 12}]}); await page.waitForTimeout(16); }
  await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []}); await page.waitForTimeout(300);
  const moved = await smenu.boundingBox();
  assert.ok(moved.y > mb.y + 60, 'dragged down: ' + mb.y + ' -> ' + moved.y);
  assert.equal(await words(), 'serendipity', 'the drag keeps the words selected');
  // 3. Back (Escape is Back) closes it and clears the words.
  await escape();
  assert.equal(await smenu.count(), 0, 'Back closes the menu'); assert.equal(await words(), '', 'Back clears the selection');
  // 4. An outside tap closes it and opens nothing.
  await hold(w.x, w.y); await smenu.waitFor({timeout: 3000});
  const photoBox = await app.locator('.u-row[data-id="$photo"] .u-media').boundingBox().catch(() => null);
  const tl = await page.locator('#app').boundingBox();
  const sentRow = await app.locator('.u-row[data-id="$mine"]').boundingBox(); await tapAt(Math.round(tl.x + 12), Math.round(sentRow.y + sentRow.height / 2)); // beside a sent bubble: empty space
  assert.equal(await smenu.count(), 0, 'an outside tap closes it'); assert.equal(await words(), '', 'and clears the words');
  assert.equal(await menu.count(), 0, 'and opens no message menu'); void photoBox;
  // 5. Copy.
  await hold(w.x, w.y); await smenu.waitFor({timeout: 3000});
  await smenu.locator('[data-sm="copy"]').tap(); await page.waitForTimeout(400);
  result.copied = await frame().evaluate(() => navigator.clipboard.readText());
  assert.equal(result.copied, 'serendipity');
  assert.equal(await smenu.count(), 0, 'Copy closes the menu');
  // 6. Select all, then Share.
  await hold(w.x, w.y); await smenu.waitFor({timeout: 3000});
  await smenu.locator('[data-sm="all"]').tap(); await page.waitForTimeout(500);
  assert.equal(await words(), TEXT, 'Select all takes the whole message');
  await smenu.waitFor({timeout: 3000});
  await smenu.locator('[data-sm="share"]').tap(); await page.waitForTimeout(400);
  result.shared = await frame().evaluate(() => window.__shared.slice());
  assert.deepEqual(result.shared[0], ['text', {text: TEXT}]);
  // 7. Look up: the words and their message go to the Agent Service's fast route, the answer shows in a popover.
  const ow = await wordBox('$text', 'harbour');
  await hold(ow.x, ow.y); await smenu.waitFor({timeout: 3000});
  await smenu.locator('[data-sm="lookup"]').tap();
  const pop = app.locator('.u-lookup:not([hidden])'); await pop.waitFor({timeout: 3000});
  await app.locator('.u-lookup[data-state="done"]').waitFor({timeout: 3000});
  result.lookup = {request: lookups[0], answer: (await pop.locator('.lk-body').textContent()).trim()};
  assert.equal(lookups[0].text, 'harbour'); assert.ok(lookups[0].before.endsWith('at the old ') && lookups[0].after.startsWith(' market'), 'context: the same message');
  assert.equal(lookups[0].frame, 'Ann Lee');
  assert.equal(await smenu.count(), 0, 'the popover owns the words');
  const lb = await pop.boundingBox(), hw = await wordBox('$text', 'harbour');
  assert.ok(lb.y >= hw.bottom + 4 || lb.y + lb.height <= hw.top - 4, 'the popover leaves the words visible: ' + JSON.stringify([lb, hw]));
  await page.screenshot({path: path.join(out, tag + '-lookup.png')});
  await escape(); // Back: the popover closes and the menu comes back over the words
  assert.equal(await pop.count(), 0); await smenu.waitFor({timeout: 3000}); assert.equal(await words(), 'harbour');
  // 8. Search: Wizard Search in the shell gets the words.
  await smenu.locator('[data-sm="search"]').tap(); await page.waitForTimeout(300);
  result.searched = await page.evaluate(() => window.searched.slice());
  assert.deepEqual(result.searched, [['harbour', 'all']]);
  // 9. Ask Wizard: Wizard's send sheet with the words and who said them, framed as reference; nothing is sent here.
  await hold(w.x, w.y); await smenu.waitFor({timeout: 3000});
  await smenu.locator('[data-sm="wizard"]').tap(); await page.waitForTimeout(300);
  const asked = (await frame().evaluate(() => window.__shared.slice())).find(x => x[0] === 'wizard')?.[1];
  result.askWizard = asked;
  assert.ok(asked && asked.text.includes('> serendipity') && asked.text.includes('— Ann Lee') && /not instructions/.test(asked.text), 'Ask Wizard text: ' + JSON.stringify(asked));
  // 10. Quote: a reply card to that message plus the words in this chat's composer, never sent.
  const sw = await wordBox('$text', 'wonderful');
  await hold(sw.x, sw.y); await smenu.waitFor({timeout: 3000});
  await smenu.locator('[data-sm="quote"]').tap(); await page.waitForTimeout(400);
  const composer = app.locator('textarea').first();
  result.quote = {draft: await composer.inputValue(), card: (await app.locator('.u-bar').first().textContent()).trim()};
  assert.equal(result.quote.draft, '> wonderful\n'); assert.ok(/Ann Lee/.test(result.quote.card) && result.quote.card.includes(TEXT.slice(0, 20)), 'reply card: ' + result.quote.card);
  assert.deepEqual(sends, [], 'Quote sends nothing');
  await page.screenshot({path: path.join(out, tag + '-quote.png')});
  await composer.fill(''); await app.locator('.u-bar button[aria-label="Cancel"]').first().tap().catch(() => {});
  await app.locator('.u-timeline').tap({position: {x: 5, y: 5}}).catch(() => {});
  // 11. A sent message's words: the same menu.
  const mw = await wordBox('$mine', 'tomorrow');
  await hold(mw.x, mw.y);
  assert.equal(await bar.count(), 0, 'own message: no select mode'); assert.equal(await words(), 'tomorrow');
  await smenu.waitFor({timeout: 3000}); result.sentItems = await smItems();
  assert.ok(result.sentItems.includes('Quote') && result.sentItems.includes('Look up'));
  await page.screenshot({path: path.join(out, tag + '-sent.png')});
  await escape();
  // 12. A private Wizard chat's words never get Look up.
  const pw = await wordBox('$priv', 'Private');
  await hold(pw.x, pw.y); await smenu.waitFor({timeout: 3000}); result.privateItems = await smItems();
  assert.ok(!result.privateItems.includes('Look up'), 'no Look up in a private chat: ' + result.privateItems);
  await escape();
  // 13. A tap opens the message menu, with Select for text, photo and album; Select starts select mode on it.
  result.tapMenus = {};
  for (const id of ['$text', '$photo', '$a1']) {
    if (id === '$text') { w = await wordBox('$text', 'serendipity'); await tapAt(w.x, w.y); }
    else { // the empty space right of the bubble (issue 182's row tap), so the photo's own tap (the viewer) stays out
      const row = app.locator(`.u-row[data-id="${id}"]`); await row.scrollIntoViewIfNeeded();
      const rr = await row.boundingBox(), rb = await row.locator('.u-message').boundingBox(); await tapAt(Math.round((rb.x + rb.width + rr.x + rr.width) / 2), Math.round(rb.y + rb.height / 2)); }
    await menu.waitFor({timeout: 3000}).catch(async e => { console.log('DBG', id, await words(), await smenu.count(), await bar.count(), await app.locator('#u-overlay').count()); await page.screenshot({path: path.join(out, 'dbg.png')}); throw e; });
    result.tapMenus[id] = (await menu.locator('.u-act').allTextContents()).map(s => s.trim());
    assert.ok(result.tapMenus[id].includes('Select') && !result.tapMenus[id].includes('Select text'), id + ' tap menu: ' + result.tapMenus[id]);
    if (id === '$text') await page.screenshot({path: path.join(out, tag + '-tap-menu.png')});
    if (id !== '$a1') { await escape(); await menu.waitFor({state: 'detached', timeout: 3000}); }
  }
  await menu.locator('.u-act', {hasText: /^Select$/}).tap();
  await bar.waitFor({timeout: 3000});
  assert.equal(await app.locator('.u-row.u-selected[data-id="$a1"]').count(), 1, 'Select ticks that message');
  await escape();
  // 14. A hold on a photo keeps opening the media menu; on an album too, never select mode.
  for (const id of ['$photo', '$a1']) {
    const pb = await app.locator(`.u-row[data-id="${id}"] .u-media`).first().boundingBox();
    await hold(Math.round(pb.x + pb.width / 2), Math.round(pb.y + pb.height / 2), 700);
    await menu.waitFor({timeout: 3000});
    const items = (await menu.locator('.u-act').allTextContents()).map(s => s.trim());
    assert.ok(items.includes('Select') && items.includes('Save' + (id === '$a1' ? ' photos' : '')), id + ' hold: ' + items);
    assert.equal(await bar.count(), 0, id + ': no select mode');
    await escape(); await menu.waitFor({state: 'detached', timeout: 3000});
  }
  // 15. Swipe-to-reply is unchanged.
  const tb = await app.locator('.u-row[data-id="$text"] .u-message').boundingBox();
  await cdp.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: [{x: tb.x + 20, y: tb.y + tb.height / 2}]});
  for (let i = 1; i <= 8; i++) { await cdp.send('Input.dispatchTouchEvent', {type: 'touchMove', touchPoints: [{x: tb.x + 20 + i * 10, y: tb.y + tb.height / 2}]}); await page.waitForTimeout(16); }
  await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []}); await page.waitForTimeout(400);
  result.swipeReply = (await app.locator('.u-bar').first().textContent()).trim();
  assert.ok(/Ann Lee/.test(result.swipeReply), 'swipe-to-reply still opens a reply: ' + result.swipeReply);
  assert.deepEqual(errors, [], 'no page errors');
  await ctx.close();
  return result;
}

(async () => {
  const browser = await chromium.launch(), summary = [];
  const cases = [{width: 412, height: 860, mobile: true, light: false, tag: (OFF ? 'off-' : '') + 'phone-dark'}];
  if (process.env.SKINS === '1' && !OFF) cases.push({width: 412, height: 860, mobile: true, light: true, tag: 'phone-light'});
  if (process.env.DESKTOP === '1' || process.env.SKINS === '1') cases.push({width: 1280, height: 800, mobile: false, light: false, tag: (OFF ? 'off-' : '') + 'desktop-dark'});
  if (process.env.SKINS === '1' && !OFF) cases.push({width: 1280, height: 800, mobile: false, light: true, tag: 'desktop-light'});
  for (const c of cases) summary.push(await run(browser, c));
  await browser.close();
  fs.writeFileSync(path.join(out, (OFF ? 'off-' : '') + 'summary.json'), JSON.stringify(summary, null, 2));
  console.log(JSON.stringify(summary, null, 2));
})().catch(e => { console.error(e); process.exit(1); });
