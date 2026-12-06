// Issue 655 (app switch messages-phone-list, off by default): the finished phone Messages list. With it on: 48 px faces in
// 60 px rows (face x 20-68, text and dividers from x 80), no row marks, the top bar reads Messages with Search and a 40 px
// New message icon (no count, no floating button), and one centred 272 x 36 All · Unread N · Filter ▴ bar (68 · 68 · 136
// at 393 px) whose Unread always carries the live number (0 too), the same number Wizard's phone-bar badge gets. With it
// off the list is today's (issues 640, 646). Desktop untouched.
// Synthetic API only, no container: PLAYWRIGHT_MODULE=... node tests/messages_phone_list_browser.cjs [outdir]
// SHOTS_ONLY=1 writes the 412 px pitch shots (off.png, on.png) and stops.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'messages-phone-list-shots');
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
  // A wide fallback font (a box or phone without Roboto): every label must still be whole at 320 px.
  wide: {scheme: 'light', tokens: {canvas: 'transparent', base: '#f6f3ec', surface: 'color-mix(in srgb, #1d1b17 6%, transparent)', 'surface-raised': 'color-mix(in srgb, #1d1b17 10%, transparent)', text: '#1d1b17', 'text-secondary': '#4a463e', 'text-muted': '#7a7468', border: 'rgba(60,50,30,.18)', accent: '#6b4bd8', 'on-accent': '#fffdf8', 'font-ui': '"DejaVu Sans", Verdana, sans-serif'}},
};

async function open(browser, {w = 393, h = 776, shell = 'phone', skin = 'nebula', folded = false, on = true, unread = null}) {
  const mobile = w < 600;
  const ctx = await browser.newContext({viewport: {width: w, height: h}, deviceScaleFactor: 1, isMobile: mobile, hasTouch: mobile, colorScheme: SKINS[skin].scheme});
  await ctx.addInitScript(({skin}) => {
    if (window === top) return; // the stand-in Wizard page
    const noop = () => {};
    window.__bar = {tools: null, fn: null, calls: []};
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: n => { window.__badge = n; return Promise.resolve(true); }},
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
  let people = folded ? [...PEOPLE, base('zed', 'Zed Snoozed', 'signal', 'Later', 0, 900, {snoozed: true}), base('arc', 'Ari Archived', 'line', 'Old', 0, 990, {archived: true}), base('arc2', 'Bo Archived', 'line', 'Older', 0, 999, {archived: true})] : PEOPLE;
  let groups = GROUPS;
  if (unread === 0) { people = people.map(p => ({...p, unread: 0, unread_mentions: 0})); groups = GROUPS.map(p => ({...p, unread: 0, unread_mentions: 0})); }
  if (unread === 12) people = [...people, ...Array.from({length: 8}, (_, i) => base('x' + i, 'Extra ' + i, 'signal', 'Hello ' + i, 1, 600 + i))];
  await page.route('https://messenger.test/**', async route => {
    const url = new URL(route.request().url()), p = url.pathname.slice(1);
    const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
    if (p === 'wizard.html') return route.fulfill({status: 200, contentType: 'text/html', body: `<!doctype html><html data-shell="${shell}"><meta name="viewport" content="width=device-width,initial-scale=1"><body style="margin:0;background:${SKINS[skin].tokens.base}"><iframe id="app" src="/" style="display:block;border:0;width:${w}px;height:${h}px"></iframe></body></html>`});
    if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
    if (p === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: [{id: 'messages-phone-list', name: 'Finished Messages list on the phone', description: '', on, default: false, issues: ['humanitylabs-org/wizard-messenger#655'], tried: false, vote: null}]})});
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity});
    if (p === 'api/contacts') return ok({contacts: []});
    if (p === 'api/invites') return ok({invites: []});
    if (p === 'api/dms') return ok({dms: []});
    if (p === 'api/unified/connectors') return ok({providers: ['whatsapp', 'signal', 'telegram', 'line'].map(n => ({network: n, label: n, supported: true, state: 'connected'}))});
    if (p === 'api/unified/people') return ok({people, seq: 5});
    if (p === 'api/unified/groups') return ok({groups, seq: 5});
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
  return {ctx, page, app, frame, errors};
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
    compose: (() => { const c = document.querySelector('.u-ml-compose'); return c && seen(c) ? {...box(c), label: c.getAttribute('aria-label'), n: c.dataset.wzKey} : null; })(),
    dots: document.querySelectorAll('.u-ml-dot').length, badge: window.__badge, unreadLabel: document.querySelector('.u-ml-tab[data-tab=unread]')?.getAttribute('aria-label') || '',
    tidy: document.documentElement.hasAttribute('data-ml-tidy'),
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

