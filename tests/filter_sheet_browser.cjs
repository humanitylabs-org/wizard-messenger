// Issue 574 (bug, no switch): on a phone, Human chats' Filter ▴ opens AI chats' Chats switcher sheet (wizard-ux
// core/chats-switcher.css .cs-scrim / .cs-sheet), not a narrow one-off panel: a dim scrim, the panel 8 px from both
// edges with 22 px corners, the skin's hairline, opaque, rising from the bar, no pointer; All chats · Unread as the
// switcher's big tiles, then Labels, Networks, Priority and Type as its grid of four tiles (icon over name, count badge,
// the shown one outlined). With 2 labels and 6 networks on a 390×844 phone every choice shows without scrolling.
// Tap outside or Back closes it; a tap paints the choice in the same frame; exactly one filter at a time.
// Issue 587 (same sheet): three ways back to every chat after picking Slack: tap Slack again, tap All chats, tap the
// bar's All pill while the sheet is open.
// Synthetic API only, no container: PLAYWRIGHT_MODULE=... node tests/filter_sheet_browser.cjs [outdir]
// SHELL_DIR=<wizard-ux>/web also compares the sheet with the real switcher sheet's CSS, side by side.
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
    const bar = document.getElementById('u-fbar'), sheet = document.querySelector('.u-fmenu'), layer = document.querySelector('.u-fmenu-layer');
    const pick = bar.querySelector('.u-fp-pick');
    const people = [...document.querySelectorAll('.u-list .u-person')].filter(n => n.getBoundingClientRect().height > 0).map(n => (n.querySelector('strong, .u-name')?.textContent || n.textContent).trim().split('\n')[0]).filter(n => !/^(Agent|Reports)/.test(n));
    const pills = [...bar.querySelectorAll('.u-fpill')].map(b => ({kind: b.dataset.kind, on: b.classList.contains('on'), text: b.querySelector('.u-fp-text').textContent}));
    if (!sheet) return {bar: box(bar), pills, pick: pick.querySelector('.u-fp-text').textContent, people, vw: innerWidth, vh: innerHeight};
    const cs = getComputedStyle(sheet), body = sheet.querySelector('.u-fm-body');
    const tiles = [...sheet.querySelectorAll('.u-fm-row')].map(t => {
      const ic = t.querySelector('.u-fm-ic'), nm = t.querySelector('.u-fm-nm'), b = t.getBoundingClientRect();
      const hit = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
      return {name: nm.textContent, n: t.querySelector('.u-fm-n')?.textContent || '', on: t.getAttribute('aria-checked') === 'true', outline: getComputedStyle(t).borderTopColor, ...box(t),
        stacked: ic.getBoundingClientRect().bottom <= nm.getBoundingClientRect().top + 1, visible: b.top >= sheet.getBoundingClientRect().top && b.bottom <= sheet.getBoundingClientRect().bottom && t.contains(hit),
        big: t.classList.contains('u-fm-big'), brand: !!t.querySelector('.net-badge'), dot: !!t.querySelector('.u-fdot')};
    });
    const grid = sheet.querySelector('.u-fm-grid');
    return {bar: box(bar), pills, pick: pick.querySelector('.u-fp-text').textContent, people, vw: innerWidth, vh: innerHeight,
      sheet: {...box(sheet), radius: cs.borderTopLeftRadius, border: cs.borderTopWidth + ' ' + cs.borderTopStyle, bg: cs.backgroundColor, img: cs.backgroundImage, shadow: cs.boxShadow, transition: cs.transitionProperty,
        scroll: [body.scrollHeight, body.clientHeight], caret: !!sheet.querySelector('.u-fm-caret'), cols: getComputedStyle(grid).gridTemplateColumns.split(' ').length, rowH: getComputedStyle(grid).gridAutoRows,
        heads: [...sheet.querySelectorAll('.u-fm-h')].map(h => h.textContent)},
      scrim: layer ? {bg: getComputedStyle(layer).backgroundColor, ...box(layer)} : null, tiles};
  });
}
const shot = (r, name) => r.page.screenshot({path: path.join(out, name)});
const tapAt = async (r, b) => { await r.page.touchscreen.tap(b.x + b.width / 2, b.y + b.height / 2); await r.page.waitForTimeout(450); };
const tapPill = async (r, kind) => tapAt(r, await r.app.locator(`#u-fbar .u-fpill[data-kind=${kind}]`).boundingBox());
const tapTile = async (r, name) => tapAt(r, await r.app.locator('.u-fmenu .u-fm-row', {has: r.app.locator('.u-fm-nm', {hasText: new RegExp('^' + name + '$')})}).boundingBox());
const opaque = c => !/rgba\(.*,\s*0(\.\d+)?\)$/.test(c) && c !== 'transparent';

