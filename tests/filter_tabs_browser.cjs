// Issue 807 (approved, always on): a + at the end of the All · Unread bar saves the filter on
// screen as the owner's own tab (up to 3), one tap applies it again, it lights up whenever that filter is on (also when
// picked from Wizard's Messages tile menu), its count follows Unread's rules, hold or right-click it for Rename, Move
// and Remove, and the tabs are kept on the box (a fresh page, as another device, shows them).
// Synthetic API only, no container: PLAYWRIGHT_MODULE=... node tests/filter_tabs_browser.cjs [outdir]
// SHOTS: after.png at 412 px in the outdir.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'filter-tabs-shots');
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


// The box: saved tabs outlive a page (a fresh page = another device).
const box = {tabs: [], posts: 0};

async function open(browser, {w = 412, h = 860, mobile = w < 600, barMenu = mobile}) {
  const ctx = await browser.newContext({viewport: {width: w, height: h}, deviceScaleFactor: 1, isMobile: mobile, hasTouch: mobile, colorScheme: 'dark'});
  await ctx.addInitScript(({skin, barMenu}) => {
    if (window === top) return;
    const noop = () => {};
    window.__menu = {items: null, fn: null}; window.__tabs = [];
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop},
      titlebar: {set: () => Promise.resolve(true)}, menu: {set: (items, fn) => { window.__menu = {items, fn}; return Promise.resolve(true); }},
      // Wizard's phone frame draws an app's tabs in its own bar: up to 5, taps only (wizard-ux app-services.js cleanTabs).
      tabs: {set: list => { window.__tabs.push(list); return list && list.length > 5 ? Promise.reject(new Error('Use up to 5 tabs')) : Promise.resolve(!!list); }}};
    const mark = () => {
      const r = document.documentElement; if (!r) return false;
      r.dataset.wzHosted = ''; r.dataset.colorScheme = skin.scheme; if (barMenu) r.dataset.wzBarMenu = '';
      for (const [k, v] of Object.entries(skin.tokens)) r.style.setProperty('--wz-' + k, v);
      return true;
    };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
  }, {skin: SKINS.nebula, barMenu});
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const ownKey = '11'.repeat(32), identity = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
  await page.route('https://messenger.test/**', async route => {
    const url = new URL(route.request().url()), p = url.pathname.slice(1), req = route.request();
    const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
    if (p === 'wizard.html') return route.fulfill({status: 200, contentType: 'text/html', body: `<!doctype html><html data-shell="phone"><meta name="viewport" content="width=device-width,initial-scale=1"><body style="margin:0;background:#0b0817"><iframe id="app" src="/" style="display:block;border:0;width:${w}px;height:${h}px"></iframe></body></html>`});
    if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
    if (p === 'api/unified/inbox-tabs') {
      if (req.method() === 'POST') { box.posts++; box.tabs = JSON.parse(req.postData()).tabs; assert.ok(box.tabs.length <= 3); }
      return ok({tabs: box.tabs, max: 3});
    }
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity});
    if (p === 'api/contacts') return ok({contacts: []});
    if (p === 'api/invites') return ok({invites: []});
    if (p === 'api/dms') return ok({dms: []});
    if (p === 'api/unified/connectors') return ok({providers: ['whatsapp', 'signal', 'telegram', 'line'].map(n => ({network: n, label: n, supported: true, state: 'connected'}))});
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
  await app.locator('.u-person', {hasText: 'Maya Lin'}).first().waitFor({timeout: 20000});
  await page.waitForTimeout(1200);
  return {ctx, page, app, frame, errors};
}
const bar = r => r.frame().evaluate(() => {
  const seen = n => !!n && n.getClientRects().length > 0 && !n.hidden && getComputedStyle(n).display !== 'none';
  const b = document.querySelector('.u-ml-tabs'), bb = b.getBoundingClientRect();
  return {w: bb.width, l: bb.left, r: bb.right, h: bb.height, vw: innerWidth, scrolls: b.scrollWidth > b.clientWidth + 1,
    coarse: matchMedia('(pointer: coarse)').matches,
    tabs: [...b.querySelectorAll('.u-ml-tab')].filter(seen).map(t => { const r = t.getBoundingClientRect(), x = t.querySelector('.u-ml-tab-text');
      return {tab: t.dataset.tab, text: x ? x.textContent : '', n: t.querySelector('.u-ml-tab-n:not([hidden])')?.textContent || '', on: t.classList.contains('on'), w: r.width, h: r.height, l: r.left, r: r.right, cut: !!x && x.scrollWidth > x.clientWidth + 1}; }),
    rows: [...document.querySelectorAll('.u-list .u-ml-row strong')].map(n => n.textContent)};
});
// What Messenger last handed Wizard's tab bar, and whether Messenger hid its own bar for it.
const frameTabs = r => r.frame().evaluate(() => { const l = window.__tabs[window.__tabs.length - 1]; return {handed: l ? l.map(t => t.id) : null, drawn: document.documentElement.hasAttribute('data-frame-tabs')}; });
const names = S => S.tabs.map(t => t.tab === 'add' ? '+' : t.text);
const tile = async (r, label) => r.frame().evaluate(label => { const it = window.__menu.items.find(i => i.label === label); if (!it) throw new Error('no tile item ' + label); window.__menu.fn({id: it.id}); }, label);
const tapTab = async (r, text) => { await r.app.locator('.u-ml-tabs .u-ml-tab', {hasText: text}).first().click(); await r.page.waitForTimeout(250); };
const plus = async r => { await r.app.locator('.u-ml-tabs .u-ml-add').click(); await r.page.waitForTimeout(350); };
const toastText = r => r.frame().evaluate(() => [...document.querySelectorAll('.u-toast')].map(t => t.textContent).join(' | '));
const longPress = (r, text) => r.frame().evaluate(async text => {
  const all = [...document.querySelectorAll('.u-ml-tabs .u-ml-own')], b = all.find(x => x.querySelector('.u-ml-tab-text').textContent === text);
  if (!b) throw new Error('no saved tab ' + text + ' in ' + JSON.stringify(all.map(x => x.textContent)));
  const bb = b.getBoundingClientRect();
  const o = {bubbles: true, pointerType: 'touch', isPrimary: true, clientX: bb.left + 10, clientY: bb.top + 10, button: 0};
  b.dispatchEvent(new PointerEvent('pointerdown', o)); await new Promise(res => setTimeout(res, 600)); b.dispatchEvent(new PointerEvent('pointerup', o));
}, text);
const menuItems = r => r.frame().evaluate(() => [...document.querySelectorAll('#u-overlay .u-act')].map(b => b.textContent));
const pickMenu = async (r, label) => { await r.app.locator('#u-overlay .u-act', {hasText: label}).first().click(); await r.page.waitForTimeout(350); };
const assertFits = (S, what) => {
  assert.ok(!S.scrolls, what + ': the bar scrolls sideways ' + JSON.stringify(S));
  assert.ok(S.l >= 0 && S.r <= S.vw + 0.5, what + ': the bar leaves the window ' + JSON.stringify(S));
  for (const t of S.tabs) assert.ok(t.l >= S.l - 0.5 && t.r <= S.r + 0.5, what + ': a tab is cut by the bar ' + JSON.stringify(t));
};

