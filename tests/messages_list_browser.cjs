// Issue 640 (app switch messages-list, off by default): on a phone the Messages list takes AI chats' look (wizard-ux
// issue 2483). With the switch on, at phone width:
//  1. AI chats' rows: 60 px, a 38 px picture 20 px from the left edge, the name above the message line, the time then
//     the dot at the right, hairlines that start at the text; a long name or message ends in an ellipsis before the time;
//  2. the chat's picture or its initials, the network's badge at the lower right, clear of the face's centre;
//  3. amber dot = needs you (a one-to-one chat, or a group that mentions you), green = new, nothing once read;
//  4. one top bar: Messages, a plain grey count, Search and Filter; Wizard's header is asked to step aside
//     (WizardApp.titlebar.set({own: true})) and comes back in an open chat;
//  5. All · Unread · Medium · Low: one 272 x 36 px bar of four 68 px tabs, 27 px from the left edge and 26 px from the
//     round 52 px new-message button at 393 px wide, no label cut, in two skins; at 320 px All · Unread · Low;
//  6. the button opens the new chat sheet and carries the n key;
//  7. Snoozed and Archived fold at the bottom of All, each hidden at zero;
//  8. one page colour; 10. every filter of issue 547 (labels, networks, priority, type) and Settings under Filter.
// Off (and on the desktop shell or a wide window) nothing changes, and turning it off live brings today's list back.
// Synthetic API only, no container: PLAYWRIGHT_MODULE=... node tests/messages_list_browser.cjs [outdir]
// SHOTS=1 also writes the 412 px pitch shots (before.png = off, after.png = on).
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'messages-list-shots');
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const SWITCH = 'messages-list';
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

async function open(browser, {w = 393, h = 776, shell = 'phone', on = true, skin = 'nebula', folded = false}) {
  const mobile = w < 600, state = {on};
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
    if (p === 'api/view/switches') {
      if (route.request().method() === 'POST') { const b = JSON.parse(route.request().postData() || '{}'); if (b.id === SWITCH && 'on' in b) state.on = b.on; }
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: [
        {id: SWITCH, name: 'Messages list like AI chats', description: '', on: state.on, default: false, issues: ['humanitylabs-org/wizard-messenger#640'], tried: false, vote: null}]})});
    }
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
  await page.waitForTimeout(1200); // the box's switch answer and a repaint
  await frame().evaluate(() => document.fonts.ready);
  return {ctx, page, app, frame, errors, state};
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
    tools: window.__bar.tools, nkeys: document.querySelectorAll('[data-wz-key="n"]').length, sheet: document.querySelector('#u-overlay .u-sheet h2')?.textContent || ''};
});
const shot = (r, name) => r.page.screenshot({path: path.join(out, name)});
const near = (a, b, d = 0.6) => Math.abs(a - b) <= d;

