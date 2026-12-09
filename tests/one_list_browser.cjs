// Issue 711 (James, 9 Dec 2026: "Desktop and mobile UXes should update together. We don't want to maintain 2 forks of
// the same app."): the Messages list is one UI at every size. In Wizard's desktop shell (a narrow window of about
// 420 px, and a wide one of about 1200 px with a chat open beside the list) the list has the same parts as on the phone
// at 393 and 320 px: the Messages title with Search and New message, 60 px rows with 48 px faces, no row marks, and
// All · Unread · Filter at the bottom. This test fails if the list ever gets a desktop-only or phone-only look: it reads
// the list's structure (header buttons, tab bar, row parts, sizes) in each place and requires them to be equal.
// The wide window keeps the split (list pane + chat): opening, switching and closing chats, n (New message), Search
// and Filter all work from the list pane.
// Synthetic API only, no container: PLAYWRIGHT_MODULE=... node tests/one_list_browser.cjs [outdir]
// SHOTS_ONLY=1 writes phone-393.png, desktop-420.png and desktop-1200.png and stops.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'one-list-shots');
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.png': 'image/png'};
const now = Date.now(), min = 60e3;
const base = (id, name, net, text, unread, ago, extra = {}) => ({id, display_name: name, avatar: null, identities: [{id: id + '-i', network: net, kind: 'person', label: name}], labels: [], unread, unread_mentions: 0, muted: false, low_priority: false, last: {text, timestamp: now - ago * min, outgoing: false}, language: '', peer_read_ts: 0, ...extra});
const group = (id, name, net, text, unread, ago, extra = {}) => ({...base(id, name, net, text, unread, ago, extra), identities: [{id: id + '-i', network: net, kind: 'group', label: name}]});
const PEOPLE = [base('david', 'David Cooper', 'whatsapp', 'Can you send the invoice today?', 2, 9, {labels: ['Work']}), base('maya', 'Maya Lin', 'signal', 'Are we still on for Saturday?', 1, 24),
  base('priya', 'Priya Shah', 'telegram', 'Thanks, got it', 1, 180, {muted: true}), base('sam', 'Sam Ortiz', 'whatsapp', 'See you then', 0, 300),
  base('mo', 'Mo Medium', 'telegram', 'Medium one', 1, 400, {medium_priority: true}), base('lou', 'Lou Low', 'signal', 'Low one', 0, 500, {low_priority: true})];
const GROUPS = [group('wt', 'Wizard team', 'whatsapp', 'Release notes are up', 3, 41), group('axm', 'AXM production', 'telegram', 'Samples shipped this morning', 1, 120, {unread_mentions: 1})];
const SKIN = {scheme: 'dark', tokens: {canvas: 'transparent', base: '#0b0817', surface: 'color-mix(in srgb, #f3efff 6%, transparent)', 'surface-raised': 'color-mix(in srgb, #f3efff 10%, transparent)', text: '#f3efff', 'text-secondary': '#b9b0d8', 'text-muted': '#7d74a3', border: 'rgba(205,190,255,.24)', accent: '#b99bff', 'on-accent': '#0b0817', 'font-ui': 'Roboto, system-ui, sans-serif'}};

