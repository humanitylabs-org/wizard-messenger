// Issue 528 (app switch bottom-tabs, off by default; also on while Wizard's own wizard/phone-bottom-tabs is): on a
// phone, Human chats' All / Unread / Medium / Low tabs sit in one slim row at the very bottom of Messenger's screen
// (inside Wizard: right above its bar), the word and its count with no icon, the one shown in the capsule look of
// Wizard's selected bar tile (accent fill and ring, accent bold word), the others muted; one line at every phone width.
// The top keeps the title and the icons on one line (no tabs there). The tabs do what they did (Unread shows the
// unread chats). The + button stands above the row. Flipping the box's switch off live brings today's list back; the
// desktop shell and a wide window are never touched; with the switch off nothing changes.
// Synthetic API only, no container: PLAYWRIGHT_MODULE=... node tests/bottom_tabs_browser.cjs [outdir]
// SHOTS_ONLY=1 writes the 412 px pitch shots (off.png, on.png) and stops.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'bottom-tabs-shots');
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const SWITCH = 'bottom-tabs', TWEAK = 'wizard/phone-bottom-tabs', PHONE_BAR = 'wizard/phone-chat-bar';
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const now = Date.now(), min = 60e3;
const base = (id, name, net, text, unread, ago) => ({id, display_name: name, avatar: null, identities: [{id: id + '-i', network: net, kind: 'person', label: name}], labels: [], unread, muted: false, low_priority: false, last: {text, timestamp: now - ago * min, outgoing: false}, language: '', peer_read_ts: 0});
const PEOPLE = [base('ana', 'Ana Silva', 'whatsapp', 'Are we still on for dinner tonight?', 2, 1), base('ben', 'Ben Okafor', 'signal', 'Sent you the photos from Saturday', 0, 12),
  base('chloe', 'Chloe Martin', 'telegram', 'Haha yes exactly', 1, 45), base('dan', 'Dan Wu', 'line', 'See you tomorrow', 0, 120),
  base('eve', 'Eve Adams', 'whatsapp', 'Lunch on Friday?', 0, 200), base('finn', 'Finn Berg', 'signal', 'Got it, thanks', 0, 300),
  base('gia', 'Gia Rossi', 'telegram', 'Photos are up', 0, 400), base('hal', 'Hal Moore', 'line', 'On my way', 0, 500),
  base('ivy', 'Ivy Chen', 'whatsapp', 'Call me later', 0, 600), base('jon', 'Jon Park', 'signal', 'Sounds good', 0, 700)];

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
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: [{id: SWITCH, name: 'Tabs at the bottom', description: '', on: state.on, default: false, issues: ['humanitylabs-org/wizard-messenger#528'], tried: false, vote: null}]})});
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

