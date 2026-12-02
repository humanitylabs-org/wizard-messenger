// Issue 547 (on for everyone; the switch filter-bar is gone): on a phone, Human chats' two bottom filter rows (All / Unread /
// Medium / Low, then the network icons and Filters) and the floating + become ONE opaque bar of three pills, All ·
// Unread · Filter ▴, floating 12 px from the edges over a fade of the list. Exactly one filter is on at a time: All,
// Unread, or one label / network / priority / type, which the third pill then names ("Family ▴"). Filter opens one short
// menu (Labels with colour dots and + New label, Networks with brand marks, then More filters › with Priority and Type),
// anchored above the bar at its right edge with a pointer on the pill, at most half the screen tall. New chat is the first
// item of the list's ⋯ menu (also the title bar's ⋯ inside Wizard), and the n key still opens it. A stale stored
// off (this device's old messenger.filterBar or an old box's filter-bar entry) changes nothing.
// Synthetic API only, no container: PLAYWRIGHT_MODULE=... node tests/filter_bar_browser.cjs [outdir]
// SHOTS_ONLY=1 writes the 390 px pitch shots (on.png, menu.png, chosen.png, more.png) in two skins and stops.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'filter-bar-shots');
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const SWITCH = 'filter-bar'; // gone; served only as an old box's stale entry
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const now = Date.now(), min = 60e3;
const base = (id, name, net, text, unread, ago, extra = {}) => ({id, display_name: name, avatar: null, identities: [{id: id + '-i', network: net, kind: 'person', label: name}], labels: [], unread, muted: false, low_priority: false, last: {text, timestamp: now - ago * min, outgoing: false}, language: '', peer_read_ts: 0, ...extra});
const LONG = 'Neighbourhood book club and friends';
const PEOPLE = [base('ana', 'Ana Silva', 'whatsapp', 'Are we still on for dinner tonight?', 2, 1, {labels: ['Family']}), base('ben', 'Ben Okafor', 'signal', 'Sent you the photos from Saturday', 0, 12, {labels: ['Work']}),
  base('chloe', 'Chloe Martin', 'telegram', 'Haha yes exactly', 1, 45, {labels: ['Friends']}), base('dan', 'Dan Wu', 'line', 'See you tomorrow', 0, 120, {labels: ['Family']}),
  base('eve', 'Eve Adams', 'whatsapp', 'Lunch on Friday?', 0, 200, {medium_priority: true}), base('finn', 'Finn Berg', 'signal', 'Got it, thanks', 3, 300, {low_priority: true}),
  base('gia', 'Gia Rossi', 'telegram', 'Photos are up', 0, 400, {labels: [LONG]}), base('hal', 'Hal Moore', 'line', 'On my way', 0, 500),
  base('ivy', 'Ivy Chen', 'whatsapp', 'Call me later', 0, 600), base('jon', 'Jon Park', 'signal', 'Sounds good', 0, 700)];
const GROUPS = [{...base('g-team', 'Team lunch', 'telegram', 'Pizza?', 1, 30), identities: [{id: 'g-team-i', network: 'telegram', kind: 'group', label: 'Team lunch'}]}];
const LABELS = ['Family', 'Friends', 'Work', LONG];
// Two Wizard skins as their apps get them (wizard-ux core/appearance-host.js tokens), Roboto as the UI font.
const SKINS = {
  nebula: {scheme: 'dark', tokens: {canvas: 'transparent', base: '#0b0817', surface: 'color-mix(in srgb, #f3efff 6%, transparent)', 'surface-raised': 'color-mix(in srgb, #f3efff 10%, transparent)', text: '#f3efff', 'text-secondary': '#b9b0d8', 'text-muted': '#7d74a3', border: 'rgba(205,190,255,.24)', accent: '#b99bff', 'on-accent': '#0b0817', 'font-ui': 'Roboto, system-ui, sans-serif'}},
  light: {scheme: 'light', tokens: {canvas: 'transparent', base: '#f6f3ec', surface: 'color-mix(in srgb, #1d1b17 6%, transparent)', 'surface-raised': 'color-mix(in srgb, #1d1b17 10%, transparent)', text: '#1d1b17', 'text-secondary': '#4a463e', 'text-muted': '#7a7468', border: 'rgba(60,50,30,.18)', accent: '#6b4bd8', 'on-accent': '#fffdf8', 'font-ui': 'Roboto, system-ui, sans-serif'}},
};