async function open(browser, {w, h = 776, shell}) {
  const mobile = shell === 'phone';
  const ctx = await browser.newContext({viewport: {width: w, height: h}, deviceScaleFactor: 1, isMobile: mobile, hasTouch: mobile, colorScheme: 'dark'});
  await ctx.addInitScript(({skin}) => {
    if (window === top) return; // the stand-in Wizard page
    const noop = () => {};
    window.__bar = {tools: null};
    // Wizard's host: the title bar takes {own: true} (the desktop keeps its window bar, the phone hides its header);
    // tabs.set answers false (Wizard draws no tab bar here), so Messenger keeps its own bar.
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop},
      titlebar: {set: tools => { window.__bar.tools = tools; return Promise.resolve(true); }}, tabs: {set: () => Promise.resolve(false)}};
    const mark = () => {
      const r = document.documentElement; if (!r) return false;
      r.dataset.wzHosted = ''; r.dataset.colorScheme = skin.scheme;
      for (const [k, v] of Object.entries(skin.tokens)) r.style.setProperty('--wz-' + k, v);
      return true;
    };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
  }, {skin: SKIN});
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const ownKey = '11'.repeat(32), identity = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
  await page.route('https://messenger.test/**', async route => {
    const url = new URL(route.request().url()), p = url.pathname.slice(1);
    const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
    if (p === 'wizard.html') return route.fulfill({status: 200, contentType: 'text/html', body: `<!doctype html><html data-shell="${shell}"><meta name="viewport" content="width=device-width,initial-scale=1"><body style="margin:0;background:${SKIN.tokens.base}"><iframe id="app" src="/" style="display:block;border:0;width:${w}px;height:${h}px"></iframe></body></html>`});
    if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
    if (p === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: []})});
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity});
    if (p === 'api/contacts') return ok({contacts: []});
    if (p === 'api/invites') return ok({invites: []});
    if (p === 'api/dms') return ok({dms: []});
    if (p === 'api/unified/connectors') return ok({providers: ['whatsapp', 'signal', 'telegram', 'line'].map(n => ({network: n, label: n, supported: true, state: 'connected'}))});
    if (p === 'api/unified/people') return ok({people: PEOPLE, seq: 5});
    if (p === 'api/unified/groups') return ok({groups: GROUPS, seq: 5});
    if (p === 'api/unified/labels') return ok({labels: [{name: 'Work', chats: 1}], rev: 1});
    const chat = [...PEOPLE, ...GROUPS].find(c => p === 'api/unified/people/' + c.id || p === 'api/unified/groups/' + c.id);
    if (chat) return ok({person: chat, group: chat, messages: [{id: '$' + chat.id, identity_id: chat.id + '-i', network: chat.identities[0].network, sender: chat.display_name, outgoing: false, original: chat.last.text, text: chat.last.text, msgtype: 'm.text', timestamp: chat.last.timestamp}], has_more: false, next_cursor: null, seq: 5, typing: []});
    if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
    if (p.startsWith('api/')) return ok({});
    const file = path.join(root, p || 'index.html');
    if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
  });
  await page.goto('https://messenger.test/wizard.html');
  const app = page.frameLocator('#app'), frame = () => page.frames().find(f => f !== page.mainFrame());
  await app.locator('.u-person', {hasText: 'Maya Lin'}).first().waitFor({timeout: 20000});
  await page.waitForTimeout(1200);
  await frame().evaluate(() => document.fonts.ready);
  return {ctx, page, app, frame, errors};
}

// The list's structure, read from the list pane in a wide window and from the inbox otherwise.
const look = r => r.frame().evaluate(() => {
  const seen = n => !!n && n.getClientRects().length > 0 && getComputedStyle(n).display !== 'none' && getComputedStyle(n).visibility !== 'hidden';
  const px = n => { const b = n.getBoundingClientRect(); return {l: Math.round(b.left), r: Math.round(b.right), t: Math.round(b.top), b: Math.round(b.bottom), w: Math.round(b.width), h: Math.round(b.height)}; };
  const pane = document.getElementById('u-pane-list') || document.getElementById('unified-inbox');
  const head = pane.querySelector(':scope > .u-header'), bar = pane.querySelector('.u-ml-tabs');
  const rows = [...pane.querySelectorAll('.u-list .u-person')].filter(seen);
  const parts = n => ['.u-av-wrap', '.u-avatar', '.u-net', 'strong', '.u-snippet', '.u-when'].filter(q => n.querySelector(q)).join(' ');
  return {
    listLook: document.documentElement.hasAttribute('data-messages-list') && document.documentElement.hasAttribute('data-filter-bar'),
    head: head && seen(head) ? {cls: [...head.classList].sort().join(' '), title: head.querySelector('h1')?.textContent || '', buttons: [...head.querySelectorAll('button')].filter(seen).map(b => b.getAttribute('aria-label')), h: px(head).h} : null,
    bar: bar && seen(bar) ? {tabs: [...bar.querySelectorAll('.u-ml-tab')].filter(seen).map(t => (t.querySelector('.u-ml-tab-text')?.textContent || t.textContent).trim()), w: px(bar).w, h: px(bar).h, centred: (() => { const b = bar.getBoundingClientRect(), p = pane.getBoundingClientRect(), l = p.left + pane.clientLeft, r = l + pane.clientWidth; return Math.abs((b.left - l) - (r - b.right)) <= 1; })()} : null,
    rows: rows.map(n => ({ml: n.classList.contains('u-ml-row'), inCard: !!n.closest('.u-ml-card'), parts: parts(n), h: px(n).h, face: px(n.querySelector('.u-av-wrap')).w})),
    marks: pane.querySelectorAll('.u-ml-dot').length,
    old: ['.u-fab', '#u-filters', '.u-seg', '.u-hc-row', '.u-netrow', '.u-settings-btn', '#u-fbar'].filter(q => [...pane.querySelectorAll(q)].some(seen)),
    split: document.documentElement.hasAttribute('data-split'), paneW: px(pane).w,
    thread: (() => { const t = document.querySelector('.u-pane-thread .u-thread-head'); return t && seen(t) ? (t.querySelector('h2, strong, .u-thread-name')?.textContent || t.textContent).trim() : null; })(),
    detail: document.getElementById('unified-inbox').dataset.detail || '', selected: [...pane.querySelectorAll('.u-person.selected')].map(n => n.querySelector('strong')?.textContent), selBg: [...pane.querySelectorAll('.u-person.selected')].map(n => getComputedStyle(n).backgroundColor),
    search: seen(pane.querySelector('input.u-search')), menu: (() => { const m = document.querySelector('.u-fmenu.open'); return m && seen(m) ? {...px(m), vw: innerWidth, vh: innerHeight} : null; })(),
    tools: window.__bar.tools,
  };
});
// What must match between every size: the list's parts and sizes, never the width of the window around it.
const shape = S => ({listLook: S.listLook, head: S.head, bar: S.bar, row: S.rows[0], rowsSame: S.rows.every(x => JSON.stringify(x) === JSON.stringify(S.rows[0])), marks: S.marks, old: S.old});
const shot = (r, name) => r.page.screenshot({path: path.join(out, name)});
const names = async r => (await look(r)).rows.length ? await r.frame().evaluate(() => [...(document.getElementById('u-pane-list') || document.getElementById('unified-inbox')).querySelectorAll('.u-list .u-person strong')].map(n => n.textContent)) : [];