async function look(frame) {
  return frame().evaluate(() => {
    const seen = n => !!n && n.getClientRects().length > 0 && n.getBoundingClientRect().width > 0 && getComputedStyle(n).visibility !== 'hidden' && getComputedStyle(n).display !== 'none';
    const box = n => { const b = n.getBoundingClientRect(); return {t: Math.round(b.top), b: Math.round(b.bottom), l: Math.round(b.left), r: Math.round(b.right), h: Math.round(b.height), w: Math.round(b.width)}; };
    const accentOf = () => { const p = document.createElement('i'); p.style.color = 'var(--wz-accent, var(--accent))'; document.documentElement.append(p); const c = getComputedStyle(p).color; p.remove(); return c; };
    const f = document.getElementById('u-filters'), seg = f?.querySelector('.u-seg');
    const tabs = seg ? [...seg.querySelectorAll('.u-seg-btn')].filter(seen).map(b => {
      const cs = getComputedStyle(b), c = b.querySelector('.u-seg-count'), ccs = c && getComputedStyle(c);
      return {name: b.querySelector('.u-seg-text').textContent.trim(), count: c && seen(c) ? c.textContent.trim() : '', on: b.getAttribute('aria-checked') === 'true', color: cs.color, weight: +cs.fontWeight, size: cs.fontSize, pad: cs.paddingLeft + ' ' + cs.paddingRight, radius: cs.borderRadius,
        capsule: cs.backgroundImage !== 'none' && /inset/.test(cs.boxShadow), ring: cs.boxShadow, icons: b.querySelectorAll('svg, img').length,
        badge: c && seen(c) ? {h: Math.round(c.getBoundingClientRect().height), bg: ccs.backgroundColor, color: ccs.color, size: ccs.fontSize} : null, ...box(b)};
    }) : [];
    const row = document.querySelector('.u-hc-row'), head = document.querySelector('.u-hc-head');
    const ctl = row && seen(row) ? [...row.querySelectorAll('button')].filter(seen).map(n => (n.getAttribute('aria-label') || '').trim()) : [];
    const people = [...document.querySelectorAll('.u-list .u-person')].filter(seen), list = document.querySelector('.u-list'), fab = document.querySelector('.u-fab');
    return {marks: {low: document.documentElement.hasAttribute('data-bottom-tabs'), one: document.documentElement.hasAttribute('data-human-chats'), bar: document.documentElement.hasAttribute('data-phone-chat-bar')},
      accent: accentOf(), vh: innerHeight, filters: f && seen(f) ? {...box(f), inRow: !!f.closest('.u-hc-row'), nets: !!f.querySelector('.u-netrow') && seen(f.querySelector('.u-netrow')), sw: seg.scrollWidth, cw: seg.clientWidth} : null, tabs,
      titles: [...document.querySelectorAll('h1')].filter(seen).map(n => ({text: n.textContent.trim(), inRow: !!n.closest('.u-hc-row'), ...box(n)})), head: head && seen(head) ? box(head) : null,
      row: row && seen(row) ? {...box(row), ctl} : null, people: people.map(n => n.querySelector('.u-name, .u-person-name, strong, b')?.textContent.trim() || n.textContent.trim().slice(0, 12)),
      first: people[0] ? box(people[0]) : null, list: list ? box(list) : null, fab: fab && seen(fab) ? box(fab) : null};
  });
}
const shot = (r, name) => r.page.screenshot({path: path.join(out, name)});
const names = L => L.tabs.map(t => t.name);

