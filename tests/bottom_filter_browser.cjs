// Issue 646 (switch bottom-filter, off by default): on a phone the Messages list's bottom bar is All · Unread · Filter ▴
// in issue 640's tab styling beside the new-message button; Filter opens its list upward from the bar (pointer on the
// pill, Priority holds Medium and Low, Settings and more last); a chosen filter names the pill; the top bar keeps only
// Search. Off: issue 640's four tabs and top Filter, unchanged. Desktop untouched.
// Synthetic API only, no container: PLAYWRIGHT_MODULE=... node tests/bottom_filter_browser.cjs [outdir]
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'bottom-filter-shots');
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.png': 'image/png'};
const now = Date.now(), min = 60e3;
const base = (id, name, net, text, unread, ago, extra = {}) => ({id, display_name: name, avatar: null, identities: [{id: id + '-i', network: net, kind: 'person', label: name}], labels: [], unread, unread_mentions: 0, muted: false, low_priority: false, last: {text, timestamp: now - ago * min, outgoing: false}, language: '', peer_read_ts: 0, ...extra});
const group = (id, name, net, text, unread, ago, extra = {}) => ({...base(id, name, net, text, unread, ago, extra), identities: [{id: id + '-i', network: net, kind: 'group', label: name}]});
const LONG_NAME = 'Elena Park with a really long name that goes on and on', LONG_TEXT = 'Sounds good, and a long message that has to end before the time does';
const PEOPLE = [base('david', 'David Cooper', 'whatsapp', 'Can you send the invoice today?', 2, 9, {labels: ['Work']}), base('maya', 'Maya Lin', 'signal', 'Are we still on for Saturday?', 1, 24),
  base('priya', 'Priya Shah', 'telegram', 'Thanks, got it', 1, 180, {muted: true}), base('sam', 'Sam Ortiz', 'whatsapp', 'See you then', 0, 300),
  base('elena', LONG_NAME, 'line', LONG_TEXT, 0, 3000), base('mo', 'Mo Medium', 'telegram', 'Medium one', 1, 400, {medium_priority: true}),
  base('lou', 'Lou Low', 'signal', 'Low one', 0, 500, {low_priority: true})];
const GROUPS = [group('wt', 'Wizard team', 'whatsapp', 'Release notes are up', 3, 41), group('axm', 'AXM production', 'telegram', 'Samples shipped this morning', 1, 120, {unread_mentions: 1})];
const LABELS = ['Family', 'Work'];
const SKINS = {
  nebula: {scheme: 'dark', tokens: {canvas: 'transparent', base: '#0b0817', surface: 'color-mix(in srgb, #f3efff 6%, transparent)', 'surface-raised': 'color-mix(in srgb, #f3efff 10%, transparent)', text: '#f3efff', 'text-secondary': '#b9b0d8', 'text-muted': '#7d74a3', border: 'rgba(205,190,255,.24)', accent: '#b99bff', 'on-accent': '#0b0817', 'font-ui': 'Roboto, system-ui, sans-serif'}},
  light: {scheme: 'light', tokens: {canvas: 'transparent', base: '#f6f3ec', surface: 'color-mix(in srgb, #1d1b17 6%, transparent)', 'surface-raised': 'color-mix(in srgb, #1d1b17 10%, transparent)', text: '#1d1b17', 'text-secondary': '#4a463e', 'text-muted': '#7a7468', border: 'rgba(60,50,30,.18)', accent: '#6b4bd8', 'on-accent': '#fffdf8', 'font-ui': 'Roboto, system-ui, sans-serif'}},
};