(async () => {
  const browser = await chromium.launch({args: ['--no-sandbox']});
  try {
    const places = [['phone 393', {w: 393, shell: 'phone'}], ['phone 320', {w: 320, shell: 'phone'}], ['desktop 420', {w: 420, h: 760, shell: 'desktop'}], ['desktop 1200', {w: 1200, h: 760, shell: 'desktop'}]];
    if (process.env.SHOTS_ONLY === '1') {
      for (const [name, o] of places) {
        if (name === 'phone 320') continue;
        const r = await open(browser, o);
        if (o.w > 640) { await r.app.locator('.u-ml-row', {hasText: 'Maya Lin'}).click(); await r.page.waitForTimeout(900); }
        await shot(r, name.replace(' ', '-') + '.png'); await r.ctx.close();
      }
      console.log('one list: shots in', out); return;
    }
    let want = null;
    for (const [name, o] of places) {
      const r = await open(browser, o);
      if (o.w > 640) { await r.app.locator('.u-ml-row', {hasText: 'Maya Lin'}).click(); await r.page.waitForTimeout(900); } // a chat open beside the list
      const S = await look(r);
      await shot(r, name.replace(' ', '-') + '.png');
      const got = shape(S);
      if (!want) {
        // The phone's list as issues 640, 646, 655 and 663 left it.
        assert.ok(got.listLook, name + ': the Messages list look');
        assert.deepEqual([got.head?.title, got.head?.buttons, got.head?.h], ['Messages', ['Search', 'New message'], 56], name + ': Messages, Search, New message ' + JSON.stringify(got.head));
        assert.deepEqual([got.bar?.tabs, got.bar?.w, got.bar?.h, got.bar?.centred], [['All', 'Unread', 'Filter'], 288, 36, true], name + ': All · Unread · Filter ' + JSON.stringify(got.bar));
        assert.deepEqual(got.row, {ml: true, inCard: true, parts: '.u-av-wrap .u-avatar .u-net strong .u-snippet .u-when', h: 60, face: 48}, name + ': 60 px rows, 48 px faces');
        assert.ok(got.rowsSame && got.marks === 0 && !got.old.length, name + ': no row marks, nothing of the old list ' + JSON.stringify(got));
        want = got;
      } else assert.deepEqual(got, want, name + ': the same list as the phone at 393 px');
      assert.deepEqual(S.tools, o.w > 640 ? null : {own: true}, name + ': the own top bar stands in for Wizard\'s header on the list; an open chat gives it back');
      if (o.w > 640) {
        // Wide: list pane + chat side by side, and everything works from the list pane.
        assert.ok(S.split && S.thread && S.paneW < o.w / 2 && S.selected.join() === 'Maya Lin' && S.selBg.length === 1 && S.selBg[0] !== 'rgba(0, 0, 0, 0)', name + ': the chat beside the list, its row marked ' + JSON.stringify(S));
        await r.app.locator('.u-ml-row', {hasText: 'David Cooper'}).click(); await r.page.waitForTimeout(900);
        let X = await look(r);
        assert.ok(X.thread && X.selected.join() === 'David Cooper' && X.head && X.bar, name + ': switching chats keeps the list ' + JSON.stringify(X));
        await r.page.keyboard.press('Escape'); await r.page.waitForTimeout(700);
        X = await look(r);
        assert.ok(!X.thread && X.detail === 'none' && X.paneW === o.w && X.head && X.bar, name + ': Escape closes the chat, the list fills the window ' + JSON.stringify(X));
        await shot(r, 'desktop-1200-list.png');
        // n: Wizard's shell clicks the control that carries the key.
        await r.frame().evaluate(() => [...document.querySelectorAll('[data-wz-key="n"]')].find(n => n.getClientRects().length)?.click()); await r.page.waitForTimeout(700);
        X = await look(r);
        assert.ok(X.detail !== 'none' && X.paneW < o.w / 2 && X.head && X.bar, name + ': n opens New message beside the list ' + JSON.stringify(X));
        await r.page.keyboard.press('Escape'); await r.page.waitForTimeout(700);
        // Search from the list pane.
        await r.app.locator('.u-ml-search').click(); await r.page.waitForTimeout(500);
        assert.ok((await look(r)).search, name + ': Search opens in the list pane');
        await r.page.keyboard.press('Escape'); await r.page.waitForTimeout(500);
        if ((await look(r)).search) { await r.app.locator('.u-header .icon-button[aria-label="Close search"]').click(); await r.page.waitForTimeout(500); }
        // Unread and Filter from the list pane.
        await r.app.locator('.u-ml-tab[data-tab=unread]').click(); await r.page.waitForTimeout(500);
        assert.deepEqual((await names(r)).sort(), ['AXM production', 'Priya Shah', 'Wizard team'], name + ': Unread (the two chats opened above are read now)');
        await r.app.locator('.u-ml-pick').click(); await r.page.waitForTimeout(600);
        X = await look(r);
        assert.ok(X.menu && X.menu.t >= 0 && X.menu.b <= X.menu.vh && X.menu.l >= 0 && X.menu.r <= X.menu.vw && X.menu.w <= 360, name + ': the Filter list opens on screen, no wider than 360 px ' + JSON.stringify(X.menu));
        await shot(r, 'desktop-1200-filter.png');
        await r.app.locator('.u-fmenu .u-fm-row', {hasText: 'Medium'}).first().click(); await r.page.waitForTimeout(500);
        assert.deepEqual(await names(r), ['Mo Medium'], name + ': Medium from Filter');
        await r.app.locator('.u-ml-tab[data-tab=all]').click(); await r.page.waitForTimeout(500);
        // With a chat open the Filter list rises from the list pane's bar, inside the list pane (not over the chat).
        await r.app.locator('.u-ml-row', {hasText: 'Sam Ortiz'}).click(); await r.page.waitForTimeout(900);
        await r.app.locator('.u-ml-pick').click(); await r.page.waitForTimeout(600);
        X = await look(r);
        assert.ok(X.thread && X.menu && X.menu.l >= 0 && X.menu.r <= X.paneW, name + ': the Filter list stays over the list pane ' + JSON.stringify({menu: X.menu, pane: X.paneW}));
        await shot(r, 'desktop-1200-chat-filter.png');
        await r.page.keyboard.press('Escape'); await r.page.waitForTimeout(600); // the Filter list
        await r.page.keyboard.press('Escape'); await r.page.waitForTimeout(600); // the chat
        // The window narrows under the split line and widens again: the same list each time.
        await r.page.evaluate(() => { document.getElementById('app').style.width = '420px'; }); await r.page.waitForTimeout(900);
        assert.deepEqual(shape(await look(r)), want, name + ' -> 420: the same list after a resize');
        await r.page.evaluate(w => { document.getElementById('app').style.width = w + 'px'; }, o.w); await r.page.waitForTimeout(900);
        assert.deepEqual(shape(await look(r)), want, name + ' -> back: the same list after a resize');
      }
      assert.deepEqual(r.errors, [], name + ': no page errors'); await r.ctx.close();
    }
    console.log('one list: all checks passed; shots in', out);
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