(async () => {
  const browser = await chromium.launch({args: ['--no-sandbox']});
  try {
    // 1. Phone (Wizard's tile menu): + ends the row; 44 px tall under a finger.
    let r = await open(browser, {});
    let S = await bar(r);
    assert.deepEqual(names(S), ['All', 'Unread', '+'], JSON.stringify(S));
    assert.deepEqual(await frameTabs(r), {handed: null, drawn: false}, "Messenger keeps its own bar (Wizard's takes 5 taps only)");
    assert.ok(S.coarse, 'phone context has a coarse pointer');
    for (const t of S.tabs) assert.ok(t.h >= 44, 'touch target ' + JSON.stringify(t));
    assert.ok(S.tabs[2].w >= 44);
    assertFits(S, 'on, empty');
    // + with only All on opens the Filter choices as "New tab"; picking the label Work saves it.
    await plus(r);
    const heads = await r.frame().evaluate(() => [...document.querySelectorAll('.u-fmenu .u-fm-ht')].map(h => h.textContent));
    assert.equal(heads[0], 'New tab: pick what it shows', JSON.stringify(heads));
    assert.ok(heads.includes('Networks') && heads.includes('Priority') && heads.includes('Type'), JSON.stringify(heads));
    await r.app.locator('.u-fmenu .u-fm-row', {hasText: 'Work'}).click(); await r.page.waitForTimeout(400);
    S = await bar(r);
    assert.deepEqual(names(S), ['All', 'Unread', 'Work', '+'], JSON.stringify(S));
    assert.ok(S.tabs[2].on, 'the new Work tab is lit');
    assert.deepEqual(S.rows, ['David Cooper']);
    // 2. The tile menu: WhatsApp + Unread, then + saves "WhatsApp · Unread" (named from its parts).
    await tapTab(r, 'All');
    await tile(r, 'WhatsApp'); await r.page.waitForTimeout(200); await tile(r, 'Unread'); await r.page.waitForTimeout(600);
    S = await bar(r); assert.ok(S.tabs.find(t => t.tab === 'unread').on, JSON.stringify(S));
    await plus(r);
    S = await bar(r);
    assert.deepEqual(names(S), ['All', 'Unread', 'Work', 'WhatsApp · Unread', '+'], JSON.stringify(S));
    const wa = S.tabs[3];
    assert.ok(wa.on && !S.tabs[1].on, 'saved tab lit, Unread not ' + JSON.stringify(S));
    assert.equal(wa.n, '2', 'its count: unread WhatsApp chats that ping (David Cooper, Wizard team)');
    assert.match(await toastText(r), /Saved “WhatsApp · Unread” as a tab/);
    // Tap All, then the new tab: only unread WhatsApp chats show.
    await tapTab(r, 'All'); S = await bar(r); assert.ok(S.rows.includes('Sam Ortiz') && S.rows.includes('Maya Lin'));
    await tapTab(r, 'WhatsApp · Unread'); S = await bar(r);
    assert.deepEqual([...S.rows].sort(), ['David Cooper', 'Wizard team'], JSON.stringify(S.rows));
    assert.ok(S.tabs[3].on);
    // 6. A matching pick from the tile menu lights the saved tab.
    await tapTab(r, 'All');
    await tile(r, 'Unread'); await r.page.waitForTimeout(200); await tile(r, 'WhatsApp'); await r.page.waitForTimeout(600);
    S = await bar(r); assert.ok(S.tabs[3].on && !S.tabs[1].on, 'tile-menu pick lights the saved tab ' + JSON.stringify(S));
    // A third tab: Medium (its count never pings: Mo Medium's unread does not count).
    await tapTab(r, 'All'); await tile(r, 'Medium'); await r.page.waitForTimeout(600); await plus(r);
    S = await bar(r);
    assert.deepEqual(names(S), ['All', 'Unread', 'Work', 'WhatsApp · Unread', 'Medium', '+'], JSON.stringify(S));
    assert.equal(S.tabs[4].n, '', 'Medium never pings');
    assertFits(S, 'three tabs at 412');
    assert.deepEqual(await frameTabs(r), {handed: null, drawn: false});
    assert.ok(!S.tabs.find(t => t.text === 'Work').cut && !S.tabs.find(t => t.text === 'Medium').cut, 'short names stay whole ' + JSON.stringify(S));
    // 4. At the cap + explains the limit and saves nothing.
    await tapTab(r, 'All'); await tile(r, 'Groups'); await r.page.waitForTimeout(600); await plus(r);
    assert.match(await toastText(r), /Up to 3 tabs/);
    assert.equal(box.tabs.length, 3);
    // 3. Long-press: Rename, Move left/right, Remove.
    await longPress(r, 'WhatsApp · Unread'); await r.page.waitForTimeout(600);
    assert.deepEqual(await menuItems(r), ['Rename', 'Move left', 'Move right', 'Remove']);
    await pickMenu(r, 'Rename');
    await r.app.locator('#u-overlay input').fill('WA unread'); await r.app.locator('#u-overlay button[type=submit]').click(); await r.page.waitForTimeout(400);
    S = await bar(r); assert.deepEqual(names(S), ['All', 'Unread', 'Work', 'WA unread', 'Medium', '+']);
    await longPress(r, 'WA unread'); await r.page.waitForTimeout(600); await pickMenu(r, 'Move left');
    S = await bar(r); assert.deepEqual(names(S), ['All', 'Unread', 'WA unread', 'Work', 'Medium', '+']);
    await longPress(r, 'Work'); await r.page.waitForTimeout(600); await pickMenu(r, 'Move right');
    S = await bar(r); assert.deepEqual(names(S), ['All', 'Unread', 'WA unread', 'Medium', 'Work', '+']);
    await longPress(r, 'Medium'); await r.page.waitForTimeout(600); await pickMenu(r, 'Remove');
    S = await bar(r); assert.deepEqual(names(S), ['All', 'Unread', 'WA unread', 'Work', '+']);
    assert.deepEqual(box.tabs.map(t => t.name), ['WA unread', 'Work']);
    await tapTab(r, 'All'); await tile(r, 'Groups'); await r.page.waitForTimeout(600); await plus(r);
    await tapTab(r, 'All'); await r.page.waitForTimeout(600);
    S = await bar(r); assert.ok(S.tabs.every(t => !t.cut), 'three short tabs stay whole at 412 ' + JSON.stringify(S));
    await r.page.screenshot({path: path.join(out, 'after.png')});
    assert.deepEqual(r.errors, []); await r.ctx.close();

    // 5. Another device / a reload: the tabs come from the box.
    r = await open(browser, {w: 320, h: 700});
    S = await bar(r);
    assert.deepEqual(names(S), ['All', 'Unread', 'WA unread', 'Work', 'Groups', '+'], JSON.stringify(S));
    assertFits(S, 'three tabs at 320');
    await r.page.screenshot({path: path.join(out, 'narrow.png')});
    await r.ctx.close();

    // Desktop (mouse, Filter ▴ shown): the same row, right-click opens the tab's menu.
    r = await open(browser, {w: 1200, h: 800});
    S = await bar(r);
    assert.deepEqual(names(S), ['All', 'Unread', 'WA unread', 'Work', 'Groups', 'Filter', '+'], JSON.stringify(S));
    assertFits(S, 'desktop');
    assert.ok(S.tabs.every(t => !t.cut || t.tab === 'filter'), 'room enough on a desktop: no name cut ' + JSON.stringify(S));
    await r.page.screenshot({path: path.join(out, 'desktop.png')});
    await r.app.locator('.u-ml-own', {hasText: 'Work'}).click({button: 'right'}); await r.page.waitForTimeout(300);
    assert.deepEqual(await menuItems(r), ['Rename', 'Move left', 'Move right', 'Remove']);
    await r.page.keyboard.press('Escape');
    assert.deepEqual(r.errors, []); await r.ctx.close();

    // Issue 952: with a saved tab on screen and room for another, + opens New tab (no "already a tab"); Groups joins
    // Direct, which stays once. At the cap + still explains the limit; an unsaved filter is still saved at once.
    for (const size of [{}, {w: 1440, h: 900}, {w: 900, h: 800}]) {
      box.tabs = [];
      r = await open(browser, size);
      const add = r.app.locator('.u-ml-tabs .u-ml-add');
      await tile(r, 'Direct'); await r.page.waitForTimeout(600); await plus(r);
      S = await bar(r); assert.ok(names(S).includes('Direct'), JSON.stringify(names(S)));
      assert.equal(await r.frame().evaluate(() => !!document.querySelector('.u-fmenu')), false, 'an unsaved filter is saved at once');
      await r.page.waitForTimeout(2800);
      await plus(r);
      assert.equal(await add.getAttribute('aria-expanded'), 'true', '+ on a saved tab opens the New tab menu ' + await toastText(r));
      assert.doesNotMatch(await toastText(r), /already a tab/);
      const menu = await r.frame().evaluate(() => ({heads: [...document.querySelectorAll('.u-fmenu .u-fm-ht')].map(h => h.textContent), saves: document.querySelectorAll('.u-fmenu .u-fm-save').length}));
      assert.equal(menu.heads[0], 'New tab: pick what it shows', JSON.stringify(menu));
      assert.equal(menu.saves, 0, 'no "Save Direct as a tab" row for a tab that is already saved');
      await r.app.locator('.u-fmenu .u-fm-row', {hasText: 'Groups'}).click(); await r.page.waitForTimeout(500);
      S = await bar(r);
      assert.deepEqual(names(S).filter(n => n === 'Direct' || n === 'Groups'), ['Direct', 'Groups'], JSON.stringify(names(S)));
      assert.deepEqual(box.tabs.map(t => t.name), ['Direct', 'Groups']);
      assert.ok(S.tabs.find(t => t.text === 'Groups').on, 'the new Groups tab is lit');
      if (!size.w) await r.page.screenshot({path: path.join(out, 'saved-plus.png')});
      // A third, then + on a saved tab at the cap: the limit, nothing saved.
      await tile(r, 'Medium'); await r.page.waitForTimeout(600); await plus(r);
      assert.equal(box.tabs.length, 3);
      await r.page.waitForTimeout(2800);
      await tapTab(r, 'Direct'); await plus(r);
      assert.match(await toastText(r), /Up to 3 tabs/);
      assert.equal(await add.getAttribute('aria-expanded'), 'false');
      assert.equal(box.tabs.length, 3);
      assert.deepEqual(r.errors, []); await r.ctx.close();
    }
    console.log('filter tabs: all asks hold; shots in ' + out);
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
