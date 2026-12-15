// Issue 574 (bug, no switch; James, 3 Dec 2026: "the same as the app switcher in WizardOS"): on a phone, the Messages list's
// Filter ▴ opens the phone bar's app menu panel (wizard-ux core/phone-sections.css .ap-scrim / .ap-panel, as AI chats'
// menu draws it with wizard/slot-menus + wizard/menu-pointer): at the right right above the bar, 18 px corners, the
// skin's hairline, opaque, the same shadow and rise, a pointer to the Filter pill; 44 px rows with a 24 px icon tile and
// a 14 px name, quiet heads (Labels, Networks, Priority, Type), the count at the row's end, the shown row in the accent
// with a check, New label as an accent row. All chats is the first row; Unread stays on the bar. With 2 labels and 6
// networks on a 390×844 phone every label and network shows without scrolling. Tap outside or Back closes it; a tap
// paints the choice in the same frame; exactly one filter at a time.
// Issue 587 (same menu): three ways back to every chat after picking a label: tap it again, tap All chats, tap the
// bar's All pill while the menu is open.
// Synthetic API only, no container: PLAYWRIGHT_MODULE=... node tests/filter_sheet_browser.cjs [outdir]
// SHELL_DIR=<wizard-ux>/web also compares the menu with the real app menu panel's CSS, side by side (side-<skin>.png).
// SHOTS_ONLY=1 writes the 412 px pitch shots (sheet-<skin>.png) and stops; STATIC_DIR=<main>/static for before shots.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'filter-sheet-shots');
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const now = Date.now(), min = 60e3;
const base = (id, name, net, text, unread, ago, extra = {}) => ({id, display_name: name, avatar: null, identities: [{id: id + '-i', network: net, kind: 'person', label: name}], labels: [], unread, muted: false, low_priority: false, last: {text, timestamp: now - ago * min, outgoing: false}, language: '', peer_read_ts: 0, ...extra});
const NETS = ['whatsapp', 'signal', 'telegram', 'line', 'slack', 'instagram'];
const PEOPLE = [base('ana', 'Ana Silva', 'whatsapp', 'Dinner tonight?', 2, 1, {labels: ['Family']}), base('ben', 'Ben Okafor', 'signal', 'Photos from Saturday', 0, 12, {labels: ['WizardOS']}),
  base('chloe', 'Chloe Martin', 'telegram', 'Haha yes', 1, 45), base('dan', 'Dan Wu', 'line', 'See you tomorrow', 0, 120, {labels: ['Family']}),
  base('eve', 'Eve Adams', 'slack', 'Standup moved', 1, 200, {labels: ['WizardOS']}), base('finn', 'Finn Berg', 'slack', 'Deploy is green', 0, 300),
  base('gia', 'Gia Rossi', 'instagram', 'Nice photo', 0, 400), base('hal', 'Hal Moore', 'signal', 'On my way', 0, 500, {low_priority: true, unread: 2})];
const GROUPS = [{...base('g-team', 'Team lunch', 'telegram', 'Pizza?', 1, 30), identities: [{id: 'g-team-i', network: 'telegram', kind: 'group', label: 'Team lunch'}]}];
const LABELS = ['WizardOS', 'Family'];
// Two Wizard skins as their apps get them (wizard-ux core/appearance-host.js tokens).
const SKINS = {
  nebula: {scheme: 'dark', tokens: {canvas: 'transparent', base: '#0b0817', surface: 'color-mix(in srgb, #f3efff 6%, transparent)', 'surface-raised': 'color-mix(in srgb, #f3efff 10%, transparent)', text: '#f3efff', 'text-secondary': '#b9b0d8', 'text-muted': '#7d74a3', border: 'rgba(205,190,255,.24)', accent: '#b99bff', 'on-accent': '#0b0817', 'font-ui': 'Roboto, system-ui, sans-serif'}},
  light: {scheme: 'light', tokens: {canvas: 'transparent', base: '#f6f3ec', surface: 'color-mix(in srgb, #1d1b17 6%, transparent)', 'surface-raised': 'color-mix(in srgb, #1d1b17 10%, transparent)', text: '#1d1b17', 'text-secondary': '#4a463e', 'text-muted': '#7a7468', border: 'rgba(60,50,30,.18)', accent: '#6b4bd8', 'on-accent': '#fffdf8', 'font-ui': 'Roboto, system-ui, sans-serif'}},
};