async function open(browser, {w = 390, h = 844, shell = 'phone', on, skin = 'nebula', barTools = true, tweaks = '', stored = false}) {
  const mobile = w < 600, state = {on};
  const ctx = await browser.newContext({viewport: {width: w, height: h}, deviceScaleFactor: 1, isMobile: mobile, hasTouch: mobile, colorScheme: SKINS[skin].scheme});
  await ctx.addInitScript(({skin, barTools, stored}) => {
    if (window === top) return; // the stand-in Wizard page
    if (stored && !sessionStorage.getItem('seeded')) { sessionStorage.setItem('seeded', '1'); localStorage.setItem('messenger.filterBar', '0'); }
    const noop = () => {};
    window.__bar = {tools: null, fn: null};
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop},
      titlebar: {set: (tools, fn) => { window.__bar.tools = tools; window.__bar.fn = fn; return Promise.resolve(barTools); }}};
    const mark = () => {
      const r = document.documentElement; if (!r) return false;
      r.dataset.wzHosted = ''; r.dataset.colorScheme = skin.scheme;
      for (const [k, v] of Object.entries(skin.tokens)) r.style.setProperty('--wz-' + k, v);
      return true;
    };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
  }, {skin: SKINS[skin], barTools, stored});
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const ownKey = '11'.repeat(32), identity = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
  await page.route('https://messenger.test/**', async route => {
    const url = new URL(route.request().url()), p = url.pathname.slice(1);
    const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
    if (p === 'wizard.html') return route.fulfill({status: 200, contentType: 'text/html', body: `<!doctype html><html data-shell="${shell}" data-tweaks="${tweaks}"><meta name="viewport" content="width=device-width,initial-scale=1"><body style="margin:0;background:${SKINS[skin].tokens.base}"><iframe id="app" src="/" style="display:block;border:0;width:${w}px;height:${h}px"></iframe></body></html>`});
    if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
    if (p === 'api/view/switches') {
      if (route.request().method() === 'POST') { const b = JSON.parse(route.request().postData() || '{}'); if (b.id === SWITCH && 'on' in b) state.on = b.on; }
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: state.on === undefined ? [] : [
        {id: SWITCH, name: 'One filter bar', description: '', on: state.on, default: false, issues: ['humanitylabs-org/wizard-messenger#547'], tried: false, vote: null}]})});
    }
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity});
    if (p === 'api/contacts') return ok({contacts: []});
    if (p === 'api/invites') return ok({invites: []});
    if (p === 'api/dms') return ok({dms: []});
    if (p === 'api/unified/connectors') return ok({providers: ['whatsapp', 'signal', 'telegram', 'line'].map(n => ({network: n, label: n, supported: true, state: 'connected'})).concat([{network: 'instagram', label: 'Instagram', supported: true, state: 'not_configured'}])});
    if (p === 'api/unified/people') return ok({people: PEOPLE, seq: 5});
    if (p === 'api/unified/groups') return ok({groups: GROUPS, seq: 5});
    if (p === 'api/unified/labels') return ok({labels: LABELS.map(name => ({name, chats: 1})), rev: 1});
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
  await frame().evaluate(() => document.fonts.ready);
  return {ctx, page, app, frame, errors, state};
}