(async () => {
  const browser = await chromium.launch({args: ['--no-sandbox']});
  try {
    if (process.env.SHOTS) {
      for (const [on, name] of [[false, 'before.png'], [true, 'after.png']]) { const r = await open(browser, {w: 412, h: 776, on}); await shot(r, name); await r.ctx.close(); }
    }
    // Off: today's list (issue 547's one bar, Wizard's header with Search and ⋯), untouched.
    const off = await open(browser, {on: false});
    const O = await look(off);
    assert.ok(!O.mark && O.fbar && !O.head && !O.bar && !O.btn && !O.rows.length, 'off: today\'s list ' + JSON.stringify({mark: O.mark, fbar: O.fbar}));
    assert.deepEqual(O.tools?.map?.(t => t.id), ['search', 'more'], 'off: Wizard\'s header keeps Search and ⋯ ' + JSON.stringify(O.tools));
    await shot(off, 'off.png'); assert.deepEqual(off.errors, [], 'off: no page errors'); await off.ctx.close();

    for (const skin of Object.keys(SKINS)) {
      const r = await open(browser, {skin}), S = await look(r);
      await shot(r, `on-${skin}-393.png`);
      // 4. one top bar, Wizard's header asked to step aside
      assert.ok(S.mark && S.head && S.head.t === 0, skin + ': the top bar at the top ' + JSON.stringify(S.head));
      assert.equal(S.head.title, 'Messages'); assert.equal(S.head.count, '4', skin + ': unread chats that ping ' + JSON.stringify(S.head));
      assert.deepEqual(S.head.buttons, ['Search', 'Filter'], skin + ': Search and Filter');
      assert.deepEqual(S.tools, {own: true}, skin + ': Wizard\'s header steps aside ' + JSON.stringify(S.tools));
      // 1. rows
      const first = S.rows[0];
      for (const x of S.rows) assert.ok(near(x.row.h, 60) && near(x.av.w, 38) && near(x.av.h, 38) && near(x.av.l, 20), skin + ': 60 px row, 38 px picture 20 px from the edge ' + JSON.stringify(x));
      for (const x of S.rows.slice(1)) assert.ok(near(x.line, x.av.r + 12, 1), skin + ': the hairline starts at the text ' + JSON.stringify(x));
      // 2. initials, badge clear of the face's centre
      assert.equal(first.initials, 'DC');
      for (const x of S.rows) { const cx = (x.av.l + x.av.r) / 2, cy = (x.av.t + x.av.b) / 2; assert.ok(x.net && (x.net.l > cx || x.net.t > cy) && x.net.r > x.av.r - 4 && x.net.b > x.av.b - 4, skin + ': badge at the lower right ' + JSON.stringify(x)); }
      // 3. dots
      const dot = n => S.rows.find(x => x.name === n).dot;
      assert.deepEqual(['David Cooper', 'Maya Lin', 'Wizard team', 'AXM production', 'Priya Shah', 'Sam Ortiz', 'Mo Medium'].map(dot), ['needs', 'needs', 'new', 'needs', 'new', '', 'new'], skin + ': amber needs you, green new, none read');
      // 9. ellipsis before the time
      const long = S.rows.find(x => x.name.startsWith('Elena'));
      assert.ok(long.nameCut && long.msgCut && long.nameR <= long.timeL, skin + ': long name and message end in an ellipsis before the time ' + JSON.stringify(long));
      // 5. tabs
      assert.ok(S.bar && near(S.bar.w, 272) && near(S.bar.h, 36) && near(S.bar.l, 27) && near(S.btn.l - S.bar.r, 26), skin + ': 272 x 36 bar, 27 px / 26 px ' + JSON.stringify({bar: S.bar, btn: S.btn}));
      assert.deepEqual(S.tabs.map(t => [t.text, t.shown, t.cut, t.w]), [['All', true, false, 68], ['Unread', true, false, 68], ['Medium', true, false, 68], ['Low', true, false, 68]], skin + ': four whole 68 px tabs');
      assert.ok(near((S.bar.t + S.bar.b) / 2, (S.btn.t + S.btn.b) / 2, 1) && near(S.vh - S.btn.b, 16) && near(S.vw - S.btn.r, 16), skin + ': on the button\'s row, 16 px from the corner');
      // 6. the button
      assert.ok(near(S.btn.w, 52) && S.btn.radius === '50%' && S.btn.n === 'n' && S.nkeys === 1, skin + ': round 52 px button with the n key ' + JSON.stringify(S.btn));
      assert.ok(!S.fbar && !S.fab, skin + ': no issue 547 bar or old + under it');
      // 8. one page colour
      assert.ok(S.page !== 'rgba(0, 0, 0, 0)' && S.list === 'rgba(0, 0, 0, 0)', skin + ': one page colour ' + JSON.stringify({page: S.page, list: S.list}));
      // 7. nothing snoozed or archived: no folded rows
      assert.deepEqual(S.folds, [], skin + ': Snoozed and Archived hidden at zero');
      assert.deepEqual(r.errors, [], skin + ': no page errors'); await r.ctx.close();
    }
    // 5 at 320 px: All, Unread, Low.
    for (const skin of Object.keys(SKINS)) {
      const r = await open(browser, {w: 320, skin}), S = await look(r); await shot(r, `on-${skin}-320.png`);
      assert.deepEqual(S.tabs.filter(t => t.shown).map(t => [t.text, t.cut]), [['All', false], ['Unread', false], ['Low', false]], skin + ' 320: three whole tabs ' + JSON.stringify(S.tabs));
      assert.ok(S.bar.l >= 8 && S.btn.l - S.bar.r >= 8, skin + ' 320: clear of the edge and the button ' + JSON.stringify({bar: S.bar, btn: S.btn}));
      // Medium stays reachable from Filter, and lights Filter while chosen.
      await r.app.locator('.u-ml-filter').click(); await r.page.waitForTimeout(500);
      await r.app.locator('.u-fmenu .u-fm-row', {hasText: 'Medium'}).first().click(); await r.page.waitForTimeout(500);
      const M = await look(r);
      assert.deepEqual(M.rows.map(x => x.name), ['Mo Medium'], skin + ' 320: Medium from Filter');
      assert.ok(await r.app.locator('.u-ml-filter.on').count() === 1, skin + ' 320: Filter lit while Medium is on');
      await r.ctx.close();
    }
    // Tabs, Filter (10), Settings and more, new message (6), a chat and back (4), live off.
    const r = await open(browser, {});
    const names = async () => (await look(r)).rows.map(x => x.name);
    const tab = async t => { await r.app.locator(`.u-ml-tab[data-tab=${t}]`).click(); await r.page.waitForTimeout(400); };
    await tab('unread'); assert.deepEqual(await names(), ['David Cooper', 'Maya Lin', 'Wizard team', 'AXM production', 'Priya Shah'], 'Unread tab');
    await tab('medium'); assert.deepEqual(await names(), ['Mo Medium'], 'Medium tab');
    await tab('low'); assert.deepEqual(await names(), ['Lou Low'], 'Low tab');
    await tab('all'); assert.equal((await names()).length, 8, 'All tab');
    await r.app.locator('.u-ml-filter').click(); await r.page.waitForTimeout(500);
    const menu = await r.frame().evaluate(() => { const p = document.querySelector('.u-fmenu'); return {heads: [...p.querySelectorAll('.u-fm-ht')].map(h => h.textContent), rows: [...p.querySelectorAll('.u-fm-row .u-fm-nm, .u-fm-add .u-fm-nm')].map(n => n.textContent), top: Math.round(p.getBoundingClientRect().top)}; });
    assert.deepEqual(menu.heads, ['Labels', 'Networks', 'Priority', 'Type'], 'Filter: every group of issue 547 ' + JSON.stringify(menu));
    for (const want of ['All chats', 'Family', 'Work', 'New label', 'LINE', 'Signal', 'Telegram', 'WhatsApp', 'Medium', 'Low', 'Direct', 'Groups', 'Settings and more']) assert.ok(menu.rows.includes(want), 'Filter has ' + want + ' ' + JSON.stringify(menu.rows));
    assert.ok(menu.top < 80, 'Filter hangs under the top bar ' + menu.top);
    await shot(r, 'filter.png');
    await r.app.locator('.u-fmenu .u-fm-row', {hasText: 'Work'}).first().click(); await r.page.waitForTimeout(500);
    assert.deepEqual(await names(), ['David Cooper'], 'a label from Filter');
    assert.ok((await look(r)).tabs.every(t => !t.on) && await r.app.locator('.u-ml-filter.on').count() === 1, 'a label lights Filter, no tab on');
    await tab('all');
    await r.app.locator('.u-ml-filter').click(); await r.page.waitForTimeout(500);
    await r.app.locator('.u-fm-more').click(); await r.page.waitForTimeout(500);
    const items = await r.app.locator('.u-inbox-menu .u-act').allTextContents();
    assert.ok(items[0] === 'Settings' && items.includes('My QR codes') && !items.includes('New chat'), 'Settings and more: today\'s ⋯ options ' + JSON.stringify(items));
    await r.page.keyboard.press('Escape'); await r.page.waitForTimeout(700);
    await r.app.locator('.u-ml-new').click(); await r.page.waitForTimeout(700);
    assert.equal((await look(r)).sheet, 'New chat', 'the button opens the new chat sheet');
    await shot(r, 'new-chat.png');
    await r.page.keyboard.press('Escape'); await r.page.waitForTimeout(700);
    await r.app.locator('.u-ml-row', {hasText: 'Maya Lin'}).click(); await r.page.waitForTimeout(900);
    assert.equal((await look(r)).tools, null, 'an open chat gives Wizard its header back');
    await r.frame().evaluate(() => window.MessengerUnified?.back?.() || document.querySelector('.u-thread-head .icon-button')?.click()); await r.page.waitForTimeout(900);
    assert.deepEqual((await look(r)).tools, {own: true}, 'back on the list: the own top bar again');
    // Live off (the Tracker's Try it): today's list and header come back without a reload.
    await r.frame().evaluate(() => fetch('api/view/switches', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({id: 'messages-list', on: false})}));
    await r.page.waitForTimeout(6500);
    const F = await look(r);
    assert.ok(!F.mark && F.fbar && !F.head && !F.bar, 'live off: today\'s list ' + JSON.stringify({mark: F.mark, fbar: F.fbar, view: F.view, sheet: F.sheet}));
    assert.deepEqual(F.tools?.map?.(t => t.id), ['search', 'more'], 'live off: Wizard\'s header and its buttons back');
    assert.deepEqual(r.errors, [], 'no page errors'); await r.ctx.close();
    // 7. Snoozed and Archived fold under All when there are some.
    const fo = await open(browser, {folded: true}), FO = await look(fo);
    assert.deepEqual(FO.folds, ['Snoozed1', 'Archived2'], 'folded rows with their counts ' + JSON.stringify(FO.folds));
    assert.ok(!FO.rows.some(x => /Snoozed|Archived/.test(x.name)), 'folded chats leave the card');
    await fo.app.locator('.u-ml-fold[data-fold=archived]').click(); await fo.page.waitForTimeout(400);
    assert.ok((await look(fo)).rows.some(x => x.name === 'Bo Archived'), 'a tap unfolds Archived');
    await shot(fo, 'folded.png'); await fo.ctx.close();
    // Phone only: the desktop shell and a wide window are untouched.
    for (const [shell, w] of [['desktop', 393], ['phone', 800]]) {
      const x = await open(browser, {w, h: 844, shell}), S = await look(x);
      assert.ok(!S.mark && !S.head && !S.bar && !S.rows.length, `${shell} ${w}: untouched`); await x.ctx.close();
    }
    console.log('messages list: all checks passed; shots in', out);
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
