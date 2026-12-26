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
// A group with ordinary long messages, more than the card can hold: the newest must be the one that stays in view.
const long = who => (who + ' has a long story about the weekend, the train, the weather and who brings which dish. ').repeat(6);
const group = {id: 'fam', display_name: 'Family', identities: [{id: 'fam-i', network: 'whatsapp', kind: 'group', label: 'Family'}],
  labels: [], unread: 40, muted: false, low_priority: false, last: {text: 'Dinner at eight', sender: 'Sis', timestamp: now - 2 * min, outgoing: false}, language: '', peer_read_ts: 0, faces: {Sis: 'v1'}};
const FAMILY = [['$g1', 'Mum', long('Mum')], ['$g2', 'Dad', long('Dad')], ['$g3', 'Sis', 'Dinner at eight']].map(([id, sender, original], i) =>
  ({id, identity_id: 'fam-i', network: 'whatsapp', sender, outgoing: false, original, timestamp: now - (4 - i) * min, timeline_order: i + 1, reactions: [], msgtype: 'm.text'}));
// Issue 960: 40 short messages, more than one page, to prove the card scrolls back past the first 30 it loads.
const paulPerson = {id: 'paul', display_name: 'Paul Kim', identities: [{id: 'paul-i', network: 'signal', kind: 'person', label: 'Paul Kim'}],
  labels: [], unread: 1, muted: false, low_priority: false, last: {text: 'Message 40', timestamp: now - 3 * min, outgoing: false}, language: '', peer_read_ts: 0};
const PAUL = Array.from({length: 40}, (_, i) => ({id: '$p' + (i + 1), identity_id: 'paul-i', network: 'signal', sender: 'Paul Kim', outgoing: false,
  original: 'Message ' + (i + 1), timestamp: now - (40 - i) * min, timeline_order: i + 1, reactions: [], msgtype: 'm.text'}));
// Controls that act in an open chat and must do nothing in the card: a reaction chip, a link and a quoted reply.
Object.assign(PAUL[35], {original: 'Look https://example.com/peek', reactions: [{key: '\u{1F44D}', count: 2, mine: false, senders: ['Paul Kim']}],
  reply: {id: '$p2', sender: 'Paul Kim', text: 'Message 2'}});