async function open(browser, {w = 390, h = 844, skin = 'nebula'}) {
  const ctx = await browser.newContext({viewport: {width: w, height: h}, deviceScaleFactor: 1, isMobile: true, hasTouch: true, colorScheme: SKINS[skin].scheme});
  await ctx.addInitScript(({skin}) => {
    if (window === top) return; // the stand-in Wizard page
    const noop = () => {};
    window.__bar = {tools: null, fn: null};
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop},
      titlebar: {set: (tools, fn) => { window.__bar.tools = tools; window.__bar.fn = fn; return Promise.resolve(true); }}};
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
  await page.route('https://messenger.test/**', async route => {
    const url = new URL(route.request().url()), p = url.pathname.slice(1);
    const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
    if (p === 'wizard.html') return route.fulfill({status: 200, contentType: 'text/html', body: `<!doctype html><html data-shell="phone"><meta name="viewport" content="width=device-width,initial-scale=1"><body style="margin:0;background:${SKINS[skin].tokens.base}"><iframe id="app" src="/" style="display:block;border:0;width:${w}px;height:${h}px"></iframe></body></html>`});
    if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
    if (p === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: []})});
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity});
    if (['api/contacts', 'api/invites', 'api/dms'].includes(p)) return ok({[p.slice(4)]: []});
    if (p === 'api/unified/connectors') return ok({providers: NETS.map(n => ({network: n, label: n, supported: true, state: 'connected'}))});
    if (p === 'api/unified/people') return ok({people: PEOPLE, seq: 5});
    if (p === 'api/unified/groups') return ok({groups: GROUPS, seq: 5});
    if (p === 'api/unified/labels') return ok({labels: LABELS.map(name => ({name, chats: 2})), rev: 1});
    if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
    if (p.startsWith('api/')) return ok({});
    const file = path.join(root, p || 'index.html');
    if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
  });
  await page.goto('https://messenger.test/wizard.html');
  const app = page.frameLocator('#app'), frame = () => page.frames().find(f => f !== page.mainFrame());
  await app.locator('.u-person', {hasText: 'Ana Silva'}).first().waitFor({timeout: 20000});
  await page.waitForTimeout(1200);
  await frame().evaluate(() => document.fonts.ready);
  return {ctx, page, app, frame, errors};
}

