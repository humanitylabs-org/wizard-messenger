// Issue 514 (switch human-chats-header, off by default): the chat list is "Human chats", then ONE row of controls (the
// All / Unread / Medium / Low tabs, a Search icon, Filters, QR and ⋯ with Settings and Hide Agent inside), then the
// chats straight away, and the new-chat button is Chats' round + button. With the switch off nothing changes.
// Messenger runs framed in a stand-in Wizard page (phone shell, title bar host that accepts tools, like inside Wizard).
// Synthetic API only, no container: PLAYWRIGHT_MODULE=... node tests/human_chats_header_browser.cjs [outdir]
//   (STATIC_DIR=<another static/> to run it against another tree; SHOTS_ONLY=1 just writes off.png / on.png)
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'human-chats-shots');
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const SWITCH = 'human-chats-header';
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const now = Date.now(), min = 60e3;
const base = (id, name, net, text, unread, ago) => ({id, display_name: name, avatar: null, identities: [{id: id + '-i', network: net, kind: 'person', label: name}], labels: [], unread, muted: false, low_priority: false, last: {text, timestamp: now - ago * min, outgoing: false}, language: '', peer_read_ts: 0});
const PEOPLE = [base('ana', 'Ana Silva', 'whatsapp', 'Are we still on for dinner tonight?', 2, 1), base('ben', 'Ben Okafor', 'signal', 'Sent you the photos from Saturday', 0, 12),
  base('chloe', 'Chloe Martin', 'telegram', 'Haha yes exactly', 1, 45), base('dan', 'Dan Wu', 'line', 'See you tomorrow', 0, 120)];

async function open(browser, {w, h, shell, tweaks = '', on}) {
  const mobile = w < 600, state = {on};
  const ctx = await browser.newContext({viewport: {width: w, height: h}, deviceScaleFactor: 1, isMobile: mobile, hasTouch: mobile, colorScheme: 'dark'});
  await ctx.addInitScript(() => {
    if (window === top) return; // the stand-in Wizard page
    const noop = () => {};
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop}, titlebar: {set: () => Promise.resolve(true)}};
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
    if (p === 'api/view/switches') {
      if (route.request().method() === 'POST') { const b = JSON.parse(route.request().postData() || '{}'); if (b.id === SWITCH && 'on' in b) state.on = b.on; }
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: [{id: SWITCH, name: 'Human chats header', description: '', on: state.on, default: false, issues: ['humanitylabs-org/wizard-messenger#514'], tried: false, vote: null}]})});
    }
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity});
    if (p === 'api/contacts') return ok({contacts: []});
    if (p === 'api/invites') return ok({invites: []});
    if (p === 'api/dms') return ok({dms: []});
    if (p === 'api/connectors') return ok({providers: ['whatsapp', 'signal', 'telegram', 'line'].map(n => ({network: n, label: n, supported: true, state: 'connected'}))});
    if (p === 'api/unified/people') return ok({people: PEOPLE, seq: 5});
    if (p === 'api/unified/groups') return ok({groups: [], seq: 5});
    if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
    if (p.startsWith('api/')) return ok({});
    const file = path.join(root, p || 'index.html');
    if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
  });
  await page.goto('https://messenger.test/wizard.html');
  const app = page.frameLocator('#app'), frame = () => page.frames().find(f => f !== page.mainFrame());
  await app.locator('.u-person', {hasText: 'Ana Silva'}).first().waitFor({timeout: 20000});
  await page.waitForTimeout(1200); // the box's switch answer (300 ms after mount) and a repaint
  return {ctx, page, app, frame, errors, state};
}
// Every visible element's box in the Messenger frame for a selector.
const boxes = (frame, sel) => frame().evaluate(sel => [...document.querySelectorAll(sel)].filter(x => x.getClientRects().length && x.getBoundingClientRect().width > 0 && getComputedStyle(x).visibility !== 'hidden').map(n => {
  const b = n.getBoundingClientRect(); return {top: Math.round(b.top), bottom: Math.round(b.bottom), left: Math.round(b.left), right: Math.round(b.right), w: Math.round(b.width), h: Math.round(b.height), mid: Math.round(b.top + b.height / 2), label: n.getAttribute('aria-label') || n.textContent.trim()};
}), sel);
const visibleText = frame => frame().evaluate(() => { const r = document.querySelector('.u-pane-list') || document.getElementById('unified-inbox'); return [...r.querySelectorAll(':scope > :not(.u-list)')].filter(n => n.getClientRects().length).map(n => n.innerText).join(' | '); });