async function look(frame) {
  return frame().evaluate(() => {
    const seen = n => !!n && n.getClientRects().length > 0 && n.getBoundingClientRect().width > 0 && getComputedStyle(n).visibility !== 'hidden' && getComputedStyle(n).display !== 'none';
    const box = n => { const b = n.getBoundingClientRect(); return {t: Math.round(b.top), b: Math.round(b.bottom), l: Math.round(b.left), r: Math.round(b.right), h: Math.round(b.height), w: Math.round(b.width)}; };
    const bar = document.getElementById('u-fbar'), rows = document.getElementById('u-filters'), fab = document.querySelector('.u-fab');
    const pills = bar && seen(bar) ? [...bar.querySelectorAll('.u-fpill')].map(b => {
      const text = b.querySelector('.u-fp-text'), chev = b.querySelector('.u-fp-chev'), cs = getComputedStyle(b), c = b.querySelector('.u-fp-count');
      return {kind: b.dataset.kind, text: text.textContent.trim(), count: c && seen(c) ? c.textContent.trim() : '', on: b.classList.contains('on'), bg: cs.backgroundColor, color: cs.color, weight: cs.fontWeight, size: cs.fontSize, font: cs.fontFamily,
        clipped: text.scrollWidth > text.clientWidth + 1, chev: chev ? {...box(chev), seen: seen(chev)} : null, mark: !!b.querySelector('.u-fp-ic:not([hidden]) > *'), dot: b.querySelector('.u-fp-ic .u-fdot')?.className || '', ...box(b)};
    }) : [];
    const menu = document.querySelector('.u-fmenu'), caret = menu?.querySelector('.u-fm-caret');
    const m = menu && seen(menu) ? {...box(menu), heads: [...menu.querySelectorAll('.u-fm-h')].map(h => h.textContent.trim()), seps: menu.querySelectorAll('.u-fm-h.sep').length,
      rows: [...menu.querySelectorAll('.u-fm-row, .u-fm-back')].map(r => ({name: (r.querySelector('.u-fm-nm') || r).textContent.trim(), n: r.querySelector('.u-fm-n')?.textContent.trim() || '', checked: r.getAttribute('aria-checked') === 'true', check: !!r.querySelector('.u-fm-ck svg') && !r.classList.contains('u-fm-more'),
        dot: r.querySelector('.u-fm-ic .u-fdot')?.className || '', brand: !!r.querySelector('.u-fm-ic .net-badge'), tag: !!r.querySelector('.u-fm-ic svg path[d^="M3 12V4"]'), h: Math.round(r.getBoundingClientRect().height), nr: r.querySelector('.u-fm-n') ? Math.round(r.querySelector('.u-fm-n').getBoundingClientRect().right) : 0})),
      caret: caret ? box(caret) : null, bg: getComputedStyle(menu).backgroundColor, img: getComputedStyle(menu).backgroundImage, radius: getComputedStyle(menu).borderRadius,
      scroll: [menu.querySelector('.u-fm-body').scrollHeight, menu.querySelector('.u-fm-body').clientHeight], fade: menu.classList.contains('more-below')} : null;
    const people = [...document.querySelectorAll('.u-list .u-person')].filter(seen).map(n => (n.querySelector('strong, .u-name')?.textContent || n.textContent).trim().split('\n')[0]);
    const cs = bar && getComputedStyle(bar);
    return {mark: document.documentElement.hasAttribute('data-filter-bar'), vh: innerHeight, vw: innerWidth, bar: bar && seen(bar) ? {...box(bar), radius: cs.borderRadius, bg: cs.backgroundColor, img: cs.backgroundImage, cols: cs.gridTemplateColumns} : null,
      rows: rows && seen(rows) ? {seg: !!rows.querySelector('.u-seg'), nets: !!rows.querySelector('.u-netrow')} : null, fab: fab && seen(fab) ? box(fab) : null, pills, menu: m, people,
      tools: window.__bar.tools ? window.__bar.tools.map(t => t.id) : null, nkey: !!document.querySelector('.u-keys [data-wz-key="n"]'), overlay: document.querySelector('#u-overlay .u-sheet h2')?.textContent || ''};
  });
}
const shot = (r, name) => r.page.screenshot({path: path.join(out, name)});
const tapPill = async (r, kind) => { await r.app.locator(`#u-fbar .u-fpill[data-kind=${kind}]`).click(); await r.page.waitForTimeout(450); };
const pickRow = async (r, name) => { await r.app.locator('.u-fmenu .u-fm-row', {hasText: name}).first().click(); await r.page.waitForTimeout(450); };
const opaque = c => !/rgba\(.*,\s*0(\.\d+)?\)$/.test(c) && c !== 'transparent';