async function look(frame) {
  return frame().evaluate(() => {
    const box = n => { const b = n.getBoundingClientRect(); return {t: Math.round(b.top), b: Math.round(b.bottom), l: Math.round(b.left), r: Math.round(b.right), h: Math.round(b.height), w: Math.round(b.width)}; };
    const bar = document.getElementById('u-ml-tabs'), menu = document.querySelector('.u-fmenu'), layer = document.querySelector('.u-fmenu-layer');
    const pick = bar.querySelector('.u-ml-pick');
    const people = [...document.querySelectorAll('.u-list .u-person')].filter(n => n.getBoundingClientRect().height > 0).map(n => (n.querySelector('strong, .u-name')?.textContent || n.textContent).trim().split('\n')[0]);
    const pills = [...bar.querySelectorAll('.u-ml-tab')].map(b => ({kind: b.dataset.tab, on: b.classList.contains('on'), text: b.querySelector('.u-ml-tab-text').textContent}));
    if (!menu) return {bar: box(bar), pick: box(pick), pills, pickText: pick.querySelector('.u-ml-tab-text').textContent, people, vw: innerWidth, vh: innerHeight};
    const cs = getComputedStyle(menu), body = menu.querySelector('.u-fm-body'), mb = menu.getBoundingClientRect();
    const rows = [...menu.querySelectorAll('.u-fm-row, .u-fm-add')].map(t => {
      const ic = t.querySelector('.u-fm-ic'), nm = t.querySelector('.u-fm-nm'), b = t.getBoundingClientRect();
      const hit = document.elementFromPoint(b.left + 40, b.top + b.height / 2);
      return {name: nm.textContent, n: t.querySelector('.u-fm-n')?.textContent || '', on: t.getAttribute('aria-checked') === 'true', check: !!t.querySelector('.u-fm-ck svg'), add: t.classList.contains('u-fm-add'),
        nameColor: getComputedStyle(nm).color, nameWeight: getComputedStyle(nm).fontWeight, nameSize: getComputedStyle(nm).fontSize, ...box(t), ic: ic ? box(ic) : null,
        nRight: t.querySelector('.u-fm-n') ? Math.round(t.querySelector('.u-fm-n').getBoundingClientRect().right) : 0,
        visible: b.top >= mb.top && b.bottom <= mb.bottom && t.contains(hit), brand: !!t.querySelector('.net-badge'), dot: !!t.querySelector('.u-fdot')};
    });
    // Issue 815: Networks is one wrapped row of the networks' own marks (the tile menu's look), not rows.
    const nets = [...menu.querySelectorAll('.u-fm-icons .u-fm-micon')].map(t => ({name: t.title, n: t.querySelector('.u-fm-n')?.textContent || '', ...box(t),
      mark: (m => m ? box(m) : null)(t.querySelector('img, .u-fm-mmono, .u-fm-mletter')), img: !!t.querySelector('img, .u-fm-mmono'), label: t.getAttribute('aria-label')}));
    const netRow = menu.querySelector('.u-fm-icons'), netScroll = netRow ? netRow.scrollWidth - netRow.clientWidth : 0;
    const after = getComputedStyle(menu, '::after');
    return {bar: box(bar), pick: box(pick), pills, pickText: pick.querySelector('.u-ml-tab-text').textContent, people, vw: innerWidth, vh: innerHeight, nets, netScroll,
      menu: {...box(menu), radius: cs.borderTopLeftRadius, border: cs.borderTopWidth + ' ' + cs.borderTopStyle, bg: cs.backgroundColor, img: cs.backgroundImage, shadow: cs.boxShadow, transition: cs.transitionProperty, origin: cs.transformOrigin,
        scroll: [body.scrollHeight, body.clientHeight], ptr: menu.hasAttribute('data-ptr') && after.content !== 'none' ? Math.round(mb.left + menu.clientLeft + parseFloat(after.left) + parseFloat(after.width) / 2) : null, ptrTip: Math.round(mb.bottom + parseFloat(after.height) - 1),
        heads: [...menu.querySelectorAll('.u-fm-h')].map(h => ({text: h.textContent, size: getComputedStyle(h.firstChild).fontSize, weight: getComputedStyle(h.firstChild).fontWeight, line: getComputedStyle(h).borderTopWidth, h: Math.round(h.getBoundingClientRect().height)}))},
      scrim: layer ? {bg: getComputedStyle(layer).backgroundColor, ...box(layer)} : null, rows};
  });
}
const shot = (r, name) => r.page.screenshot({path: path.join(out, name)});
const tapAt = async (r, b) => { await r.page.touchscreen.tap(b.x + b.width / 2, b.y + b.height / 2); await r.page.waitForTimeout(450); };
const tapPill = async (r, kind) => tapAt(r, await r.app.locator(`#u-ml-tabs .u-ml-tab[data-tab=${kind}]`).boundingBox());
const tapTile = async (r, name) => tapAt(r, await r.app.locator('.u-fmenu .u-fm-row', {has: r.app.locator('.u-fm-nm', {hasText: new RegExp('^' + name + '$')})}).boundingBox());
const opaque = c => !/rgba\(.*,\s*0(\.\d+)?\)$/.test(c) && c !== 'transparent';