(async () => {
  const browser = await chromium.launch({args: ['--no-sandbox']});
  try {
    if (process.env.SHOTS_ONLY) {
      for (const on of [false, true]) { const r = await open(browser, {w: 412, h: 860, on}); await shot(r, on ? 'on.png' : 'off.png'); await r.ctx.close(); }
      console.log('shots in', out); return;
    }
    for (const skin of Object.keys(SKINS)) for (const w of [393, 320]) {
      const r = await open(browser, {w, skin, h: 852}), S = await look(r), tag = `${skin} ${w}:`;
      await shot(r, `on-${skin}-${w}.png`);
      assert.ok(S.tidy && S.mark, tag + ' switch on');
      // 1. 48 px faces in 60 px rows; face x 20-68; name, preview and divider from x 80; the 18 px network badge lower right.
      for (const x of S.rows) {
        assert.ok(near(x.row.h, 60) && near(x.av.w, 48) && near(x.av.h, 48) && near(x.av.l, 20) && near(x.av.r, 68), tag + ' face ' + JSON.stringify(x));
        assert.ok(near(x.av.t - x.row.t, 6) && near(x.row.b - x.av.b, 6), tag + ' face centred in the row ' + JSON.stringify(x));
        if (x.net) { assert.ok(near(x.net.w, 18) && x.net.l > x.av.l + 24 && x.net.t > x.av.t + 24, tag + ' network badge lower right, off the face centre ' + JSON.stringify(x)); }
        if (x.line != null) assert.ok(near(x.line, 80, 1), tag + ' divider from x 80 ' + JSON.stringify(x));
      }
      const geo = await r.frame().evaluate(() => [...document.querySelectorAll('.u-ml-row')].slice(0, 3).map(n => [n.querySelector('strong').getBoundingClientRect().left, n.querySelector('.u-snippet').getBoundingClientRect().left]));
      assert.ok(geo.every(([a, b]) => near(a, 80) && near(b, 80)), tag + ' text from x 80 ' + JSON.stringify(geo));
      // 2. no row marks drawn.
      assert.equal(S.dots, 0, tag + ' no row marks');
      // 3. top bar: Messages, no count, Search, a 40 px New message icon at the right; no floating button.
      assert.equal(S.head.title, 'Messages'); assert.equal(S.head.count, '', tag + ' no count by the title');
      assert.deepEqual(S.head.buttons, ['Search', 'New message'], tag + ' Search and New message');
      assert.ok(S.compose && near(S.compose.w, 40) && near(S.compose.h, 40) && S.compose.r <= w && w - S.compose.r <= 12 && S.compose.n === 'n', tag + ' small New message at the top right ' + JSON.stringify(S.compose));
      assert.equal(S.btn, null, tag + ' no floating New message button'); assert.equal(S.nkeys, 1, tag + ' one n key');
      // 4. one centred 272 x 36 bar: All 68, Unread 68, Filter 136; Unread 4 is plain text beside Unread.
      assert.ok(near(S.bar.w, 272) && near(S.bar.h, 36) && Math.abs(S.bar.l - (w - S.bar.r)) <= 1, tag + ' centred 272 x 36 ' + JSON.stringify(S.bar));
      assert.deepEqual(S.tabs.map(t => t.text), ['All', 'Unread4', 'Filter'], tag + ' labels');
      assert.ok(near(S.tabs[0].w, 68) && near(S.tabs[1].w, 68) && near(S.tabs[2].w, 136), tag + ' 68 · 68 · 136 ' + JSON.stringify(S.tabs));
      assert.ok(S.tabs.every(t => !t.cut) && !S.pick.textCut, tag + ' labels whole');
      assert.equal(S.unreadLabel, 'Unread, 4 chats', tag + ' tab and number read together');
      assert.ok(S.bar.b <= S.vh - 16, tag + ' clear of the bottom ' + JSON.stringify(S.bar));
      // 6. Wizard's phone-bar badge gets the same number.
      assert.equal(S.badge, 4, tag + ' badge matches Unread');
      // 5. Filter still opens upward from the bar with Priority and Settings and more.
      await r.app.locator('.u-ml-pick').click(); await r.page.waitForTimeout(600);
      const M = await menuInfo(r);
      assert.ok(M && M.bottom <= M.barTop && M.top >= 0, tag + ' Filter list above the bar ' + JSON.stringify(M));
      assert.deepEqual(M.heads, ['Labels', 'Networks', 'Priority', 'Type'], tag + ' groups');
      assert.equal(M.last, 'Settings and more', tag + ' Settings and more last');
      await shot(r, `filter-${skin}-${w}.png`);
      await r.app.locator('.u-fmenu .u-fm-row', {hasText: 'Medium'}).first().click(); await r.page.waitForTimeout(500);
      const X = await look(r); assert.deepEqual(X.rows.map(x => x.name), ['Mo Medium'], tag + ' Medium from Filter');
      assert.ok(X.pick.on && X.pick.text === 'Medium', tag + ' Filter named Medium');
      assert.deepEqual(r.errors, [], tag + ' no page errors');
      await r.ctx.close();
    }
    // Unread 0 and a two-digit count fit; the badge follows.
    for (const [unread, want] of [[0, '0'], [12, '12']]) for (const w of [393, 320]) {
      const r = await open(browser, {w, h: 852, unread}), S = await look(r), tag = `unread ${unread} ${w}:`;
      assert.equal(S.unreadN, want, tag + ' number beside Unread');
      assert.ok(S.tabs.every(t => !t.cut) && near(S.bar.w, 272) && Math.abs(S.bar.l - (w - S.bar.r)) <= 1, tag + ' fits ' + JSON.stringify(S.tabs));
      assert.equal(S.badge ?? 0, unread, tag + ' badge'); assert.equal(S.unreadLabel, `Unread, ${unread} chats`);
      if (w === 393) await shot(r, `unread-${unread}.png`);
      await r.ctx.close();
    }
    // New message icon opens the New chat sheet.
    const r = await open(browser, {});
    await r.app.locator('.u-ml-compose').click(); await r.page.waitForTimeout(700);
    assert.equal((await look(r)).sheet, 'New chat', 'the icon opens New chat');
    await r.ctx.close();
    // Switch off: today's list (issues 640, 646), mark gone.
    for (const w of [393, 320]) {
      const r = await open(browser, {w, h: 852, on: false}), S = await look(r), tag = `off ${w}:`;
      await shot(r, `off-${w}.png`);
      assert.ok(!S.tidy && S.mark, tag + ' no mark');
      assert.equal(S.head.count, '4'); assert.deepEqual(S.head.buttons, ['Search']); assert.ok(S.btn && S.btn.n === 'n' && !S.compose, tag + ' floating button stays');
      assert.ok(S.dots > 0, tag + ' marks stay'); assert.ok(S.rows.every(x => near(x.av.w, 38)), tag + ' 38 px faces');
      await r.ctx.close();
    }
    // Desktop: untouched.
    const d = await open(browser, {w: 1280, h: 844, shell: 'desktop'}), D = await look(d);
    assert.ok(!D.mark && !D.head && !D.bar && !D.compose && !D.rows.length, 'desktop untouched'); await d.ctx.close();
    console.log('messages phone list: all checks passed; shots in', out);
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