// The real switcher sheet's rules (wizard-ux core/chats-switcher.css) on the same skin tokens and phone width.
async function switcherSheet(browser, skin, w, h) {
  const css = fs.readFileSync(path.join(process.env.SHELL_DIR, 'core/chats-switcher.css'), 'utf8');
  const ctx = await browser.newContext({viewport: {width: w, height: h}, deviceScaleFactor: 1}), page = await ctx.newPage();
  const vars = Object.entries(SKINS[skin].tokens).map(([k, v]) => `--wz-${k}:${v}`).join(';');
  const tiles = ['Work', 'Family', 'Research', 'Ideas'].map(t => `<button class="cs-tile"><span class="cs-ic">#</span><span class="cs-nm">${t}</span></button>`).join('');
  await page.setContent(`<html style="${vars};--wz-panel:var(--wz-base)"><style>${css}</style><body style="margin:0;background:var(--wz-base)"><div id="device" style="position:relative;width:${w}px;height:${h}px"><div class="cs-scrim open"></div><section class="cs-sheet open" style="--cs-above:66px"><div class="cs-grid">${tiles}</div><div class="cs-base"><button class="cs-big cur">Inbox</button><button class="cs-big">Sent</button><button class="cs-big">Archived</button></div></section></div></body></html>`);
  const v = await page.evaluate(() => {
    const s = document.querySelector('.cs-sheet'), cs = getComputedStyle(s), b = s.getBoundingClientRect(), g = getComputedStyle(document.querySelector('.cs-grid'));
    return {l: Math.round(b.left), r: Math.round(innerWidth - b.right), radius: cs.borderTopLeftRadius, border: cs.borderTopWidth + ' ' + cs.borderTopStyle, img: cs.backgroundImage, shadow: cs.boxShadow, cols: g.gridTemplateColumns.split(' ').length, rowH: g.gridAutoRows,
      tileRadius: getComputedStyle(document.querySelector('.cs-tile')).borderTopLeftRadius, bigRadius: getComputedStyle(document.querySelector('.cs-big')).borderTopLeftRadius, bigH: getComputedStyle(document.querySelector('.cs-big')).height,
      cur: getComputedStyle(document.querySelector('.cs-big.cur')).borderTopColor, scrim: getComputedStyle(document.querySelector('.cs-scrim')).backgroundColor};
  });
  await page.screenshot({path: path.join(out, `switcher-${skin}.png`)});
  await ctx.close();
  return v;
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
      // 1. The switcher sheet's shape and look.
      assert.ok(S.sheet, tag + 'Filter opens the sheet');
      assert.ok(S.sheet.l === 8 && S.sheet.r === S.vw - 8, tag + 'full width, 8 px from both edges ' + JSON.stringify(S.sheet));
      assert.ok(Math.abs(S.sheet.b - (S.bar.t - 6)) <= 1 && !S.sheet.caret, tag + 'right above the bar, no pointer ' + JSON.stringify({sheet: S.sheet, bar: S.bar}));
      assert.equal(S.sheet.radius, '22px', tag + '22 px corners'); assert.equal(S.sheet.border, '1px solid', tag + 'hairline border');
      assert.ok(opaque(S.sheet.bg) && S.sheet.img !== 'none' && S.sheet.shadow !== 'none', tag + 'opaque panel with the switcher shadow ' + JSON.stringify(S.sheet));
      assert.ok(/transform/.test(S.sheet.transition), tag + 'rises from the bar (transform transition) ' + S.sheet.transition);
      assert.ok(S.scrim && S.scrim.bg !== 'rgba(0, 0, 0, 0)' && S.scrim.t === 0 && S.scrim.l === 0, tag + 'a dim scrim over the list ' + JSON.stringify(S.scrim));
      assert.equal(S.sheet.cols, 4, tag + 'grid of four'); assert.equal(S.sheet.rowH, '74px', tag + '74 px tiles, as the switcher');
      assert.deepEqual(S.sheet.heads, ['Labels', 'Networks', 'Priority', 'Type'], tag + 'section heads');
      assert.deepEqual(S.tiles.map(t => t.name), ['All chats', 'Unread', 'Family', 'WizardOS', 'New label', 'Instagram', 'LINE', 'Signal', 'Slack', 'Telegram', 'WhatsApp', 'Medium', 'Low', 'Direct', 'Groups'], tag + 'every choice ' + JSON.stringify(S.tiles.map(t => t.name)));
      assert.ok(S.tiles.every(t => t.stacked), tag + 'icon over name in every tile');
      assert.ok(S.tiles.slice(0, 2).every(t => t.big) && S.tiles.slice(2).every(t => !t.big), tag + 'All chats · Unread are the big tiles');
      assert.ok(S.tiles.slice(2, 4).every(t => t.dot) && S.tiles.slice(5, 11).every(t => t.brand), tag + 'label dots and network brand marks');
      assert.deepEqual(S.tiles.filter(t => t.n).map(t => [t.name, t.n]), [['Unread', '4'], ['Family', '1'], ['WizardOS', '1'], ['Slack', '1'], ['Telegram', '2'], ['WhatsApp', '1'], ['Low', '1'], ['Direct', '3'], ['Groups', '1']], tag + 'count badges ' + JSON.stringify(S.tiles.map(t => [t.name, t.n])));
      const cur = S.tiles.filter(t => t.on);
      assert.deepEqual(cur.map(t => t.name), ['All chats'], tag + 'All chats is the one shown');
      assert.notEqual(cur[0].outline, S.tiles[1].outline, tag + 'the shown tile is outlined');
      // 2. Everything visible without scrolling.
      assert.ok(S.sheet.scroll[0] <= S.sheet.scroll[1] + 1 && S.tiles.every(t => t.visible), tag + 'every tile visible, no scroll ' + JSON.stringify({scroll: S.sheet.scroll, hidden: S.tiles.filter(t => !t.visible).map(t => t.name)}));
      if (process.env.SHELL_DIR) {
        const C = await switcherSheet(browser, skin, S.vw, S.vh);
        const mine = {l: S.sheet.l, r: S.vw - S.sheet.r, radius: S.sheet.radius, border: S.sheet.border, img: S.sheet.img, shadow: S.sheet.shadow, cols: S.sheet.cols, rowH: S.sheet.rowH};
        for (const k of Object.keys(mine)) assert.equal(mine[k], C[k], tag + 'same as the switcher sheet: ' + k + ' ' + JSON.stringify({mine: mine[k], switcher: C[k]}));
        const tb = await r.frame().evaluate(() => { const t = getComputedStyle(document.querySelector('.u-fm-tile')), b = getComputedStyle(document.querySelector('.u-fm-big')), s = getComputedStyle(document.querySelector('.u-fmenu-layer')); return {tileRadius: t.borderTopLeftRadius, bigRadius: b.borderTopLeftRadius, bigH: b.height, cur: getComputedStyle(document.querySelector('.u-fm-row.on')).borderTopColor, scrim: s.backgroundColor}; });
        for (const k of Object.keys(tb)) assert.equal(tb[k], C[k], tag + 'same tiles and scrim as the switcher: ' + k + ' ' + JSON.stringify({mine: tb[k], switcher: C[k]}));
      }
      // 3. Outside tap and Back close it; nothing changes.
      await r.page.touchscreen.tap(200, 40); await r.page.waitForTimeout(500);
      let X = await look(r.frame); assert.ok(!X.sheet && X.pick === 'Filter', tag + 'an outside tap closes it, nothing chosen');
      await tapPill(r, 'filter'); await r.page.keyboard.press('Escape'); await r.page.waitForTimeout(400);
      X = await look(r.frame); assert.ok(!X.sheet && X.pills[0].on, tag + 'Back closes it');
      // A tap paints the choice in the same frame: the sheet is gone and the bar names Slack before any await.
      await tapPill(r, 'filter');
      const same = await r.frame().evaluate(() => { const t = [...document.querySelectorAll('.u-fmenu .u-fm-row')].find(b => b.querySelector('.u-fm-nm').textContent === 'Slack'); t.click(); return {sheet: !!document.querySelector('.u-fmenu'), pick: document.querySelector('.u-fp-pick .u-fp-text').textContent, rows: [...document.querySelectorAll('.u-list .u-person')].length}; });
      assert.ok(!same.sheet && same.pick === 'Slack', tag + 'the choice shows in the same frame ' + JSON.stringify(same));
      // 4. One filter at a time; the list is Slack's chats only.
      X = await look(r.frame); await shot(r, `slack-${skin}.png`);
      assert.deepEqual(X.people.sort(), ['Eve Adams', 'Finn Berg'], tag + 'only Slack chats ' + JSON.stringify(X.people));
      assert.ok(X.pills[2].on && !X.pills[0].on && !X.pills[1].on, tag + 'Filter (Slack) is the one on');
      // 5. Three ways back (issue 587): Slack again, All chats, the All pill with the sheet open.
      await tapPill(r, 'filter');
      const R = await look(r.frame);
      assert.deepEqual(R.tiles.filter(t => t.on).map(t => t.name), ['Slack'], tag + 'reopens with Slack outlined');
      await tapTile(r, 'Slack');
      X = await look(r.frame); assert.ok(!X.sheet && X.pills[0].on && X.pick === 'Filter' && X.people.sort().join() === everyone.join(), tag + 'Slack again shows every chat ' + JSON.stringify(X.people));
      await tapPill(r, 'filter'); await tapTile(r, 'Slack'); await tapPill(r, 'filter'); await tapTile(r, 'All chats');
      X = await look(r.frame); assert.ok(!X.sheet && X.pills[0].on && X.people.sort().join() === everyone.join(), tag + 'All chats shows every chat');
      await tapPill(r, 'filter'); await tapTile(r, 'Slack'); await tapPill(r, 'filter');
      assert.ok((await look(r.frame)).sheet, tag + 'sheet open again');
      await tapPill(r, 'all');
      X = await look(r.frame); assert.ok(!X.sheet && X.pills[0].on && X.pick === 'Filter' && X.people.sort().join() === everyone.join(), tag + 'the All pill works with the sheet open');
      // Unread and Low, then Unread again goes back to all.
      await tapPill(r, 'filter'); await tapTile(r, 'Low');
      X = await look(r.frame); assert.deepEqual(X.people, ['Hal Moore'], tag + 'Low');
      await tapPill(r, 'filter'); await tapTile(r, 'Unread');
      X = await look(r.frame); assert.ok(X.pills[1].on && X.pick === 'Filter', tag + 'Unread from the sheet is the bar\'s Unread');
      await tapPill(r, 'filter'); await tapTile(r, 'Unread');
      X = await look(r.frame); assert.ok(X.pills[0].on, tag + 'Unread again goes back to all');
      assert.deepEqual(r.errors, [], tag + 'no page errors');
      await r.ctx.close();
    }
    // A small phone: the sheet stops below the top and scrolls only then.
    const s = await open(browser, {w: 360, h: 520}); await tapPill(s, 'filter');
    const Q = await look(s.frame); await shot(s, 'small-phone.png');
    assert.ok(Q.sheet.t >= 8 && Q.sheet.scroll[0] > Q.sheet.scroll[1], 'small phone: on screen, scrolls inside ' + JSON.stringify(Q.sheet));
    await s.ctx.close();
    console.log('filter sheet: all checks passed; shots in', out);
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