async function open(browser, {w = 393, h = 776, shell = 'phone', skin = 'nebula', folded = false, on = true}) {
  const sw = {on};
  const mobile = w < 600;
  const ctx = await browser.newContext({viewport: {width: w, height: h}, deviceScaleFactor: 1, isMobile: mobile, hasTouch: mobile, colorScheme: SKINS[skin].scheme});
  await ctx.addInitScript(({skin}) => {
    if (window === top) return; // the stand-in Wizard page
    const noop = () => {};
    window.__bar = {tools: null, fn: null, calls: []};
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop},
      titlebar: {set: (tools, fn) => { window.__bar.tools = tools; window.__bar.fn = fn; window.__bar.calls.push(JSON.stringify(tools)); return Promise.resolve(true); }}};
    const mark = () => {
      const r = document.documentElement; if (!r) return false;
      r.dataset.wzHosted = ''; r.dataset.colorScheme = skin.scheme;
      for (const [k, v] of Object.entries(skin.tokens)) r.style.setProperty('--wz-' + k, v);
      return true;
    };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
  }, {skin: SKINS[skin]});
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const ownKey = '11'.repeat(32), identity = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
  const people = folded ? [...PEOPLE, base('zed', 'Zed Snoozed', 'signal', 'Later', 0, 900, {snoozed: true}), base('arc', 'Ari Archived', 'line', 'Old', 0, 990, {archived: true}), base('arc2', 'Bo Archived', 'line', 'Older', 0, 999, {archived: true})] : PEOPLE;
  await page.route('https://messenger.test/**', async route => {
    const url = new URL(route.request().url()), p = url.pathname.slice(1);
    const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
    if (p === 'wizard.html') return route.fulfill({status: 200, contentType: 'text/html', body: `<!doctype html><html data-shell="${shell}"><meta name="viewport" content="width=device-width,initial-scale=1"><body style="margin:0;background:${SKINS[skin].tokens.base}"><iframe id="app" src="/" style="display:block;border:0;width:${w}px;height:${h}px"></iframe></body></html>`});
    if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
    if (p === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: [{id: 'bottom-filter', name: 'Filter at the bottom', on: sw.on, default: false, issues: ['humanitylabs-org/wizard-messenger#646']}]})});
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity});
    if (p === 'api/contacts') return ok({contacts: []});
    if (p === 'api/invites') return ok({invites: []});
    if (p === 'api/dms') return ok({dms: []});
    if (p === 'api/unified/connectors') return ok({providers: ['whatsapp', 'signal', 'telegram', 'line'].map(n => ({network: n, label: n, supported: true, state: 'connected'}))});
    if (p === 'api/unified/people') return ok({people, seq: 5});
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
  await app.locator('.u-person', {hasText: 'Maya Lin'}).first().waitFor({timeout: 20000});
  await page.waitForTimeout(1200); // layout settles
  await frame().evaluate(() => document.fonts.ready);
  return {ctx, page, app, frame, errors, sw};
}