(async () => {
  const browser = await chromium.launch({args: ['--no-sandbox']});
  try {
    if (process.env.SHOTS_ONLY) {
      for (const skin of Object.keys(SKINS)) {
        const r = await open(browser, {skin}); await shot(r, `on-${skin}.png`);
        await tapPill(r, 'filter'); await shot(r, `menu-${skin}.png`);
        await pickRow(r, 'Family'); await shot(r, `chosen-${skin}.png`);
        await tapPill(r, 'filter'); await r.app.locator('.u-fm-more').click(); await r.page.waitForTimeout(400); await shot(r, `more-${skin}.png`);
        await r.ctx.close();
      }
      console.log('filter bar: pitch shots in', out); return;
    }
    // 0. No switch any more: an old box still answering filter-bar off and this device's stored value change nothing,
    // and the stored value is cleared.
    const off = await open(browser, {on: false, stored: true});
    const O = await look(off.frame); await shot(off, 'stale-off.png');
    assert.ok(O.mark && O.bar && !O.rows && !O.fab, 'stale off: still the one bar ' + JSON.stringify({mark: O.mark, bar: O.bar, rows: O.rows, fab: O.fab}));
    assert.equal(await off.frame().evaluate(() => localStorage.getItem('messenger.filterBar')), null, 'stale off: the stored value is cleared');
    await off.ctx.close();
    for (const skin of Object.keys(SKINS)) {
      const r = await open(browser, {skin});
      const S = await look(r.frame); await shot(r, `on-${skin}.png`);
      // 1. One bar, three pills, no rows, no +.
      assert.ok(S.mark && S.bar && !S.rows && !S.fab, skin + ': one bar, no rows, no + ' + JSON.stringify({bar: S.bar, rows: S.rows, fab: S.fab}));
      assert.deepEqual(S.pills.map(p => p.text), ['All', 'Unread', 'Filter'], skin + ': All · Unread · Filter');
      assert.ok(S.bar.l === 12 && S.bar.r === S.vw - 12 && S.bar.b === S.vh - 12 && S.bar.h === 44 && S.bar.radius === '22px', skin + ': 12 px from the edges and the bottom, AI chats\' bar height 44 px, radius 22 ' + JSON.stringify(S.bar));
      const [a, u, f] = S.pills; assert.ok(Math.abs(a.w - u.w) <= 1 && Math.abs(f.w / a.w - 1.3) < 0.03, skin + ': 1fr 1fr 1.3fr ' + S.pills.map(p => p.w));
      assert.ok(a.on && !u.on && !f.on, skin + ': All is the one shown');
      assert.equal(u.count, '3', skin + ': Unread carries a quiet count of chats that ping (Ana, Chloe, Team lunch; never Medium or Low)');
      assert.ok(f.chev && f.chev.seen && f.chev.w === 16 && f.chev.r <= f.r - 4 && f.chev.l >= f.l, skin + ': the chevron is visible inside the Filter pill ' + JSON.stringify(f));
      assert.ok(opaque(S.bar.bg) && S.bar.img !== 'none', skin + ': the bar is opaque ' + S.bar.bg);
      assert.ok(S.pills.every(p => p.weight === '600' && p.size === '15px' && /Roboto/.test(p.font)), skin + ': equal-weight words in the skin font ' + JSON.stringify(S.pills.map(p => [p.weight, p.size, p.font])));
      assert.notEqual(a.bg, u.bg, skin + ': the shown pill has its tint');
      assert.deepEqual(S.tools, ['qr', 'agent-rows', 'search', 'more'], skin + ': in Wizard\'s title bar the list\'s ⋯ takes the gear\'s place ' + JSON.stringify(S.tools));
      // 2. Unread, then All.
      await tapPill(r, 'unread');
      let U = await look(r.frame);
      assert.ok(U.pills[1].on && !U.pills[0].on, skin + ': Unread is the one shown');
      assert.deepEqual(U.people.filter(n => !/^(Agent|Reports)/.test(n)).sort(), ['Ana Silva', 'Chloe Martin', 'Team lunch'], skin + ': Unread lists the unread chats ' + JSON.stringify(U.people));
      await tapPill(r, 'all');
      // 3. The menu: above the bar at its right edge, the pointer on the Filter pill, half the screen at most.
      await tapPill(r, 'filter');
      const M = await look(r.frame); await shot(r, `menu-${skin}.png`);
      assert.ok(M.menu, skin + ': Filter opens the menu');
      assert.ok(M.pills.length === 3 && M.bar, skin + ': the bar stays in front of the scrim');
      assert.ok(Math.abs(M.menu.r - M.bar.r) <= 1 && Math.abs(M.menu.b - (M.bar.t - 10)) <= 1, skin + ': right edge on the bar\'s, 10 px above it ' + JSON.stringify({menu: M.menu, bar: M.bar}));
      assert.ok(M.menu.t >= 40 && M.menu.h <= M.vh * 0.5 + 1, skin + ': at most half the screen, never clipped at the top ' + JSON.stringify(M.menu));
      const fc = (M.pills[2].l + M.pills[2].r) / 2, cc = (M.menu.caret.l + M.menu.caret.r) / 2;
      assert.ok(Math.abs(fc - cc) <= 2 && M.menu.caret.t > M.menu.b - 12, skin + ': the pointer sits on the Filter pill\'s centre ' + JSON.stringify({fc, caret: M.menu.caret}));
      assert.deepEqual(M.menu.heads, ['Labels', 'Networks'], skin + ': Labels, then Networks');
      assert.equal(M.menu.seps, 1, skin + ': one divider at the top level');
      const names = M.menu.rows.map(x => x.name);
      assert.deepEqual(names, ['Family', 'Friends', LONG, 'Work', 'New label', 'LINE', 'Signal', 'Telegram', 'WhatsApp', 'More filters'], skin + ': labels, + New label, connected networks, More filters ' + JSON.stringify(names));
      const labelRows = M.menu.rows.slice(0, 4);
      assert.ok(labelRows.every(x => /tone-\d+/.test(x.dot) && !x.tag) && new Set(labelRows.map(x => x.dot)).size === 4, skin + ': each label its own colour dot, no tag icon ' + JSON.stringify(labelRows.map(x => x.dot)));
      assert.ok(M.menu.rows.slice(5, 9).every(x => x.brand), skin + ': networks show their brand marks');
      assert.ok(M.menu.rows.filter(x => !/More filters|Back/.test(x.name)).every(x => x.h === 44), skin + ': 44 px rows');
      assert.ok(new Set(M.menu.rows.filter(x => x.n).map(x => x.nr)).size === 1, skin + ': counts right-aligned in one column ' + JSON.stringify(M.menu.rows.map(x => [x.name, x.n, x.nr])));
      assert.deepEqual(M.menu.rows.filter(x => x.n).map(x => [x.name, x.n]), [['Family', '1'], ['Friends', '1'], ['Telegram', '2'], ['WhatsApp', '1']], skin + ': unread-chat counts');
      assert.ok(!M.menu.rows.some(x => x.check), skin + ': no check while All is shown');
      assert.ok(opaque(M.menu.bg) && M.menu.radius === '18px', skin + ': opaque apps-menu panel ' + JSON.stringify([M.menu.bg, M.menu.radius]));
      // 4. Pick Family: only Family, "Family ▴" shown; All clears it; the chosen pill reopens with its row checked.
      await pickRow(r, 'Family');
      const F = await look(r.frame); await shot(r, `chosen-${skin}.png`);
      assert.ok(!F.menu, skin + ': picking closes the menu');
      assert.ok(F.pills[2].on && F.pills[2].text === 'Family' && F.pills[2].mark && /tone-/.test(F.pills[2].dot) && !F.pills[0].on && !F.pills[1].on, skin + ': "Family ▴" is the one shown ' + JSON.stringify(F.pills));
      assert.deepEqual(F.people.sort(), ['Ana Silva', 'Dan Wu'], skin + ': only Family chats ' + JSON.stringify(F.people));
      await tapPill(r, 'filter');
      const F2 = await look(r.frame);
      assert.deepEqual(F2.menu.rows.filter(x => x.checked).map(x => x.name), ['Family'], skin + ': reopens with Family checked');
      assert.deepEqual(F2.menu.rows.filter(x => x.check).map(x => x.name), ['Family'], skin + ': the check on the chosen row only');
      // Tapping Filter again closes it; an outside tap and Back do too.
      await tapPill(r, 'filter'); assert.ok(!(await look(r.frame)).menu, skin + ': Filter again closes');
      await tapPill(r, 'filter'); await r.page.mouse.click(40, 120); await r.page.waitForTimeout(500); assert.ok(!(await look(r.frame)).menu, skin + ': an outside tap closes');
      assert.ok((await look(r.frame)).pills[2].on, skin + ': the outside tap kept the filter');
      await tapPill(r, 'filter'); await r.page.keyboard.press('Escape'); await r.page.waitForTimeout(400); assert.ok(!(await look(r.frame)).menu, skin + ': Back closes');
      await tapPill(r, 'all');
      const A = await look(r.frame);
      assert.ok(A.pills[0].on && A.pills[2].text === 'Filter' && !A.pills[2].on, skin + ': All clears the filter');
      // 5. A network, a long label (ellipsis, chevron whole), and More filters (Priority, Type).
      await tapPill(r, 'filter'); await pickRow(r, 'Telegram');
      const T = await look(r.frame);
      assert.ok(T.pills[2].text === 'Telegram' && T.pills[2].mark, skin + ': a network with its brand mark');
      assert.deepEqual(T.people.sort(), ['Chloe Martin', 'Gia Rossi', 'Team lunch'], skin + ': only Telegram chats');
      await tapPill(r, 'filter'); await pickRow(r, LONG);
      const G = await look(r.frame); await shot(r, `long-${skin}.png`);
      assert.ok(G.pills[2].clipped && G.pills[2].chev.r <= G.pills[2].r - 4 && G.pills[2].chev.w === 16, skin + ': a long name ellipsizes, the chevron stays whole ' + JSON.stringify(G.pills[2]));
      await tapPill(r, 'filter'); await r.app.locator('.u-fm-more').click(); await r.page.waitForTimeout(400);
      const P = await look(r.frame); await shot(r, `more-${skin}.png`);
      assert.deepEqual(P.menu.heads, ['Priority', 'Type'], skin + ': More filters holds Priority and Type');
      assert.deepEqual(P.menu.rows.map(x => x.name), ['More filters', 'Medium', 'Low', 'Direct', 'Groups'], skin + ': Medium, Low, Direct, Groups ' + JSON.stringify(P.menu.rows.map(x => x.name)));
      await pickRow(r, 'Low');
      const W = await look(r.frame);
      assert.ok(W.pills[2].text === 'Low' && W.pills[2].on && W.pills[2].mark, skin + ': Low ▴');
      assert.deepEqual(W.people, ['Finn Berg'], skin + ': only Low chats');
      await tapPill(r, 'filter');
      const W2 = await look(r.frame);
      assert.deepEqual(W2.menu.heads, ['Priority', 'Type'], skin + ': a chosen priority reopens its own level');
      await r.app.locator('.u-fm-back').click(); await r.page.waitForTimeout(300);
      assert.deepEqual((await look(r.frame)).menu.heads, ['Labels', 'Networks'], skin + ': the back row returns to labels and networks');
      await r.app.locator('.u-fm-more').click(); await pickRow(r, 'Groups');
      assert.deepEqual((await look(r.frame)).people, ['Team lunch'], skin + ': Groups');
      await tapPill(r, 'all');
      // 6. New chat: first in the ⋯ menu (Wizard's title bar ⋯), and the n key.
      await r.frame().evaluate(() => window.__bar.fn({id: 'more'})); await r.page.waitForTimeout(400);
      const items = await r.app.locator('.u-inbox-menu .u-act').allTextContents();
      assert.deepEqual(items.slice(0, 2), ['New chat', 'Settings'], skin + ': New chat leads ⋯, then Settings ' + JSON.stringify(items));
      await shot(r, `more-menu-${skin}.png`);
      await r.app.locator('.u-inbox-menu .u-act', {hasText: 'New chat'}).click(); await r.page.waitForTimeout(500);
      assert.equal((await look(r.frame)).overlay, 'New chat', skin + ': it opens the new-chat sheet');
      await r.page.keyboard.press('Escape'); await r.page.waitForTimeout(400);
      const K = await look(r.frame);
      assert.ok(K.nkey && !K.overlay, skin + ': n is still New chat');
      await r.app.locator('.u-keys [data-wz-key="n"]').evaluate(b => b.click()); await r.page.waitForTimeout(500);
      assert.equal((await look(r.frame)).overlay, 'New chat', skin + ': n opens the new-chat sheet');
      await r.page.keyboard.press('Escape'); await r.page.waitForTimeout(400);
      if (skin === 'nebula') {
        // 7. An old box answering filter-bar off on a later poll: the bar stays.
        r.state.on = false;
        await r.frame().evaluate(() => document.dispatchEvent(new Event('visibilitychange'))); await r.page.waitForTimeout(1200);
        const X = await look(r.frame);
        assert.ok(X.mark && X.bar && !X.rows && !X.fab, 'stale off live: still the one bar ' + JSON.stringify({mark: X.mark, rows: X.rows}));
      }
      assert.deepEqual(r.errors, [], skin + ': no page errors');
      await r.ctx.close();
    }
    // A browser tab (no Wizard title bar): the list's own ⋯ leads with New chat.
    const tab = await open(browser, {barTools: false});
    const TB = await look(tab.frame), head = await tab.frame().evaluate(() => { const b = document.querySelector('#unified-inbox > .u-header').getBoundingClientRect(); return {t: Math.round(b.top), b: Math.round(b.bottom)}; });
    assert.ok(TB.bar && TB.bar.b === head.t - 12 && head.b === TB.vh, 'browser tab: the bar floats 12 px above Messenger\'s own bottom toolbar ' + JSON.stringify({bar: TB.bar, head}));
    await shot(tab, 'tab.png');
    await tab.app.locator('.u-inbox-more').first().click(); await tab.page.waitForTimeout(400);
    const items = await tab.app.locator('.u-inbox-menu .u-act').allTextContents();
    assert.equal(items[0], 'New chat', 'own ⋯ leads with New chat ' + JSON.stringify(items));
    await shot(tab, 'tab-more.png'); await tab.ctx.close();
    // Under Wizard's one app header (wizard/app-header: Search and ⋯ in the header) the ⋯ still leads with New chat.
    const hdr = await open(browser, {tweaks: 'wizard/app-header'});
    const HD = await look(hdr.frame);
    assert.ok(HD.bar && !HD.fab, 'app header: the one bar ' + JSON.stringify(HD.bar));
    assert.deepEqual(HD.tools, ['search', 'more'], 'app header: Search and ⋯ ' + JSON.stringify(HD.tools));
    await hdr.frame().evaluate(() => window.__bar.fn({id: 'more'})); await hdr.page.waitForTimeout(400);
    const hItems = await hdr.app.locator('.u-inbox-menu .u-act').allTextContents();
    assert.deepEqual(hItems.slice(0, 2), ['New chat', 'Settings'], 'app header: New chat, then Settings ' + JSON.stringify(hItems));
    assert.equal(hItems.filter(i => /^Settings/.test(i)).length, 1, 'app header: Settings once');
    assert.deepEqual(hdr.errors, [], 'app header: no page errors'); await hdr.ctx.close();
    // Phone only: the desktop shell and a wide window are untouched.
    for (const [shell, w] of [['desktop', 390], ['phone', 800]]) {
      const r = await open(browser, {w, h: 844, shell});
      const S = await look(r.frame); await shot(r, `untouched-${shell}-${w}.png`);
      assert.ok(!S.mark && !S.bar && S.rows?.seg && S.fab, `${shell} ${w}: untouched ` + JSON.stringify({mark: S.mark, bar: S.bar}));
      await r.ctx.close();
    }
    console.log('filter bar: all checks passed; shots in', out);
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