async function checkOn(r, label, w) {
  const {frame} = r;
  assert.equal(await frame().evaluate(() => document.documentElement.hasAttribute('data-human-chats')), true, label + ': marked');
  const [h1] = await boxes(frame, ':is(#unified-inbox, .u-pane-list) > .u-header h1');
  assert.ok(h1 && h1.label === 'Human chats', label + ': the title reads Human chats: ' + JSON.stringify(h1));
  assert.ok(h1.top < 40, label + ': the title is at the top: ' + h1.top);
  assert.doesNotMatch(await visibleText(frame), /\bInbox\b/, label + ': no Inbox label above the chats');
  assert.deepEqual(await boxes(frame, 'input.u-search, .u-mc-search'), [], label + ': no search bar, only the icon');
  const [find] = await boxes(frame, '.u-hc-row [aria-label=Search]');
  assert.ok(find && find.w <= 40 && find.h <= 40, label + ': Search is a small magnifying-glass icon: ' + JSON.stringify(find));
  if (w < 600) return checkPhoneBar(r, label, w, h1, find);
  const parts = {tabs: await boxes(frame, '.u-hc-row .u-seg-btn'), search: [find], filters: await boxes(frame, '.u-hc-row .u-hc-filter'), qr: await boxes(frame, '.u-hc-row [aria-label="My QR codes"]'), more: await boxes(frame, '.u-hc-row .u-hc-more')};
  for (const [k, v] of Object.entries(parts)) assert.ok(v.length >= 1, label + ': ' + k + ' is on the row');
  assert.deepEqual(parts.tabs.map(t => t.label.split(',')[0]), ['All', 'Unread', 'Medium', 'Low'], label + ': all four tabs show');
  const all = Object.values(parts).flat(), mid = all[0].mid;
  assert.ok(all.every(b => Math.abs(b.mid - mid) <= 4), label + ': tabs, Search, Filters, QR and ⋯ share one row: ' + JSON.stringify(all.map(b => [b.label, b.mid])));
  assert.ok(all.every(b => b.left >= 0 && b.right <= w), label + ': the whole row fits the width: ' + JSON.stringify(all.map(b => [b.label, b.left, b.right])));
  const [seg] = await boxes(frame, '.u-hc-row .u-seg');
  assert.ok(parts.tabs.every(t => t.left >= seg.left && t.right <= seg.right + 1) && seg.right <= find.left, label + ': no tab is cut off: ' + JSON.stringify([seg, parts.tabs.map(t => [t.left, t.right])]));
  const [row] = await boxes(frame, '.u-hc-row'), rows = await boxes(frame, '.u-list .u-person');
  assert.ok(row.top >= h1.bottom - 2 && row.top - h1.bottom <= 12, label + ': the row is right under the title');
  assert.ok(rows[0].top >= row.bottom - 1 && rows[0].top - row.bottom <= 10, label + ': the chats start right after the row: ' + rows[0].top + ' vs ' + row.bottom);
  assert.deepEqual(await boxes(frame, '.u-netrow, .u-settings-btn, .u-agent-toggle, .u-mc-find'), [], label + ': no network row, bottom toolbar or search bar row');
  const fab = await frame().evaluate(() => { const f = document.querySelector('.u-fab'), c = getComputedStyle(f), b = f.getBoundingClientRect(); return {d: [...f.querySelectorAll('path')].map(p => p.getAttribute('d')).join(' '), radius: c.borderRadius, w: Math.round(b.width), right: Math.round(innerWidth - b.right), bottom: Math.round(innerHeight - b.bottom), bg: c.backgroundColor}; });
  assert.equal(fab.d, 'M12 5v14 M5 12h14', label + ': the new-chat button is a plus');
  assert.ok(fab.radius === '50%' && fab.w === 52, label + ': round 52 px like Chats: ' + JSON.stringify(fab));
  assert.ok(fab.right <= 20 && fab.bottom <= 20, label + ': bottom right: ' + JSON.stringify(fab));
}
// Issue 547 (on for everyone): at phone width the tabs, Filters and + live in the one bottom bar, All · Unread · Filter;
// the row under the title keeps Search, QR and ⋯.
async function checkPhoneBar(r, label, w, h1, find) {
  const {frame} = r;
  const parts = {search: [find], qr: await boxes(frame, '.u-hc-row [aria-label="My QR codes"]'), more: await boxes(frame, '.u-hc-row .u-hc-more')};
  for (const [k, v] of Object.entries(parts)) assert.ok(v.length >= 1, label + ': ' + k + ' is on the row');
  const all = Object.values(parts).flat(), mid = all[0].mid;
  assert.ok(all.every(b => Math.abs(b.mid - mid) <= 4 && b.left >= 0 && b.right <= w), label + ': Search, QR and ⋯ share one row that fits: ' + JSON.stringify(all.map(b => [b.label, b.mid, b.left, b.right])));
  assert.deepEqual(await boxes(frame, '.u-hc-row .u-seg-btn, .u-hc-filter, .u-fab, .u-netrow'), [], label + ': no tabs, Filters, + or network row up top');
  const pills = await boxes(frame, '#u-fbar .u-fpill');
  assert.deepEqual(pills.map(p => p.label.split(',')[0]), ['All', 'Unread', 'Filter'], label + ': the one bottom bar ' + JSON.stringify(pills.map(p => p.label)));
}
async function checkOff(r, label, w) {
  const {frame} = r;
  assert.equal(await frame().evaluate(() => document.documentElement.hasAttribute('data-human-chats')), false, label + ': not marked');
  assert.deepEqual(await boxes(frame, '.u-hc-row, .u-hc-head'), [], label + ': no one-row header');
  if (w < 600) { assert.ok((await boxes(frame, '#u-fbar')).length, label + ': the one bottom bar (issue 547)'); return; }
  const d = await frame().evaluate(() => [...document.querySelector('.u-fab').querySelectorAll('path')].map(p => p.getAttribute('d')).join(' '));
  assert.doesNotMatch(d, /^M12 5v14 M5 12h14$/, label + ': the pencil stays');
  assert.ok((await boxes(frame, '#u-filters .u-netrow')).length, label + ': the network row stays');
}