(async () => {
  const browser = await chromium.launch({args: ['--no-sandbox']});
  try {
    if (process.env.SHOTS_ONLY) {
      for (const on of [false, true]) { const r = await open(browser, {w: 412, h: 860, shell: 'phone', on}); await shot(r, on ? 'on.png' : 'off.png'); await r.ctx.close(); }
      console.log('bottom tabs: pitch shots in', out); return;
    }
    // 1./2./3. The switch on, Wizard's phone: the tabs at the very bottom, one slim line, the capsule on the one shown.
    for (const w of [412, 360, 320, 280]) {
      const r = await open(browser, {w, h: 860, shell: 'phone', on: true});
      const S = await look(r.frame);
      await shot(r, `on-${w}.png`);
      assert.deepEqual(S.marks, {low: true, one: true, bar: false}, w + ': the bottom tabs and the one-row header ' + JSON.stringify(S.marks));
      assert.ok(S.filters && !S.filters.inRow && !S.filters.nets, w + ': the tabs left the top row, no network chips row ' + JSON.stringify(S.filters));
      assert.ok(Math.abs(S.filters.b - S.vh) <= 1, w + ': the row is the very bottom of the screen (right above Wizard\'s bar) ' + JSON.stringify({filters: S.filters, vh: S.vh}));
      // AI chats' bottom tab numbers (wizard-ux issue 2220): a 44 px row, the tabs centred 6 px apart, each 32 px tall
      // with 14 px words and 14 px side padding, counts in an 18 px badge; the one shown bold (700) in the capsule.
      assert.equal(S.filters.h, 44, w + ': a 44 px row ' + JSON.stringify(S.filters));
      assert.ok(S.tabs.every(t => t.h === 32 && t.size === '14px' && t.pad === '14px 14px' && t.radius === '16px'), w + ': 32 px pills of 14 px words ' + JSON.stringify(S.tabs));
      for (let i = 1; i < S.tabs.length; i++) assert.ok(Math.abs(S.tabs[i].l - S.tabs[i - 1].r - 6) <= 1, w + ': 6 px apart ' + JSON.stringify(S.tabs));
      assert.ok(Math.abs((S.tabs[0].l - S.filters.l) - (S.filters.r - S.tabs.at(-1).r)) <= 2, w + ': centred ' + JSON.stringify({filters: S.filters, tabs: S.tabs}));
      const badge = S.tabs.find(t => t.name === 'Unread').badge;
      assert.ok(badge && badge.h === 18 && badge.size === '12px' && badge.bg !== 'rgba(0, 0, 0, 0)' && badge.color === 'rgb(255, 255, 255)', w + ': the count is a badge ' + JSON.stringify(badge));
      assert.deepEqual(names(S), ['All', 'Unread', 'Medium', 'Low'], w + ': the four tabs');
      assert.ok(S.tabs.every(t => t.t === S.tabs[0].t && t.r <= S.filters.r && t.l >= S.filters.l) && S.filters.sw <= S.filters.cw + 1, w + ': one line, nothing spills or scrolls ' + JSON.stringify(S.tabs));
      assert.ok(S.tabs.every(t => t.icons === 0), w + ': words and counts only, no icon');
      assert.equal(S.tabs.find(t => t.name === 'Unread').count, '2', w + ': Unread keeps its count');
      const on = S.tabs.filter(t => t.on), off = S.tabs.filter(t => !t.on);
      assert.ok(on.length === 1 && on[0].name === 'All' && on[0].capsule && on[0].color === S.accent && on[0].weight === 700, w + ': the one shown sits in the accent capsule, accent and bold ' + JSON.stringify({on, accent: S.accent}));
      assert.ok(off.every(t => !t.capsule && t.color !== S.accent && t.weight === 500), w + ': the others are muted ' + JSON.stringify(off));
      // The top: the title and the icons on one line; no tabs there; the chats right under it, the last one above the tabs.
      assert.ok(S.row && S.row.t <= 2 && S.titles.length === 1 && S.titles[0].text === 'Human chats' && S.titles[0].inRow && !S.head, w + ': title and icons on one top line ' + JSON.stringify({row: S.row, titles: S.titles, head: S.head}));
      assert.deepEqual(S.row.ctl, ['Search', 'Filters', 'My QR codes', 'Inbox options'], w + ': the top keeps only its icons');
      assert.ok(S.first && S.first.t - S.row.b <= 12 && S.list.b <= S.filters.t + 1, w + ': the list fills the room between ' + JSON.stringify({row: S.row, list: S.list, filters: S.filters}));
      assert.ok(S.fab && S.fab.b <= S.filters.t - 8, w + ': the + stands above the tabs ' + JSON.stringify({fab: S.fab, filters: S.filters}));
      if (w === 412) {
        // 4. Same behaviour: Unread shows the unread chats; All brings everyone back.
        await r.app.locator('#u-filters .u-seg-btn[data-seg=unread]').click(); await r.page.waitForTimeout(500);
        const U = await look(r.frame); await shot(r, 'on-unread.png');
        assert.ok(U.tabs.find(t => t.name === 'Unread').on && U.tabs.find(t => t.name === 'Unread').capsule, 'Unread is the one shown');
        assert.deepEqual(U.people.filter(n => /Ana|Ben|Chloe|Dan/.test(n)).map(n => n.split(' ')[0]), ['Ana', 'Chloe'], 'Unread lists the unread chats ' + JSON.stringify(U.people));
        await r.app.locator('#u-filters .u-seg-btn[data-seg=all]').click(); await r.page.waitForTimeout(400);
        // Filters (top row) still holds the networks.
        await r.app.locator('.u-hc-row .u-hc-filter').click();
        const menu = r.app.locator('.u-filter-menu'); await menu.waitFor({timeout: 5000});
        const items = await menu.locator('.u-act').allTextContents();
        assert.ok(['WhatsApp', 'Signal', 'Telegram', 'LINE'].every(n => items.some(t => t.includes(n))), 'Filters lists the networks ' + items);
        await r.page.keyboard.press('Escape'); await r.page.waitForTimeout(300);
        // 5. Switch off live (the box answers off on the next check): today's list.
        r.state.on = false;
        await r.frame().evaluate(() => document.dispatchEvent(new Event('visibilitychange'))); await r.page.waitForTimeout(1200);
        const O = await look(r.frame); await shot(r, 'flipped-off.png');
        assert.deepEqual(O.marks, {low: false, one: false, bar: false}, 'flipped off: today\'s list ' + JSON.stringify(O.marks));
        assert.ok(O.filters && O.filters.nets && !O.tabs.some(t => t.capsule), 'flipped off: today\'s filter rows ' + JSON.stringify(O.filters));
      }
      assert.deepEqual(r.errors, [], w + ': no page errors');
      await r.ctx.close();
    }
    // Wizard's own switch for the AI chats half turns it on too; with the AI and Humans bar on, the top row has no title.
    for (const tweaks of [TWEAK, TWEAK + ' ' + PHONE_BAR, PHONE_BAR]) {
      const r = await open(browser, {w: 412, h: 860, shell: 'phone', tweaks, on: tweaks === PHONE_BAR});
      const S = await look(r.frame); await shot(r, `with-${tweaks.replace(/\W+/g, '-')}.png`);
      assert.ok(S.marks.low && S.filters && !S.filters.inRow && Math.abs(S.filters.b - S.vh) <= 1, tweaks + ': tabs at the bottom ' + JSON.stringify(S.marks));
      assert.deepEqual(names(S), ['All', 'Unread', 'Medium', 'Low'], tweaks + ': the four tabs');
      if (tweaks.includes(PHONE_BAR)) {
        assert.ok(S.marks.bar && !S.titles.length && S.row && S.row.t <= 2, tweaks + ': no title, the icons row on top ' + JSON.stringify({titles: S.titles, row: S.row}));
        assert.deepEqual(S.row.ctl, ['My QR codes', 'Search', 'Filters', 'Inbox options'], tweaks + ': AI chats\' order of icons');
      }
      assert.deepEqual(r.errors, [], tweaks + ': no page errors');
      await r.ctx.close();
    }
    // Phone only: the desktop shell and a wide window are untouched; the switch off changes nothing.
    for (const [shell, w, on, tweaks] of [['desktop', 412, true, TWEAK], ['phone', 800, true, TWEAK], ['phone', 412, false, '']]) {
      const r = await open(browser, {w, h: 860, shell, tweaks, on});
      const S = await look(r.frame);
      await shot(r, `untouched-${shell}-${w}-${on ? 'on' : 'off'}.png`);
      assert.deepEqual(S.marks, {low: false, one: false, bar: false}, `${shell} ${w} ${on ? 'on' : 'off'}: untouched ` + JSON.stringify(S.marks));
      assert.ok(!S.tabs.some(t => t.capsule), `${shell} ${w}: no capsule`);
      if (w === 800) {
        // A phone-width window that grows past 600 px leaves the bottom tabs (and comes back when it narrows).
        await r.page.setViewportSize({width: 412, height: 860}); await r.page.evaluate(() => { document.getElementById('app').style.width = '412px'; }); await r.page.waitForTimeout(900);
        const N = await look(r.frame);
        assert.ok(N.marks.low && N.filters && Math.abs(N.filters.b - N.vh) <= 1, 'narrowed to a phone: the bottom tabs ' + JSON.stringify(N.marks));
      }
      assert.deepEqual(r.errors, [], `${shell} ${w}: no page errors`);
      await r.ctx.close();
    }
    console.log('bottom tabs: all checks passed; shots in', out);
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