(async () => {
  const browser = await chromium.launch({executablePath: process.env.CHROME_PATH || undefined});
  const ctx = await browser.newContext({viewport: {width: 390, height: 844}, deviceScaleFactor: 2, isMobile: true, hasTouch: true, colorScheme: 'dark'});
  await ctx.addInitScript(() => {
    const noop = () => {}; window.buzz = 0; navigator.vibrate = () => { window.buzz++; return true; };
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop}};
    const mark = () => { const r = document.documentElement; if (!r) return false; r.dataset.wzHosted = ''; return true; };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
  });
  const page = await ctx.newPage(), errors = [], reads = [], threadFetches = [], faces = [];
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
    if (p === 'api/unified/people') return ok({people: [person, paulPerson], seq: 5});
    if (p === 'api/unified/groups') return ok({groups: [group], seq: 5});
    if (p === 'api/unified/people/fam/read') { reads.push(await req.postDataJSON()); return ok({}); }
    if (p === 'api/unified/people/fam/avatar') { faces.push('fam'); return route.fulfill({status: 404, body: ''}); }
    if (p === 'api/unified/people/fam') { await new Promise(r => setTimeout(r, 1800)); return ok({person: group, messages: FAMILY, has_more: false, next_cursor: null, seq: 5, typing: []}); }
    if (p === 'api/unified/people/ann/read') { reads.push(await req.postDataJSON()); return ok({}); }
    if (p === 'api/unified/people/ann') { threadFetches.push(url.searchParams.get('limit')); await new Promise(r => setTimeout(r, 1800)); return ok({person, messages: MESSAGES, has_more: false, next_cursor: null, seq: 5, typing: []}); }
    if (p === 'api/unified/people/paul/read') { reads.push(await req.postDataJSON()); return ok({}); }
    // 30 newest on the first page (no cursor), the remaining 10 behind cursor "c1": proves the card loads at
    // least 30 up front and asks for more once the top is reached (issue 960, asks 1-2).
    if (p === 'api/unified/people/paul') {
      const cursor = url.searchParams.get('cursor');
      if (cursor === 'c1') return ok({person: paulPerson, messages: PAUL.slice(0, 10), has_more: false, next_cursor: null, seq: 5, typing: []});
      return ok({person: paulPerson, messages: PAUL.slice(10), has_more: true, next_cursor: 'c1', seq: 5, typing: []});
    }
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

  assert.equal(reads.length > 0, true, 'opening the chat is what marks it read'); reads.length = 0;

  // Long messages, held the way a short touch-and-hold (Samsung, 0.3 s) arrives: contextmenu before our own timer.
  await page.locator('button[aria-label="Back"], button[aria-label^="Back"]').first().tap();
  const fam = page.locator('.u-person', {hasText: 'Family'}); await fam.waitFor({timeout: 20000});
  const fb = await fam.boundingBox(), fx = fb.x + fb.width / 2, fy = fb.y + fb.height / 2;
  await page.evaluate(() => { window.buzz = 0; });
  await cdp.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: [{x: fx, y: fy}]});
  await page.waitForTimeout(300);
  await fam.evaluate((e, [x, y]) => e.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true, clientX: x, clientY: y})), [fx, fy]);
  await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []});
  await page.waitForTimeout(100);
  assert.equal(await peek.count(), 1, 'the lifting finger neither closes the card nor opens the chat');
  assert.equal(await page.evaluate(() => window.buzz), 1, 'one short vibration');
  const first = await page.locator('.u-actions').boundingBox();
  await page.locator('.u-peek-msgs .u-row[data-id="$g3"]').waitFor({timeout: 8000}); await page.waitForTimeout(100);
  const cardBox = await peek.boundingBox(), newest = await peek.locator('.u-row[data-id="$g3"] .u-message').boundingBox(), menu = await page.locator('.u-actions').boundingBox();
  assert.ok(newest.y >= cardBox.y && newest.y + newest.height <= cardBox.y + cardBox.height, 'the newest message is whole inside the card ' + JSON.stringify({cardBox, newest}));
  assert.ok(cardBox.height <= 844 * .45 + 1, 'the card is capped');
  assert.ok(menu.y >= cardBox.y + cardBox.height && menu.y + menu.height <= 844, 'the whole menu stays under the card, on screen');
  const headBox = await peek.locator('.u-peek-head').boundingBox();
  assert.ok(headBox.y >= cardBox.y && headBox.height > 20, 'the chat name is still shown above the messages');
  assert.ok(faces.length > 0, 'a sender picture is asked for under the held chat');
  await page.screenshot({path: path.join(out, 'peek-long.png')});
  console.log(JSON.stringify({menuBefore: first.y, menuAfter: menu.y}));
  await page.touchscreen.tap(380, 836);
  await peek.waitFor({state: 'detached', timeout: 3000});
  assert.deepEqual(reads, [], 'a tap outside closes it and marks nothing read');

  // Ann's chat was opened, so this device has a copy: the card is drawn from it at once, without asking the box.
  const hold = async () => {
    await cdp.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: [{x: hx, y: hy}]}); await page.waitForTimeout(600);
    await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []}); await peek.waitFor({timeout: 3000});
  };
  const asked = threadFetches.length;
  await hold();
  assert.equal(await peek.locator('.u-row[data-id="$m2"]').count(), 1, 'drawn from the copy');
  assert.equal(threadFetches.length, asked, 'nothing asked for');
  await page.keyboard.press('Escape');
  // A message newer than that copy arrives: the card leads with it, never with the old copy as if it were current.
  person.last = {text: 'Running late', timestamp: now, outgoing: false};
  await page.evaluate(() => { document.dispatchEvent(new Event('visibilitychange')); window.dispatchEvent(new Event('focus')); });
  await page.locator('.u-person', {hasText: 'Running late'}).waitFor({timeout: 30000});
  MESSAGES.push({...MESSAGES[1], id: '$m3', original: 'Running late', timestamp: now, timeline_order: 3});
  await hold();
  if (!await peek.locator('.u-row[data-id="$m3"]').count()) {
    const fb = peek.locator('.u-peek-fallback');
    if (await fb.count()) assert.match(await fb.innerText(), /Running late/, 'the row\'s newest line first');
  }
  await peek.locator('.u-row[data-id="$m3"]').waitFor({timeout: 8000});
  assert.deepEqual(errors, [], 'no page errors');

  // Issue 960: Paul's 40 messages, more than one page — the card loads at least 30 up front, a drag scrolls back
  // through earlier ones (fetching more at the top) without ever closing, opening the chat or marking it read, and
  // a tap afterwards still opens the chat at the message it landed on.
  await page.keyboard.press('Escape'); await peek.waitFor({state: 'detached', timeout: 3000}).catch(() => {});
  const paulRow = page.locator('.u-person', {hasText: 'Paul Kim'}); await paulRow.waitFor({timeout: 20000});
  const touch = (type, pt) => cdp.send('Input.dispatchTouchEvent', {type, touchPoints: pt ? [pt] : []});
  const middle = async loc => { const r = await loc.boundingBox(); return {x: r.x + r.width / 2, y: r.y + r.height / 2}; };
  const holdPaul = async () => {
    await touch('touchStart', await middle(paulRow)); await page.waitForTimeout(600); await touch('touchEnd');
    await peek.locator('.u-row[data-id="$p40"]').waitFor({timeout: 8000}); await page.waitForTimeout(600); // past the release swallow
  };
  await holdPaul();
  const readsBefore = reads.length, writes = [];
  page.on('request', r => { if (r.method() === 'POST' && r.url().includes('/api/unified/people/')) writes.push(r.url()); });
  const scroller = peek.locator('.u-peek-msgs');
  const metrics = () => scroller.evaluate(el => ({sh: el.scrollHeight, ch: el.clientHeight, top: el.scrollTop}));
  const behind = () => page.evaluate(() => [window.scrollY, ...[...document.querySelectorAll('.u-list')].map(l => l.scrollTop)]);
  const untouched = async what => {
    assert.equal(await peek.count(), 1, what + ': the card stays open');
    assert.equal(await page.locator('.u-composer').count(), 0, what + ': no chat opens');
    assert.equal(await page.locator('.u-menu').count(), 1, what + ': no other menu opens');
    assert.equal(await page.evaluate(() => window.getSelection().isCollapsed), true, what + ': nothing gets selected');
    assert.deepEqual(writes, [], what + ': nothing is sent or marked read');
  };
  // Opens full, newest in view, at least the last 30 loaded.
  assert.equal(await peek.locator('.u-row').count(), 30, 'the last 30 are loaded on open');
  const opened = await metrics(), listBefore = await behind();
  assert.ok(opened.sh > opened.ch, 'more messages than fit');
  assert.ok(opened.top + opened.ch >= opened.sh - 2, 'the newest message is in view when it opens');
  await page.screenshot({path: path.join(out, 'peek-card-full.png')});

  // Everything inside a message is out of reach for a finger, whatever controls it carries.
  const rich = peek.locator('.u-row[data-id="$p36"]');
  assert.ok(await rich.locator('button, a').count() >= 2, 'the fixture message does carry controls');
  assert.deepEqual(await rich.evaluate(row => {
    row.scrollIntoView({block: 'center'});
    return [...row.querySelectorAll('*')].filter(el => { const r = el.getBoundingClientRect(), hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); return hit && row.contains(hit); }).map(el => el.className);
  }), [], 'no control of a message can be hit');

  // A real finger swipe scrolls back; the rest is fetched on the way up and the card, the list and the chat stay put.
  const at = await middle(scroller);
  const swipe = async () => { // real touch events, one per frame, then the browser's own fling
    await touch('touchStart', at);
    for (let d = 15; d <= 150; d += 15) { await touch('touchMove', {x: at.x, y: at.y + d}); await page.waitForTimeout(16); }
    await touch('touchEnd'); await page.waitForTimeout(250);
  };
  await scroller.evaluate(el => { el.scrollTop = el.scrollHeight; });
  const before = (await metrics()).top; await swipe();
  assert.ok((await metrics()).top < before - 100, 'one swipe scrolls the card');
  for (let i = 0; i < 25 && (await metrics()).top > 0; i++) await swipe();
  await peek.locator('.u-row[data-id="$p1"]').waitFor({timeout: 8000});
  for (let i = 0; i < 25 && (await metrics()).top > 0; i++) await swipe();
  await swipe(); // past the top: nothing behind it moves
  assert.deepEqual(await peek.locator('.u-row').evaluateAll(rows => rows.map(r => r.dataset.id)), PAUL.map(m => m.id), 'every message once, in order');
  await untouched('swiping'); assert.deepEqual(await behind(), listBefore, 'the chat list behind never moves');

  // A sideways drag and a finger resting on a message do nothing of their own.
  const p5 = peek.locator('.u-row[data-id="$p5"]');
  await p5.evaluate(el => el.scrollIntoView({block: 'center'})); const five = await middle(p5);
  await touch('touchStart', five);
  for (let dx = 15; dx <= 120; dx += 15) await touch('touchMove', {x: five.x + dx, y: five.y});
  await touch('touchEnd'); await page.waitForTimeout(150);
  await untouched('a sideways drag');
  await touch('touchStart', five); await page.waitForTimeout(700);
  await untouched('a resting finger');
  await touch('touchMove', {x: five.x, y: five.y + 40}); await touch('touchEnd'); await page.waitForTimeout(150);
  await untouched('a drag after resting');

  // A tap on a message's reaction, link or quote is just a tap on that message: the chat opens there.
  await rich.evaluate(el => el.scrollIntoView({block: 'center'}));
  const chip = await middle(rich.locator('button').last());
  await page.touchscreen.tap(chip.x, chip.y);
  await page.locator('.u-composer').waitFor({timeout: 8000});
  assert.equal(await peek.count(), 0, 'a tap opens the chat and closes the card');
  await page.waitForFunction(() => { const el = document.querySelector('.u-row[data-id="$p36"]'); if (!el) return false; const r = el.getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; }, null, {timeout: 8000});
  await page.waitForTimeout(300);
  assert.ok(writes.every(u => /\/read$/.test(u)), 'only the opened chat\'s own read is sent: ' + writes);
  assert.ok(reads.length > readsBefore, 'opening the chat is what marks it read');
  assert.deepEqual(errors, [], 'no page errors');

  await browser.close();
  console.log(JSON.stringify({threadFetches}, null, 2));
})().catch(e => { console.error(e); process.exit(1); });