(async () => {
  const browser = await chromium.launch({args: ['--no-sandbox']});
  try {
    if (process.env.SHOTS_ONLY) {
      for (const on of [false, true]) { const r = await open(browser, {w: 412, h: 860, shell: 'phone', on}); await r.page.screenshot({path: path.join(out, on ? 'on.png' : 'off.png')}); await r.ctx.close(); }
      console.log('shots in', out); return;
    }
    // A window 620 px wide, inside Wizard, switch on (under 600 px the one filter bar of issue 547 holds the tabs,
    // Filters and +; checked below).
    let r = await open(browser, {w: 620, h: 860, shell: 'phone', on: true});
    await r.page.screenshot({path: path.join(out, 'wide-on.png')});
    await checkOn(r, 'wide on', 620);
    // ⋯ holds Settings and the Agent/Reports eye.
    await r.app.locator('.u-hc-more').click();
    const menu = r.app.locator('.u-inbox-menu');
    await menu.waitFor({timeout: 5000});
    const items = await menu.locator('.u-act').allTextContents();
    assert.ok(items[0].includes('Settings') && items[1].includes('Hide Agent and Reports'), '⋯ starts with Settings and Hide Agent and Reports: ' + items);
    await r.page.screenshot({path: path.join(out, 'phone-on-menu.png')});
    await menu.getByText('Hide Agent and Reports').click(); await r.page.waitForTimeout(500);
    assert.equal(await r.app.locator('.u-agent-row').count(), 0, 'Hide Agent and Reports hides the pinned rows');
    await r.page.waitForTimeout(500);
    await r.app.locator('.u-hc-more').click(); await r.app.locator('.u-inbox-menu').getByText('Show Agent and Reports').click(); await r.page.waitForTimeout(500);
    await r.page.waitForTimeout(500);
    await r.app.locator('.u-hc-more').click(); await r.app.locator('.u-inbox-menu').getByText('Settings', {exact: true}).click();
    await r.app.locator('.u-sheet').first().waitFor({timeout: 5000});
    await r.page.keyboard.press('Escape'); await r.page.waitForTimeout(500);
    // Filters holds the networks; the tabs still switch.
    await r.app.locator('.u-hc-filter').click();
    const fm = r.app.locator('.u-filter-menu'); await fm.waitFor({timeout: 5000});
    assert.ok((await fm.locator('.u-menu-head').allTextContents()).includes('Networks'), 'Filters lists the networks');
    await fm.getByText('Telegram', {exact: false}).first().click(); await r.page.waitForTimeout(400);
    assert.deepEqual(await r.frame().evaluate(() => [...document.querySelectorAll('.u-list .u-person:not(.u-agent-row) strong')].map(n => n.textContent)), ['Chloe Martin'], 'a network picked in Filters narrows the list');
    await r.page.waitForTimeout(500);
    await r.app.locator('.u-hc-filter').click(); await r.app.locator('.u-filter-menu').getByText('All networks').click(); await r.page.waitForTimeout(400);
    await r.app.locator('.u-hc-row .u-seg-btn[data-seg=unread]').click(); await r.page.waitForTimeout(300);
    assert.deepEqual(await r.frame().evaluate(() => [...document.querySelectorAll('.u-list .u-person:not(.u-agent-row) strong')].map(n => n.textContent)), ['Ana Silva', 'Chloe Martin'], 'the Unread tab lists unread chats');
    await r.app.locator('.u-hc-row .u-seg-btn[data-seg=all]').click(); await r.page.waitForTimeout(300);
    // The magnifying glass opens search; closing it brings the row back.
    await r.app.locator('.u-hc-row [aria-label=Search]').click();
    await r.app.locator('input.u-search').waitFor({timeout: 5000});
    await r.app.getByRole('button', {name: 'Close search'}).click();
    await r.app.locator('.u-hc-row').waitFor({timeout: 5000});
    // + opens New chat.
    await r.app.locator('.u-fab').click();
    await r.app.locator('.u-sheet', {hasText: 'New chat'}).first().waitFor({timeout: 5000});
    await r.page.keyboard.press('Escape'); await r.page.waitForTimeout(400);
    // Turned off on the box (the Tracker's toggle): the next switch poll puts the old header back without a reload.
    r.state.on = false;
    await r.frame().evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
    await r.page.waitForTimeout(1200);
    await checkOff(r, 'wide flipped off', 620);
    r.state.on = true;
    await r.frame().evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
    await r.page.waitForTimeout(1200);
    await checkOn(r, 'wide flipped on', 620);
    assert.deepEqual(r.errors, [], 'wide on: page errors');
    await r.ctx.close();
    r = await open(browser, {w: 412, h: 860, shell: 'phone', on: true});
    await r.page.screenshot({path: path.join(out, 'phone-on.png')});
    await checkOn(r, 'phone on', 412);
    await r.ctx.close();
    // A reload paints the one-row header before the box answers (the device keeps the last answer).
    // Phone, switch off: nothing changes.
    r = await open(browser, {w: 412, h: 860, shell: 'phone', on: false});
    await r.page.screenshot({path: path.join(out, 'phone-off.png')});
    await checkOff(r, 'phone off', 412);
    assert.deepEqual(r.errors, [], 'phone off: page errors');
    await r.ctx.close();
    // Phone with the Wizard's matched-chats switch on as well: still one row.
    r = await open(browser, {w: 412, h: 860, shell: 'phone', tweaks: 'wizard/matched-chats', on: true});
    await checkOn(r, 'phone on + matched', 412);
    await r.page.screenshot({path: path.join(out, 'phone-on-matched.png')});
    await r.ctx.close();
    // Narrow phone (360 px): the row still fits.
    r = await open(browser, {w: 360, h: 760, shell: 'phone', on: true});
    await checkOn(r, 'phone 360 on', 360);
    await r.page.screenshot({path: path.join(out, 'phone-360-on.png')});
    await r.ctx.close();
    // Desktop split, switch on: the list pane has the same header.
    r = await open(browser, {w: 1100, h: 800, shell: 'desktop', on: true});
    await r.page.screenshot({path: path.join(out, 'desktop-on.png')});
    const [pane] = await boxes(r.frame, '.u-pane-list');
    await checkOn(r, 'desktop on', pane ? pane.right : 1100);
    assert.deepEqual(r.errors, [], 'desktop on: page errors');
    await r.ctx.close();
    console.log('human chats header: all checks passed; shots in', out);
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
