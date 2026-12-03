// wizard-ux issue 2088: Chats and Messenger as a matched pair (the Wizard's switch wizard/matched-chats, off by default).
// Messenger runs framed in a page that stands in for the Wizard: its html data-tweaks is what the shell sets. With the
// switch on the list reads like Chats (title and actions on top; in Wizard's phone its one app header is the title, a full-width search bar with Filters beside it, the
// folders as a tab row, 54 px avatars on 70 px rows), the open chat has 36 px actions at the top right and 15.5 px
// bubbles in skin colours; flipping it on the Wizard page follows live; with it off nothing moves.
// Synthetic API only, no container: PLAYWRIGHT_MODULE=... node tests/matched_chats_browser.cjs [outdir]
//   (STATIC_DIR=<another static/> to run it against another tree)
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'matched-chats-shots');
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const SWITCH = 'wizard/matched-chats';
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const now = Date.now(), min = 60e3;
const base = (id, name, net, text, unread, ago) => ({id, display_name: name, avatar: null, identities: [{id: id + '-i', network: net, kind: 'person', label: name}], labels: [], unread, muted: false, low_priority: false, last: {text, timestamp: now - ago * min, outgoing: false}, language: '', peer_read_ts: 0});
const PEOPLE = [base('ana', 'Ana Silva', 'whatsapp', 'Are we still on for dinner tonight? I booked the table for eight', 2, 1), base('ben', 'Ben Okafor', 'signal', 'Sent you the photos from Saturday', 0, 12),
  base('chloe', 'Chloe Martin', 'telegram', 'Haha yes exactly', 1, 45), base('dan', 'Dan Wu', 'line', 'See you tomorrow', 0, 120)];
const msgs = p => [
  {id: '$1', identity_id: p.id + '-i', network: p.identities[0].network, sender: p.display_name, outgoing: false, original: 'Hey! How was the trip?', timestamp: now - 30 * min, timeline_order: 1, reactions: []},
  {id: '$2', identity_id: p.id + '-i', network: p.identities[0].network, sender: 'Owner', outgoing: true, original: 'Great, the weather was perfect the whole week', timestamp: now - 25 * min, timeline_order: 2, reactions: []},
  {id: '$3', identity_id: p.id + '-i', network: p.identities[0].network, sender: p.display_name, outgoing: false, original: p.last.text, timestamp: now - min, timeline_order: 3, reactions: []}];