const look = r => r.frame().evaluate(() => {
  const seen = n => !!n && n.getClientRects().length > 0 && getComputedStyle(n).display !== 'none' && getComputedStyle(n).visibility !== 'hidden';
  const box = n => { const b = n.getBoundingClientRect(); return {l: Math.round(b.left * 10) / 10, r: Math.round(b.right * 10) / 10, t: Math.round(b.top * 10) / 10, b: Math.round(b.bottom * 10) / 10, w: Math.round(b.width * 10) / 10, h: Math.round(b.height * 10) / 10}; };
  const rows = [...document.querySelectorAll('.u-list .u-ml-row')].filter(seen).map(n => {
    const av = n.querySelector('.u-av-wrap'), net = n.querySelector('.u-net'), name = n.querySelector('strong'), msg = n.querySelector('.u-snippet'), time = n.querySelector('.u-when'), dot = n.querySelector('.u-ml-dot');
    return {name: name.textContent, row: box(n), av: box(av), net: net ? box(net) : null, initials: (n.querySelector('.u-avatar')?.textContent || '').trim(),
      nameCut: name.scrollWidth > name.clientWidth && getComputedStyle(name).textOverflow === 'ellipsis', msgCut: msg.scrollWidth > msg.clientWidth && getComputedStyle(msg).textOverflow === 'ellipsis',
      nameR: box(name).r, msgR: box(msg).r, timeL: time ? box(time).l : null, dot: dot ? dot.className.replace('u-ml-dot ', '') : '', dotL: dot ? box(dot).l : null,
      line: getComputedStyle(n, '::before').content !== 'none' ? Math.round(n.getBoundingClientRect().left + parseFloat(getComputedStyle(n, '::before').left)) : null};
  });
  const tabs = [...document.querySelectorAll('.u-ml-tab')].map(t => ({tab: t.dataset.tab, text: t.textContent, shown: seen(t), cut: t.scrollWidth > t.clientWidth + 1, on: t.classList.contains('on'), ...(seen(t) ? box(t) : {})}));
  const bar = document.querySelector('.u-ml-tabs'), btn = document.querySelector('.u-ml-new'), head = document.querySelector('.u-ml-head');
  return {mark: document.documentElement.hasAttribute('data-messages-list'), vw: innerWidth, vh: innerHeight, rows, tabs,
    head: head && seen(head) ? {...box(head), title: head.querySelector('.u-ml-name')?.textContent, count: head.querySelector('.u-ml-count:not([hidden])')?.textContent || '', buttons: [...head.querySelectorAll('button')].map(b => b.getAttribute('aria-label'))} : null,
    bar: bar && seen(bar) ? box(bar) : null, btn: btn && seen(btn) ? {...box(btn), radius: getComputedStyle(btn).borderRadius, bg: getComputedStyle(btn).backgroundColor, ink: getComputedStyle(btn).color, n: btn.dataset.wzKey} : null,
    fbar: seen(document.getElementById('u-fbar')), fab: seen(document.querySelector('.u-fab')), folds: [...document.querySelectorAll('.u-ml-fold')].filter(seen).map(f => f.textContent),
    page: getComputedStyle(document.getElementById('unified-inbox')).backgroundColor, list: document.querySelector('.u-list') ? getComputedStyle(document.querySelector('.u-list')).backgroundColor : null, view: document.getElementById('unified-inbox').dataset.view,
    pick: (() => { const p = document.querySelector('.u-ml-pick'); if (!p || !seen(p)) return null; const t = p.querySelector('.u-ml-tab-text'), c = p.querySelector('.u-ml-pick-chev'), m = p.querySelector('.u-ml-pick-ic');
      return {...box(p), text: t.textContent, textCut: t.scrollWidth > t.clientWidth, ellipsis: getComputedStyle(t).textOverflow, chev: c && seen(c) ? box(c) : null, mark: !!m && seen(m) && m.childElementCount > 0, on: p.classList.contains('on'), label: p.getAttribute('aria-label')}; })(),
    unreadN: document.querySelector('.u-ml-tab[data-tab=unread] .u-ml-tab-n:not([hidden])')?.textContent || '',
    tabStyle: (() => { const t = document.querySelector('.u-ml-tab'); if (!t) return null; const cs = getComputedStyle(t); return {h: t.getBoundingClientRect().height, radius: cs.borderRadius, font: cs.fontFamily + ' ' + cs.fontSize + ' ' + cs.fontWeight}; })(),
    tools: window.__bar.tools, nkeys: document.querySelectorAll('[data-wz-key="n"]').length, sheet: document.querySelector('#u-overlay .u-sheet h2')?.textContent || ''};
});
const shot = (r, name) => r.page.screenshot({path: path.join(out, name)});
const near = (a, b, d = 0.6) => Math.abs(a - b) <= d;