// The real app menu panel (wizard-ux core/phone-sections.css + the slot-menus and menu-pointer tweaks), as AI chats'
// menu draws it (app-chatsswitch.js csPanelHtml), on the same skin tokens and phone size, the bar 66 px tall.
async function appMenu(browser, skin, w, h) {
  const read = f => fs.readFileSync(path.join(process.env.SHELL_DIR, f), 'utf8');
  const css = read('core/phone-sections.css') + read('tweaks/wizard/slot-menus/tweak.css') + read('tweaks/wizard/menu-pointer/tweak.css');
  const ctx = await browser.newContext({viewport: {width: w, height: h}, deviceScaleFactor: 1}), page = await ctx.newPage();
  const vars = Object.entries(SKINS[skin].tokens).map(([k, v]) => `--wz-${k}:${v}`).join(';');
  const row = (name, cur, tail = '') => `<div class="ap-row${cur ? ' ap-cur' : ''}"><button class="ap-open"><span class="ap-ic cs-api"><svg viewBox="0 0 24 24"><path d="M4 12h16"/></svg></span><span class="ap-nm">${name}</span>${tail}</button></div>`;
  const list = (head, names) => `<div class="ap-h"><span class="ap-ht">${head}</span></div><div class="ap-list">${names.map(n => row(n)).join('')}</div>`;
  await page.setContent(`<html data-tweaks="wizard/slot-menus wizard/menu-pointer" style="${vars};--wz-panel:var(--wz-base);--bg:var(--wz-base);--amber:#ffbe55"><style>${css}</style><body style="margin:0;background:var(--wz-base);font-family:var(--wz-font-ui)"><div id="device" style="position:relative;width:${w}px;height:${h}px;overflow:hidden"><div class="ap-scrim open"></div>`
    + `<section class="ap-panel cs-ap open" id="chatsSwitch" data-ptr style="--ap-above:70px;--menu-ptr-x:60px;left:auto;right:6px;transform-origin:100% 100%"><div class="ap-body"><div class="ap-list">${row('Inbox', true, '<b class="cs-apn">4</b>')}${row('Sent')}${row('Archived')}</div>${list('Tags', ['Work', 'Family', 'Research'])}${list('Agents', ['Wizard', 'Helper'])}</div></section></div></body></html>`);
  const v = await page.evaluate(() => {
    const p = document.querySelector('.ap-panel'), cs = getComputedStyle(p), b = p.getBoundingClientRect(), r = document.querySelector('.ap-row'), ic = document.querySelector('.ap-ic'), nm = document.querySelector('.ap-nm'), ht = document.querySelector('.ap-ht'), apn = document.querySelector('.cs-apn');
    return {right: Math.round(innerWidth - b.right), width: Math.round(b.width), radius: cs.borderTopLeftRadius, border: cs.borderTopWidth + ' ' + cs.borderTopStyle, shadow: cs.boxShadow, transition: cs.transitionProperty,
      rowH: Math.round(r.getBoundingClientRect().height), ic: Math.round(ic.getBoundingClientRect().width) + 'x' + Math.round(ic.getBoundingClientRect().height), icRadius: getComputedStyle(ic).borderTopLeftRadius,
      nameSize: getComputedStyle(nm).fontSize, nameWeight: getComputedStyle(document.querySelectorAll('.ap-nm')[1]).fontWeight, curWeight: getComputedStyle(nm).fontWeight, curColor: getComputedStyle(nm).color,
      headSize: getComputedStyle(ht).fontSize, headWeight: getComputedStyle(ht).fontWeight, headH: Math.round(document.querySelector('.ap-h').getBoundingClientRect().height), headLine: getComputedStyle(document.querySelector('.ap-h')).borderTopWidth,
      countH: Math.round(apn.getBoundingClientRect().height), ptr: getComputedStyle(p, '::after').width + ' ' + getComputedStyle(p, '::after').height,
      scrim: getComputedStyle(document.querySelector('.ap-scrim')).backgroundColor};
  });
  const file = path.join(out, `app-menu-${skin}.png`); await page.screenshot({path: file});
  await ctx.close();
  return {v, file};
}