async function open(browser, {w, h, shell, tweaks}) {
  const mobile = w < 600;
  const ctx = await browser.newContext({viewport: {width: w, height: h}, deviceScaleFactor: 1, isMobile: mobile, hasTouch: mobile, colorScheme: 'dark'});
  await ctx.addInitScript(() => {
    if (window === top) return; // the stand-in Wizard page
    const noop = () => {};
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop}};
    const mark = () => { const r = document.documentElement; if (!r) return false; r.dataset.wzHosted = ''; return true; };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const ownKey = '11'.repeat(32), identity = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
  await page.route('https://messenger.test/**', async route => {
    const url = new URL(route.request().url()), p = url.pathname.slice(1);
    const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
    if (p === 'wizard.html') return route.fulfill({status: 200, contentType: 'text/html', body: `<!doctype html><html data-shell="${shell}" data-tweaks="${tweaks}"><meta name="viewport" content="width=device-width,initial-scale=1"><body style="margin:0"><iframe id="app" src="/" style="display:block;border:0;width:${w}px;height:${h}px"></iframe></body></html>`});
    if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
    if (p === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: []})});
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity});
    if (p === 'api/contacts') return ok({contacts: []});
    if (p === 'api/invites') return ok({invites: []});
    if (p === 'api/dms') return ok({dms: []});
    if (p === 'api/connectors') return ok({providers: ['whatsapp', 'signal', 'telegram', 'line'].map(n => ({network: n, label: n, supported: true, state: 'connected'}))});
    if (p === 'api/unified/people') return ok({people: PEOPLE, seq: 5});
    if (p === 'api/unified/groups') return ok({groups: [], seq: 5});
    const one = PEOPLE.find(x => p === 'api/unified/people/' + x.id);
    if (one) return ok({person: one, messages: msgs(one), has_more: false, next_cursor: null, seq: 5, typing: []});
    if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
    if (p.startsWith('api/')) return ok({});
    const file = path.join(root, p || 'index.html');
    if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
  });
  await page.goto('https://messenger.test/wizard.html');
  const app = page.frameLocator('#app'), frame = () => page.frames().find(f => f !== page.mainFrame());
  await app.locator('.u-person', {hasText: 'Ana Silva'}).first().waitFor({timeout: 20000});
  await page.waitForTimeout(600);
  return {ctx, page, app, frame, errors};
}
// One element's box and a few computed styles, in the Messenger frame.
const box = (frame, sel, props = []) => frame().evaluate(([sel, props]) => {
  const n = [...document.querySelectorAll(sel)].find(x => x.getClientRects().length && x.getBoundingClientRect().width > 0); if (!n) return null;
  const b = n.getBoundingClientRect(), c = getComputedStyle(n);
  return {top: Math.round(b.top), bottom: Math.round(b.bottom), left: Math.round(b.left), right: Math.round(b.right), w: Math.round(b.width), h: Math.round(b.height), ...Object.fromEntries(props.map(p => [p, c[p]]))};
}, [sel, props]);
const flip = (page, on) => page.evaluate(([id, on]) => { const r = document.documentElement, t = new Set((r.dataset.tweaks || '').split(' ').filter(Boolean)); on ? t.add(id) : t.delete(id); r.dataset.tweaks = [...t].join(' '); }, [SWITCH, on]);

