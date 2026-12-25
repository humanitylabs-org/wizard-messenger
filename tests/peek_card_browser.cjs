// Issue 957: hold (or right-click) a chat row shows a read-only peek card above the hold menu, instant from the
// row's last message, filled in from a background fetch, never marking the chat read. Synthetic API fixture only,
// no container/shell, same pattern as row_tap_menu_browser.cjs.
// PLAYWRIGHT_MODULE=... node tests/peek_card_browser.cjs [outdir]
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'peek-card-shots');
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const now = Date.now(), min = 60e3;
const person = {id: 'ann', display_name: 'Ann Lee', identities: [{id: 'ann-i', network: 'telegram', kind: 'person', label: 'Ann Lee'}],
  labels: [], unread: 3, muted: false, low_priority: false, last: {text: 'See you at six', timestamp: now - min, outgoing: false}, language: '', peer_read_ts: 0};
const MESSAGES = [{id: '$m1', identity_id: 'ann-i', network: 'telegram', sender: 'Ann Lee', outgoing: false, original: 'On my way', timestamp: now - 2 * min, timeline_order: 1, reactions: [], msgtype: 'm.text'},
  {id: '$m2', identity_id: 'ann-i', network: 'telegram', sender: 'Ann Lee', outgoing: false, original: 'See you at six', timestamp: now - min, timeline_order: 2, reactions: [], msgtype: 'm.text'}];

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({viewport: {width: 390, height: 844}, deviceScaleFactor: 2, isMobile: true, hasTouch: true, colorScheme: 'dark'});
  await ctx.addInitScript(() => {
    const noop = () => {};
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop}};
    const mark = () => { const r = document.documentElement; if (!r) return false; r.dataset.wzHosted = ''; return true; };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
  });
  const page = await ctx.newPage(), errors = [], reads = [], threadFetches = [];
  page.on('pageerror', e => errors.push(e.message));
  const ownKey = '11'.repeat(32), identity = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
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
    if (p === 'api/unified/people/ann/read') { reads.push(await req.postDataJSON()); return ok({}); }
    if (p === 'api/unified/people/ann') { threadFetches.push(url.searchParams.get('limit')); await new Promise(r => setTimeout(r, 1800)); return ok({person, messages: MESSAGES, has_more: false, next_cursor: null, seq: 5, typing: []}); }
    if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
    if (p.startsWith('api/')) return ok({});
    const file = path.join(root, p || 'index.html');
    if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
  });
  await page.goto('https://messenger.test/');
  const row = page.locator('.u-person', {hasText: 'Ann Lee'});
  await row.waitFor({timeout: 20000});
  assert.equal(await row.evaluate(e => e.classList.contains('unread')), true, 'starts unread');

  const cdp = await ctx.newCDPSession(page);
  const peek = page.locator('.u-peek');
  const box = await row.boundingBox(), hx = box.x + box.width / 2, hy = box.y + box.height / 2;
  await cdp.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: [{x: hx, y: hy}]});
  await page.waitForTimeout(700);
  await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []});
  await peek.waitFor({timeout: 3000});
  // Instant paint: nothing cached yet, so the fallback line is the row's own last-message text.
  assert.match(await peek.locator('.u-peek-fallback').innerText(), /See you at six/, 'instant paint from the row\'s last message');
  assert.equal(await page.locator('.u-menu [role=menuitem]').count() > 0, true, 'the hold menu itself still opens');
  // Fills in: the background fetch lands and real bubbles replace the fallback line.
  await page.locator('.u-peek-msgs .u-row').first().waitFor({timeout: 8000});
  const bubbleText = (await page.locator('.u-peek-msgs .u-text').allInnerTexts()).join(' | ');
  assert.match(bubbleText, /On my way/, 'fills in from the box: ' + bubbleText);
  assert.equal(await page.locator('.u-peek-fallback').count(), 0, 'the placeholder line is gone once real bubbles are in');
  await page.screenshot({path: path.join(out, 'peek-card.png')});
  // Peeking marks nothing read and sends no read receipt.
  assert.equal(await row.evaluate(e => e.classList.contains('unread')), true, 'still unread while peeking');
  assert.deepEqual(reads, [], 'no read receipt while peeking');
  // The card is read-only: a tap inside it never selects text or scrolls (pointer-events: none).
  assert.equal(await peek.locator('.u-peek-msgs').evaluate(e => getComputedStyle(e).pointerEvents), 'none', 'messages are not interactive');
  // Esc closes it; nothing changed.
  await page.keyboard.press('Escape');
  await peek.waitFor({state: 'detached', timeout: 3000});
  assert.deepEqual(reads, [], 'closing with Esc still sends no read receipt');

  // Hold again, tap the card: it opens the chat (the finger-lift swallow has long expired by the second hold).
  await cdp.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: [{x: hx, y: hy}]});
  await page.waitForTimeout(700);
  await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []});
  await peek.waitFor({timeout: 3000});
  await page.waitForTimeout(500); // past the hold's own release-swallow window
  await peek.tap();
  await page.locator('.u-row[data-id="$m2"]').waitFor({timeout: 8000});
  assert.equal(await page.locator('.u-peek').count(), 0, 'opening the chat closes the menu');

  assert.deepEqual(errors, [], 'no page errors');
  await browser.close();
  console.log(JSON.stringify({threadFetches}, null, 2));
})().catch(e => { console.error(e); process.exit(1); });