(async () => {
  const browser = await chromium.launch({args: ['--no-sandbox']});
  try {
    if (process.env.SHOTS_ONLY) {
      for (const skin of Object.keys(SKINS)) {
        const r = await open(browser, {skin, w: 412, h: 860}); await tapPill(r, 'filter'); await shot(r, `sheet-${skin}.png`); await r.ctx.close();
      }
      console.log('filter sheet: shots in', out); return;
    }
    for (const skin of Object.keys(SKINS)) {
      const r = await open(browser, {skin}), tag = skin + ': ';
      const A0 = await look(r.frame), everyone = A0.people.slice().sort();
      await tapPill(r, 'filter');
      const S = await look(r.frame); await shot(r, `sheet-${skin}.png`);
      const M = S.menu;
      // 1. The app menu panel's shape and look.
      assert.ok(M, tag + 'Filter opens the menu');
      assert.ok(Math.abs(S.vw - M.r - 6) <= 1, tag + 'at the right, 6 px in ' + JSON.stringify(M));
      assert.ok(Math.abs(M.w - Math.max(190, S.vw * 0.54)) <= 1, tag + 'the app menu width, max(190px, 54%) ' + M.w);
      assert.ok(M.b < S.bar.t && S.bar.t - M.b <= 12, tag + 'right above the bar ' + JSON.stringify({menu: M, bar: S.bar}));
      assert.equal(M.radius, '18px', tag + '18 px corners'); assert.equal(M.border, '1px solid', tag + 'hairline border');
      assert.ok(opaque(M.bg) && M.img !== 'none' && M.shadow !== 'none', tag + 'opaque panel with the shadow ' + JSON.stringify(M));
      assert.ok(/transform/.test(M.transition) && /opacity/.test(M.transition), tag + 'rises and fades in ' + M.transition);
      assert.ok(S.scrim && S.scrim.bg !== 'rgba(0, 0, 0, 0)' && S.scrim.t === 0 && S.scrim.l === 0, tag + 'a dim scrim over the list ' + JSON.stringify(S.scrim));
      const pillMid = S.pick.l + S.pick.w / 2;
      assert.ok(M.ptr !== null && Math.abs(M.ptr - pillMid) <= 2 && M.ptrTip < S.bar.t + 2, tag + 'a pointer at the Filter pill ' + JSON.stringify({ptr: M.ptr, tip: M.ptrTip, pillMid, bar: S.bar.t}));
      // 2. Rows, not tiles.
      assert.deepEqual(M.heads.map(h => h.text), ['Labels', 'Networks', 'Priority', 'Type'], tag + 'section heads');
      assert.ok(M.heads.every(h => h.size === '12.5px' && h.weight === '600' && h.line === '1px' && h.h >= 36), tag + 'quiet heads with a hairline ' + JSON.stringify(M.heads));
      assert.deepEqual(S.rows.map(t => t.name), ['All chats', 'Family', 'WizardOS', 'New label', 'Medium', 'Low', 'Direct', 'Groups', 'Settings and more'], tag + 'every choice, All chats first, no Unread, Settings and more last (issue 646) ' + JSON.stringify(S.rows.map(t => t.name)));
      assert.ok(S.rows.every(t => t.h === 44), tag + '44 px rows ' + JSON.stringify(S.rows.map(t => t.h)));
      assert.ok(S.rows.filter(t => !t.add).every(t => t.ic && t.ic.w === 24 && t.ic.h === 24 && t.nameSize === '14px'), tag + '24 px icon tile and 14 px name in every row');
      assert.ok(S.rows.slice(1, 3).every(t => t.dot), tag + 'label dots');
      assert.deepEqual(S.nets.map(t => t.name), ['Instagram', 'LINE', 'Signal', 'Slack', 'Telegram', 'WhatsApp'], tag + 'networks as one row of marks (issue 815)');
      assert.ok(S.nets.every(t => t.w === 40 && t.h === 40 && t.img && t.mark.w === 26 && t.mark.h === 26) && S.netScroll === 0, tag + '26 px marks in 40 px cells, wrapped ' + JSON.stringify(S.nets));
      assert.deepEqual(S.nets.filter(t => t.n).map(t => [t.name, t.n]), [['Slack', '1'], ['Telegram', '2'], ['WhatsApp', '1']], tag + 'network counts');
      assert.ok(S.rows[3].add && S.rows[3].nameWeight === '600', tag + 'New label is an accent row');
      assert.deepEqual(S.rows.filter(t => t.n).map(t => [t.name, t.n]), [['Family', '1'], ['WizardOS', '1'], ['Low', '1'], ['Direct', '3'], ['Groups', '1']], tag + 'counts ' + JSON.stringify(S.rows.map(t => [t.name, t.n])));
      assert.ok(S.rows.filter(t => t.n).every(t => Math.abs(t.nRight - (M.r - 1 - 6 - 8)) <= 1), tag + 'counts right-aligned in the row');
      // 3. All chats is the one shown: accent name and a check.
      const cur = S.rows.filter(t => t.on);
      assert.deepEqual(cur.map(t => t.name), ['All chats'], tag + 'All chats is the one shown');
      assert.ok(cur[0].check && cur[0].nameWeight === '600' && cur[0].nameColor !== S.rows[1].nameColor, tag + 'the shown row is the accent one with a check');
      // 4. Every label and network without scrolling; the rest scrolls only when it does not fit.
      assert.ok(S.rows.slice(0, 4).every(t => t.visible) && S.nets.length, tag + 'every label and network visible ' + JSON.stringify(S.rows.filter(t => !t.visible).map(t => t.name)));
      assert.ok(M.scroll[0] <= M.scroll[1] + 1 || M.t <= 12, tag + 'it scrolls only when it reached the top ' + JSON.stringify(M));
      if (process.env.SHELL_DIR) {
        const {v: C, file} = await appMenu(browser, skin, S.vw, S.vh);
        const mine = {right: S.vw - M.r, width: M.w, radius: M.radius, border: M.border, shadow: M.shadow, transition: M.transition, rowH: S.rows[0].h, ic: S.rows[1].ic.w + 'x' + S.rows[1].ic.h, nameSize: S.rows[1].nameSize, nameWeight: S.rows[1].nameWeight,
          curWeight: cur[0].nameWeight, curColor: cur[0].nameColor, headSize: M.heads[0].size, headWeight: M.heads[0].weight, headH: M.heads[0].h, headLine: M.heads[0].line, scrim: S.scrim.bg};
        Object.assign(mine, await r.frame().evaluate(() => { const ic = document.querySelector('.u-fm-row:not(.on) .u-fm-ic'), n = document.querySelector('.u-fm-n'), m = document.querySelector('.u-fmenu'); return {icRadius: getComputedStyle(ic).borderTopLeftRadius, countH: Math.round(n.getBoundingClientRect().height), ptr: getComputedStyle(m, '::after').width + ' ' + getComputedStyle(m, '::after').height}; }));
        for (const k of Object.keys(C)) assert.equal(mine[k], C[k], tag + 'same as the app menu panel: ' + k + ' ' + JSON.stringify({mine: mine[k], appMenu: C[k]}));
        // Side by side, for the eye.
        const pg = await (await browser.newContext({viewport: {width: S.vw * 2 + 12, height: S.vh}})).newPage();
        const b64 = f => 'data:image/png;base64,' + fs.readFileSync(f).toString('base64');
        await pg.setContent(`<body style="margin:0;display:flex;gap:12px;background:#000"><img src="${b64(path.join(out, `sheet-${skin}.png`))}"><img src="${b64(file)}"></body>`);
        await pg.screenshot({path: path.join(out, `side-${skin}.png`)}); await pg.context().close();
      }
      // 5. Outside tap and Back close it; nothing changes.
      await r.page.touchscreen.tap(60, 40); await r.page.waitForTimeout(500);
      let X = await look(r.frame); assert.ok(!X.menu && X.pickText === 'Filter', tag + 'an outside tap closes it, nothing chosen');
      await tapPill(r, 'filter'); await r.page.keyboard.press('Escape'); await r.page.waitForTimeout(400);
      X = await look(r.frame); assert.ok(!X.menu && X.pills[0].on, tag + 'Back closes it');
      // A tap paints the choice in the same frame: the menu is gone and the bar names the label before any await
      // (a label: networks toggle beside the other filter and keep the menu up, wizard-ux issues 2860 and 2874).
      await tapPill(r, 'filter');
      const same = await r.frame().evaluate(() => { const t = [...document.querySelectorAll('.u-fmenu .u-fm-row')].find(b => b.querySelector('.u-fm-nm').textContent === 'WizardOS'); t.click(); return {menu: !!document.querySelector('.u-fmenu'), pick: document.querySelector('.u-ml-pick .u-ml-tab-text').textContent}; });
      assert.ok(!same.menu && same.pick === 'WizardOS', tag + 'the choice shows in the same frame ' + JSON.stringify(same));
      // One filter at a time; the list is the label's chats only.
      X = await look(r.frame); await shot(r, `label-${skin}.png`);
      assert.deepEqual(X.people.sort(), ['Ben Okafor', 'Eve Adams'], tag + 'only WizardOS chats ' + JSON.stringify(X.people));
      assert.ok(X.pills[2].on && !X.pills[0].on && !X.pills[1].on, tag + 'Filter (WizardOS) is the one on');
      // Three ways back (issue 587): the label again, All chats, the All pill with the menu open.
      await tapPill(r, 'filter');
      const R = await look(r.frame); await shot(r, `label-menu-${skin}.png`);
      assert.deepEqual(R.rows.filter(t => t.on).map(t => t.name), ['WizardOS'], tag + 'reopens with WizardOS marked');
      assert.ok(R.rows.find(t => t.name === 'WizardOS').check && !R.rows[0].check, tag + 'the check moved to WizardOS');
      await tapTile(r, 'WizardOS');
      X = await look(r.frame); assert.ok(!X.menu && X.pills[0].on && X.pickText === 'Filter' && X.people.sort().join() === everyone.join(), tag + 'WizardOS again shows every chat ' + JSON.stringify(X.people));
      await tapPill(r, 'filter'); await tapTile(r, 'WizardOS'); await tapPill(r, 'filter'); await tapTile(r, 'All chats');
      X = await look(r.frame); assert.ok(!X.menu && X.pills[0].on && X.people.sort().join() === everyone.join(), tag + 'All chats shows every chat');
      await tapPill(r, 'filter'); await tapTile(r, 'WizardOS'); await tapPill(r, 'filter');
      assert.ok((await look(r.frame)).menu, tag + 'menu open again');
      await tapPill(r, 'all');
      X = await look(r.frame); assert.ok(!X.menu && X.pills[0].on && X.pickText === 'Filter' && X.people.sort().join() === everyone.join(), tag + 'the All pill works with the menu open');
      // Low from the menu; the bar's Unread is untouched by it.
      await tapPill(r, 'filter'); await tapTile(r, 'Low');
      X = await look(r.frame); assert.deepEqual(X.people, ['Hal Moore'], tag + 'Low');
      await tapPill(r, 'unread');
      X = await look(r.frame); assert.ok(X.pills[1].on && X.pickText === 'Filter', tag + 'Unread on the bar replaces Low');
      assert.deepEqual(r.errors, [], tag + 'no page errors');
      await r.ctx.close();
    }
    // Messenger's area inside Wizard's phone shell on a 390×844 phone (730 px under the header, above Wizard's bar):
    // every label and network still shows; Priority and Type may need a scroll.
    const w = await open(browser, {w: 390, h: 730}); await tapPill(w, 'filter');
    const W = await look(w.frame); await shot(w, 'in-shell.png');
    assert.ok(W.rows.slice(0, 4).every(t => t.visible) && W.nets.length && W.menu.t >= 8, 'in the shell: every label and network visible ' + JSON.stringify(W.rows.filter(t => !t.visible).map(t => t.name)));
    await w.ctx.close();
    // A small phone: the menu stops below the top and scrolls only then.
    const s = await open(browser, {w: 360, h: 520}); await tapPill(s, 'filter');
    const Q = await look(s.frame); await shot(s, 'small-phone.png');
    assert.ok(Q.menu.t >= 8 && Q.menu.scroll[0] > Q.menu.scroll[1], 'small phone: on screen, scrolls inside ' + JSON.stringify(Q.menu));
    await s.ctx.close();
    console.log('filter sheet: all checks passed; shots in', out);
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