async function listOn(frame, label, w, phone = false) {
  const head = await box(frame, '#unified-inbox .u-header, .u-pane-list > .u-header'), h1 = await box(frame, '.u-header h1', ['fontSize', 'fontWeight']);
  const search = await box(frame, '.u-mc-search'), filters = await box(frame, '.u-mc-filter'), tabs = await box(frame, '#u-filters'), list = await box(frame, '.u-list');
  const tab = await box(frame, '.u-seg-btn[aria-checked=true]', ['fontSize', 'fontWeight', 'backgroundColor']);
  assert.ok(search && filters && tabs && list, label + ': search bar, Filters, tabs and list are all on screen');
  if (phone) {
    // wizard-os issue 1205 (on for everyone): in Wizard's phone, Wizard's one app header names Messenger, so the list
    // draws no "Inbox" title of its own; the search bar comes first.
    assert.equal(h1, null, label + ': no title of its own under Wizard\'s app header');
    assert.ok((!head || head.bottom <= search.top) && search.top <= 64, label + ': the search bar is at the top: ' + JSON.stringify({head, search}));
  } else {
    assert.ok(head && h1, label + ': the header is on screen');
    assert.equal(head.top, 0, label + ': the header is at the top');
    assert.equal(h1.fontSize, '18px', label + ': the title is 18 px like Chats'); assert.equal(h1.fontWeight, '600');
    assert.equal(head.h, 56, label + ': the header is 56 px like Chats');
    assert.ok(head.bottom <= search.top, label + ': title, then the search bar');
  }
  assert.ok(search.bottom <= tabs.top + 4 && tabs.bottom <= list.top + 2, label + ': search bar, tabs, then the chats');
  assert.equal(search.h, 44, label + ': the search bar is 44 px tall');
  assert.ok(search.w + filters.w >= list.w - 40, label + ': the search bar and Filters run the width of the list');
  assert.equal(await frame().evaluate(() => [...document.querySelectorAll('.u-netrow')].some(n => n.getClientRects().length)), false, label + ': no network row (networks are in Filters)');
  assert.equal(tab.fontSize, '13.5px', label + ': tabs are 13.5 px words'); assert.equal(tab.backgroundColor, 'rgba(0, 0, 0, 0)', label + ': the open tab is underlined, not a filled segment');
  const rows = await frame().evaluate(() => [...document.querySelectorAll('.u-list .u-person')].filter(n => n.getClientRects().length).map(n => ({h: Math.round(n.getBoundingClientRect().height), av: Math.round(n.querySelector('.u-avatar').getBoundingClientRect().width), name: parseFloat(getComputedStyle(n.querySelector('.u-chat-top strong')).fontSize), snip: parseFloat(getComputedStyle(n.querySelector('.u-snippet')).fontSize)})));
  assert.ok(rows.length >= PEOPLE.length, label + ': every chat is listed');
  assert.ok(rows.every(r => r.av === 54 && r.h === 70 && r.name === 16 && r.snip === 15), label + ': 54 px avatars on 70 px rows, 16 px names, 15 px previews: ' + JSON.stringify(rows));
}
async function listOff(frame, label, w) {
  assert.equal(await frame().evaluate(() => document.documentElement.hasAttribute('data-matched-chats')), false, label + ': not marked');
  assert.equal(await box(frame, '.u-mc-find'), null, label + ': no search bar row');
  const seg = await box(frame, '.u-seg-btn[aria-checked=true]', ['backgroundColor']), list = await box(frame, '.u-list');
  if (w < 600) { const bar = await box(frame, '#u-fbar'); assert.ok(!seg && bar && bar.top > list.top, label + ': under 600 px the one filter bar of issue 547 sits at the bottom'); return; }
  assert.notEqual(seg.backgroundColor, 'rgba(0, 0, 0, 0)', label + ': the folders stay a filled segmented control');
  assert.ok(seg.top > list.top, label + ': the folders stay under the list, at the bottom');
}
async function threadOn(app, frame, page, label) {
  await app.locator('.u-person', {hasText: 'Ana Silva'}).first().click();
  await app.locator('.u-row.outgoing .u-message').first().waitFor({timeout: 10000});
  await page.waitForTimeout(500);
  const head = await box(frame, '.u-thread-head'), more = await box(frame, '.u-thread-head > [aria-label="Chat options"]');
  const out = await box(frame, '.u-row.outgoing .u-message', ['borderTopLeftRadius', 'borderBottomRightRadius', 'backgroundColor']), inc = await box(frame, '.u-row.incoming .u-message', ['backgroundColor']);
  const size = await frame().evaluate(() => parseFloat(getComputedStyle(document.querySelector('.u-row .u-message p')).fontSize));
  assert.ok(head.top === 0 && head.h === 53, label + ': the chat header is on top, 53 px like Chats: ' + JSON.stringify(head));
  assert.ok(more && more.w === 36 && more.top < head.bottom && head.right - more.right <= 52, label + ': its actions are 36 px buttons at the top right (the split adds Close after them): ' + JSON.stringify(more));
  assert.equal(size, 15.5, label + ': messages are 15.5 px');
  assert.equal(out.borderTopLeftRadius, '15px'); assert.equal(out.borderBottomRightRadius, '4px', label + ': own bubbles have the 4 px tail corner');
  assert.notEqual(out.backgroundColor, 'rgb(44, 107, 237)', label + ': own bubbles are skin colours, not the fixed blue');
  assert.notEqual(inc.backgroundColor, 'rgb(42, 42, 46)', label + ': their bubbles are the raised surface, not the fixed grey');
}