const menuInfo = r => r.frame().evaluate(() => {
  const p = document.querySelector('.u-fmenu'); if (!p) return null;
  const b = p.getBoundingClientRect(), pill = document.querySelector('.u-ml-pick, .u-ml-filter'), pb = pill.getBoundingClientRect(), bar = document.querySelector('.u-ml-tabs').getBoundingClientRect();
  const ptr = p.hasAttribute('data-ptr') ? b.left + parseFloat(getComputedStyle(p).getPropertyValue('--u-fm-ptr')) : null;
  return {heads: [...p.querySelectorAll('.u-fm-ht')].map(h => h.textContent), rows: [...p.querySelectorAll('.u-fm-row .u-fm-nm, .u-fm-add .u-fm-nm')].map(n => n.textContent),
    top: b.top, bottom: b.bottom, barTop: bar.top, ptr, pillMid: pb.left + pb.width / 2, last: [...p.querySelectorAll('.u-fm-row, .u-fm-add')].pop()?.textContent || '', scrolls: p.scrollHeight > p.clientHeight + 1 || p.querySelector('.u-fm-body').scrollHeight > p.querySelector('.u-fm-body').clientHeight + 1,
    expanded: pill.getAttribute('aria-expanded')};
});
const open646 = (b, o) => open(b, o);
(async () => {
  const browser = await chromium.launch({args: ['--no-sandbox']});
  try {
    // Off: issue 640's list exactly as today (four tabs, Filter at the top).
    for (const w of [393, 320]) {
      const r = await open646(browser, {w, on: false}), S = await look(r);
      await shot(r, `off-${w}.png`);
      assert.deepEqual(S.head.buttons, ['Search', 'Filter'], 'off: Search and Filter on top');
      assert.deepEqual(S.tabs.filter(t => t.shown).map(t => t.text), w === 393 ? ['All', 'Unread', 'Medium', 'Low'] : ['All', 'Unread', 'Low'], 'off ' + w + ': issue 640 tabs');
      assert.ok(!S.pick, 'off: no Filter tab'); assert.ok(near(S.bar.w, w === 393 ? 272 : 204), 'off: same bar width ' + JSON.stringify(S.bar));
      assert.deepEqual(r.errors, []); await r.ctx.close();
    }
    for (const skin of Object.keys(SKINS)) for (const w of [393, 320]) {
      const r = await open646(browser, {w, skin, h: w === 393 ? 852 : 700}), S = await look(r);
      await shot(r, `on-${skin}-${w}.png`);
      const tag = `${skin} ${w}:`;
      // 1. exactly All, Unread, Filter ▴ beside the new-message button, #640's styling, every label whole.
      assert.deepEqual(S.tabs.map(t => [t.text.replace(/\d+$/, ''), t.shown]), [['All', true], ['Unread', true], ['Filter', true]], tag + ' three tabs ' + JSON.stringify(S.tabs));
      assert.ok(S.tabs.every(t => !t.cut) && !S.pick.textCut && S.pick.chev && S.pick.chev.r <= S.pick.r, tag + ' every label whole, chevron in ' + JSON.stringify({tabs: S.tabs, pick: S.pick}));
      assert.equal(S.unreadN, '4', tag + ' Unread keeps its quiet count');
      assert.ok(near(S.bar.h, 36) && near(S.tabStyle.h, 36) && S.tabStyle.radius === '18px', tag + ' 36 px, same radius ' + JSON.stringify(S.tabStyle));
      assert.ok(near((S.bar.t + S.bar.b) / 2, (S.btn.t + S.btn.b) / 2, 1) && S.btn.l - S.bar.r >= 8 && S.bar.l >= 8, tag + ' beside the button ' + JSON.stringify({bar: S.bar, btn: S.btn}));
      assert.ok(S.tabs[0].on && !S.pick.on, tag + ' All on');
      // 4. top bar: Messages, the count, Search only.
      assert.equal(S.head.title, 'Messages'); assert.equal(S.head.count, '4');
      assert.deepEqual(S.head.buttons, ['Search'], tag + ' no Filter icon on top');
      assert.deepEqual(S.tools, {own: true}, tag + ' Wizard\'s header steps aside');
      // 2. Filter opens upward from the bar, pointer on the pill, never clipped off the top.
      await r.app.locator('.u-ml-pick').click(); await r.page.waitForTimeout(600);
      const M = await menuInfo(r);
      await shot(r, `filter-${skin}-${w}.png`);
      assert.ok(M && M.bottom <= M.barTop && M.top >= 0, tag + ' above the bar, inside the screen ' + JSON.stringify(M));
      assert.ok(M.ptr != null && Math.abs(M.ptr - M.pillMid) <= 1.5, tag + ' pointer on the Filter pill ' + JSON.stringify(M));
      assert.deepEqual(M.heads, ['Labels', 'Networks', 'Priority', 'Type'], tag + ' groups');
      for (const want of ['All chats', 'Family', 'Work', 'New label', 'LINE', 'Signal', 'Telegram', 'WhatsApp', 'Medium', 'Low', 'Direct', 'Groups', 'Settings and more']) assert.ok(M.rows.includes(want), tag + ' Filter has ' + want);
      assert.equal(M.last, 'Settings and more', tag + ' Settings and more last'); assert.equal(M.expanded, 'true');
      // 3. Medium: only Medium chats, the pill reads Medium ▴ selected; All clears it.
      await r.app.locator('.u-fmenu .u-fm-row', {hasText: 'Medium'}).first().click(); await r.page.waitForTimeout(500);
      let X = await look(r);
      assert.deepEqual(X.rows.map(x => x.name), ['Mo Medium'], tag + ' Medium chats');
      assert.ok(X.pick.on && X.pick.text === 'Medium' && X.pick.mark && !X.pick.textCut && X.pick.chev.r <= X.pick.r && !X.tabs[0].on, tag + ' pill reads Medium ▴ selected ' + JSON.stringify(X.pick));
      await shot(r, `medium-${skin}-${w}.png`);
      await r.app.locator('.u-ml-tab[data-tab=all]').click(); await r.page.waitForTimeout(400);
      X = await look(r); assert.equal(X.rows.length, 8, tag + ' All clears it'); assert.ok(!X.pick.on && X.pick.text === 'Filter' && !X.pick.mark);
      await r.ctx.close();
    }
    // Labels, networks, Low, closing, Settings and more, new message, a chat and back, live off.
    const r = await open646(browser, {});
    const names = async () => (await look(r)).rows.map(x => x.name);
    const pickFilter = async name => { await r.app.locator('.u-ml-pick').click(); await r.page.waitForTimeout(500); await r.app.locator('.u-fmenu .u-fm-row', {hasText: name}).first().click(); await r.page.waitForTimeout(500); };
    await pickFilter('Work'); assert.deepEqual(await names(), ['David Cooper'], 'a label');
    let X = await look(r); assert.ok(X.pick.on && X.pick.text === 'Work' && X.pick.mark, 'pill reads Work ' + JSON.stringify(X.pick));
    await pickFilter('WhatsApp'); X = await look(r); assert.deepEqual(X.rows.map(x => x.name).sort(), ['David Cooper', 'Sam Ortiz', 'Wizard team'], 'a network ' + JSON.stringify(X.rows.map(x => x.name)));
    assert.ok(X.pick.on && X.pick.text === 'WhatsApp' && X.pick.mark, 'pill reads WhatsApp');
    await pickFilter('Low'); assert.deepEqual(await names(), ['Lou Low'], 'Low from Filter');
    await r.app.locator('.u-ml-tab[data-tab=unread]').click(); await r.page.waitForTimeout(400);
    assert.deepEqual(await names(), ['David Cooper', 'Maya Lin', 'Wizard team', 'AXM production', 'Priya Shah'], 'Unread tab');
    X = await look(r); assert.ok(X.tabs[1].on && !X.pick.on, 'Unread on, Filter off');
    await r.app.locator('.u-ml-tab[data-tab=all]').click(); await r.page.waitForTimeout(400);
    // Closing: Filter again, an outside tap, Back.
    const isOpen = () => r.frame().evaluate(() => !!document.querySelector('.u-fmenu'));
    await r.app.locator('.u-ml-pick').click(); await r.page.waitForTimeout(500); assert.ok(await isOpen());
    await r.app.locator('.u-ml-pick').click(); await r.page.waitForTimeout(500); assert.ok(!(await isOpen()), 'Filter again closes it');
    await r.app.locator('.u-ml-pick').click(); await r.page.waitForTimeout(500);
    await r.page.mouse.click(30, 30); await r.page.waitForTimeout(500); assert.ok(!(await isOpen()), 'an outside tap closes it');
    await r.app.locator('.u-ml-pick').click(); await r.page.waitForTimeout(500);
    const backed = await r.frame().evaluate(() => window.MessengerUnified?.back?.()); await r.page.waitForTimeout(500);
    assert.ok(backed !== false && !(await isOpen()), 'Back closes it');
    assert.equal((await look(r)).rows.length, 8, 'closing keeps All');
    await r.app.locator('.u-ml-pick').click(); await r.page.waitForTimeout(500);
    await r.app.locator('.u-fm-more').click(); await r.page.waitForTimeout(500);
    const items = await r.app.locator('.u-inbox-menu .u-act').allTextContents();
    assert.ok(items[0] === 'Settings' && items.includes('My QR codes'), 'Settings and more: today\'s ⋯ options ' + JSON.stringify(items));
    await r.page.keyboard.press('Escape'); await r.page.waitForTimeout(700);
    await r.app.locator('.u-ml-new').click(); await r.page.waitForTimeout(700);
    assert.equal((await look(r)).sheet, 'New chat', 'the button opens the new chat sheet');
    await r.page.keyboard.press('Escape'); await r.page.waitForTimeout(700);
    // The n key (Wizard's shell routes it to the control that carries it): still the new-message button, once.
    assert.equal((await look(r)).nkeys, 1, 'one n key');
    assert.ok(await r.frame().evaluate(() => document.querySelector('[data-wz-key="n"]')?.classList.contains('u-ml-new')), 'n is the new-message button');
    await r.app.locator('.u-ml-row', {hasText: 'Maya Lin'}).click(); await r.page.waitForTimeout(900);
    assert.equal((await look(r)).tools, null, 'an open chat gives Wizard its header back');
    await r.frame().evaluate(() => window.MessengerUnified?.back?.()); await r.page.waitForTimeout(900);
    assert.deepEqual((await look(r)).tools, {own: true}, 'back on the list: the own top bar again');
    // The switch turned off on the box: issue 640's four tabs come back without a reload.
    r.sw.on = false; await r.page.waitForTimeout(6500);
    X = await look(r); assert.deepEqual(X.tabs.map(t => t.text), ['All', 'Unread', 'Medium', 'Low'], 'live off ' + JSON.stringify(X.tabs)); assert.deepEqual(X.head.buttons, ['Search', 'Filter']);
    assert.deepEqual(r.errors, [], 'no page errors'); await r.ctx.close();
    // Folded rows stay.
    const fo = await open646(browser, {folded: true}), FO = await look(fo);
    assert.deepEqual(FO.folds, ['Snoozed1', 'Archived2'], 'folded rows ' + JSON.stringify(FO.folds)); await fo.ctx.close();
    // Desktop (1280 px) and a wide window: untouched.
    for (const [shell, w] of [['desktop', 1280], ['desktop', 393], ['phone', 800]]) {
      const x = await open646(browser, {w, h: 844, shell}), S = await look(x);
      assert.ok(!S.mark && !S.head && !S.bar && !S.pick && !S.rows.length, `${shell} ${w}: untouched`);
      if (w === 1280) await shot(x, 'desktop-1280.png');
      await x.ctx.close();
    }
    console.log('bottom filter: all checks passed; shots in', out);
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