(async () => {
  const browser = await chromium.launch({args: ['--no-sandbox']});
  try {
    // A window 620 px wide, switch on (under 600 px the one filter bar of issue 547 replaces the tabs and Filters).
    let r = await open(browser, {w: 620, h: 915, shell: 'phone', tweaks: 'wizard/tg-sizing ' + SWITCH});
    await r.page.screenshot({path: path.join(out, 'phone-on-list.png')});
    await listOn(r.frame, 'phone on', 620, true);
    // Filters, beside the search bar, holds the networks too.
    await r.app.locator('.u-mc-filter').click();
    const menu = r.app.locator('.u-filter-menu');
    await menu.waitFor({timeout: 5000});
    const heads = await menu.locator('.u-menu-head').allTextContents();
    assert.ok(heads.includes('Networks') && heads.includes('Type'), 'Filters lists networks and types: ' + heads);
    await r.page.screenshot({path: path.join(out, 'phone-on-filters.png')});
    await menu.getByText('Telegram', {exact: false}).first().click();
    await r.page.waitForTimeout(400);
    assert.deepEqual(await r.frame().evaluate(() => [...document.querySelectorAll('.u-list .u-person strong')].map(n => n.textContent)), ['Chloe Martin'], 'a network picked in Filters narrows the list');
    assert.match(await r.app.locator('.u-mc-filter').getAttribute('aria-label'), /on$/, 'Filters says a filter is on');
    await r.app.locator('.u-mc-filter').click(); await r.app.locator('.u-filter-menu').getByText('All networks').click(); await r.page.waitForTimeout(300);
    // The tabs switch folders.
    await r.app.locator('.u-seg-btn[data-seg=unread]').click(); await r.page.waitForTimeout(300);
    assert.deepEqual(await r.frame().evaluate(() => [...document.querySelectorAll('.u-list .u-person strong')].map(n => n.textContent)), ['Ana Silva', 'Chloe Martin'], 'the Unread tab lists unread chats');
    await r.app.locator('.u-seg-btn[data-seg=all]').click(); await r.page.waitForTimeout(300);
    // The search bar opens search.
    await r.app.locator('.u-mc-search').click();
    await r.app.locator('input.u-search').waitFor({timeout: 5000});
    await r.app.getByRole('button', {name: 'Close search'}).click();
    await r.app.locator('.u-mc-search').waitFor({timeout: 5000});
    await threadOn(r.app, r.frame, r.page, 'phone on');
    await r.page.screenshot({path: path.join(out, 'phone-on-thread.png')});
    await r.app.getByRole('button', {name: 'Back'}).first().click();
    await r.app.locator('.u-mc-search').waitFor({timeout: 5000});
    // Flip the switch off on the Wizard page: Messenger is back as it was at once; on again, matched again.
    await flip(r.page, false); await r.page.waitForTimeout(600);
    await listOff(r.frame, 'phone flipped off', 620);
    await flip(r.page, true); await r.page.waitForTimeout(600);
    await listOn(r.frame, 'phone flipped on', 620, true);
    assert.deepEqual(r.errors, [], 'phone on: page errors');
    await r.ctx.close();
    // Phone, switch off: nothing changes.
    r = await open(browser, {w: 412, h: 915, shell: 'phone', tweaks: 'wizard/tg-sizing'});
    await r.page.screenshot({path: path.join(out, 'phone-off-list.png')});
    await listOff(r.frame, 'phone off', 412);
    assert.equal((await box(r.frame, '.u-header h1')), null, 'phone off: no title on the phone list, as before');
    await r.app.locator('.u-person', {hasText: 'Ana Silva'}).first().click();
    await r.app.locator('.u-row.outgoing .u-message').first().waitFor({timeout: 10000});
    const offOut = await box(r.frame, '.u-row.outgoing .u-message', ['backgroundColor']);
    assert.equal(offOut.backgroundColor, 'rgb(44, 107, 237)', 'phone off: own bubbles keep their colour');
    await r.page.screenshot({path: path.join(out, 'phone-off-thread.png')});
    assert.deepEqual(r.errors, [], 'phone off: page errors');
    await r.ctx.close();
    // Desktop split beside Chats, switch on.
    r = await open(browser, {w: 1100, h: 800, shell: 'desktop', tweaks: SWITCH});
    await listOn(r.frame, 'desktop on', 1100);
    await threadOn(r.app, r.frame, r.page, 'desktop on');
    await r.page.screenshot({path: path.join(out, 'desktop-on.png')});
    assert.deepEqual(r.errors, [], 'desktop on: page errors');
    await r.ctx.close();
    console.log('matched chats: all checks passed; shots in', out);
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
