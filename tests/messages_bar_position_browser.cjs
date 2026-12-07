// Issue 689: on a phone the Messages All · Unread N · Filter bar sits where Agents' Inbox · Sent bar sits: 25 px over the
// bottom of the app's frame and 36 px tall (wizard-ux core/phone-sections.css .ch-pbar), right above Wizard's phone bar,
// also on a phone with a bottom safe area (Robert's phone: the frame read the inset and the bar rose by it a second
// time). It keeps that place with zero rows, one row and a scrolling list; on its own in a browser it still clears the
// safe area. The bar is 288 px and the active Unread keeps at least 12 px either side of `Unread N` (0, one, two digits).
// Synthetic API only, no container: PLAYWRIGHT_MODULE=... node tests/messages_bar_position_browser.cjs [outdir]
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'messages-bar-position-shots');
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


const SAFE = 34, PHONE_BAR = 80;
async function open(browser, {w = 393, h = 852, safe = 0, framed = true, rows = 'many', skin = 'nebula', unread = null}) {
  const ctx = await browser.newContext({viewport: {width: w, height: h}, deviceScaleFactor: 1, isMobile: true, hasTouch: true, colorScheme: SKINS[skin].scheme});
  await ctx.addInitScript(({skin}) => {
    if (window === top && location.pathname === '/wizard.html') return; // the stand-in Wizard page
    const noop = () => {};
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: () => Promise.resolve(true)},
      titlebar: {set: () => Promise.resolve(true)}};
    const mark = () => {
      const r = document.documentElement; if (!r) return false;
      r.dataset.wzHosted = ''; r.dataset.colorScheme = skin.scheme;
      for (const [k, v] of Object.entries(skin.tokens)) r.style.setProperty('--wz-' + k, v);
      return true;
    };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
  }, {skin: SKINS[skin]});
  const page = await ctx.newPage(), errors = [];
  if (safe) { const cdp = await ctx.newCDPSession(page); await cdp.send('Emulation.setSafeAreaInsetsOverride', {insets: {top: 0, left: 0, right: 0, bottom: safe}}); }
  page.on('pageerror', e => errors.push(e.message));
  const ownKey = '11'.repeat(32), identity = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
  let people = rows === 'none' ? [] : rows === 'one' ? PEOPLE.slice(1, 2) : [...PEOPLE, ...Array.from({length: 14}, (_, i) => base('x' + i, 'Extra ' + i, 'signal', 'Hello ' + i, 0, 600 + i))];
  let groups = rows === 'many' ? GROUPS : [];
  if (unread === 0) { people = people.map(p => ({...p, unread: 0, unread_mentions: 0})); groups = groups.map(p => ({...p, unread: 0, unread_mentions: 0})); }
  if (unread === 12) people = [...people, ...Array.from({length: 8}, (_, i) => base('u' + i, 'Unread ' + i, 'signal', 'Hi ' + i, 1, 700 + i))];
  // The stand-in phone shell: the app's frame ends on Wizard's phone bar, which itself keeps the screen's safe area clear.
  const shellPage = `<!doctype html><html data-shell="phone"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><body style="margin:0;height:100vh;display:flex;flex-direction:column;background:${SKINS[skin].tokens.base}">`
    + `<iframe id="app" src="/" style="display:block;border:0;width:100%;flex:1 1 auto"></iframe><nav id="phonebar" style="flex:none;height:${PHONE_BAR}px;padding-bottom:env(safe-area-inset-bottom);background:#222"></nav></body></html>`;
  await page.route('https://messenger.test/**', async route => {
    const url = new URL(route.request().url()), p = url.pathname.slice(1);
    const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
    if (p === 'wizard.html') return route.fulfill({status: 200, contentType: 'text/html', body: shellPage});
    if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
    if (p === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: []})});
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity});
    if (p === 'api/contacts') return ok({contacts: []});
    if (p === 'api/invites') return ok({invites: []});
    if (p === 'api/dms') return ok({dms: []});
    if (p === 'api/unified/connectors') return ok({providers: ['whatsapp', 'signal', 'telegram', 'line'].map(n => ({network: n, label: n, supported: true, state: 'connected'}))});
    if (p === 'api/unified/people') return ok({people, seq: 5});
    if (p === 'api/unified/groups') return ok({groups, seq: 5});
    if (p === 'api/unified/labels') return ok({labels: [], rev: 1});
    if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
    if (p.startsWith('api/')) return ok({});
    const file = path.join(root, p || 'index.html');
    if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
  });
  await page.goto(framed ? 'https://messenger.test/wizard.html' : 'https://messenger.test/');
  const frame = () => framed ? page.frames().find(f => f !== page.mainFrame()) : page.mainFrame();
  await page.waitForFunction(() => true);
  for (let i = 0; i < 100 && !(frame() && await frame().evaluate(() => !!document.querySelector('.u-ml-tabs')).catch(() => false)); i++) await page.waitForTimeout(200);
  await page.waitForTimeout(1200); // layout settles
  await frame().evaluate(() => document.fonts.ready);
  return {ctx, page, frame, errors, framed};
}

const look = r => r.frame().evaluate(() => {
  const box = n => { const b = n.getBoundingClientRect(); return {l: b.left, r: b.right, t: b.top, b: b.bottom, w: b.width, h: b.height}; };
  const bar = document.querySelector('.u-ml-tabs'), list = document.querySelector('.u-ml-list'), rows = [...document.querySelectorAll('.u-ml-row')];
  const un = document.querySelector('.u-ml-tab[data-tab=unread]'), rg = document.createRange(); rg.selectNodeContents(un); const c = rg.getBoundingClientRect(), u = un.getBoundingClientRect();
  const last = rows.at(-1);
  if (list) list.scrollTop = list.scrollHeight;
  const lastAfter = last && last.getBoundingClientRect();
  return {vh: innerHeight, vw: innerWidth, bar: box(bar), rows: rows.length, scrolls: !!list && list.scrollHeight > list.clientHeight + 1,
    tabs: [...document.querySelectorAll('.u-ml-tab')].map(t => ({tab: t.dataset.tab, text: t.textContent, cut: t.scrollWidth > t.clientWidth + 1, on: t.classList.contains('on'), w: t.getBoundingClientRect().width})),
    unread: {text: un.textContent, padL: c.left - u.left, padR: u.right - c.right, w: u.width}, lastBottom: lastAfter ? lastAfter.bottom : null};
});
const frameBox = r => r.framed ? r.page.evaluate(() => { const b = document.getElementById('app').getBoundingClientRect(), n = document.getElementById('phonebar').getBoundingClientRect(); return {top: b.top, bottom: b.bottom, barTop: n.top}; }) : null;
const shot = (r, name) => r.page.screenshot({path: path.join(out, name)});

(async () => {
  const browser = await chromium.launch({args: ['--no-sandbox']});
  try {
    // 1-2. 25 px over the frame's bottom, 36 px tall, with and without a bottom safe area, for 0, 1 and many rows.
    for (const w of [393, 320]) for (const safe of [0, SAFE]) for (const rows of ['none', 'one', 'many']) {
      const r = await open(browser, {w, safe, rows}), S = await look(r), F = await frameBox(r), tag = `${w} safe ${safe} rows ${rows}:`;
      assert.equal(Math.round(S.bar.h), 36, tag + ' 36 px tall');
      assert.ok(Math.abs((S.vh - S.bar.b) - 25) <= 0.5, tag + ' 25 px over the frame bottom, like Agents ' + JSON.stringify({vh: S.vh, bar: S.bar}));
      assert.ok(Math.abs(F.bottom - F.barTop) <= 0.5 && F.top + S.bar.b <= F.barTop - 24, tag + ' above the phone bar ' + JSON.stringify(F));
      assert.ok(Math.abs(S.bar.l - (S.vw - S.bar.r)) <= 1 && Math.round(S.bar.w) === 288, tag + ' centred 288 px ' + JSON.stringify(S.bar));
      if (rows === 'none') assert.equal(S.rows, 0, tag + ' empty list');
      if (rows === 'one') assert.equal(S.rows, 1, tag + ' one row');
      if (rows === 'many') { assert.ok(S.scrolls, tag + ' the list scrolls'); assert.ok(S.lastBottom <= S.bar.t, tag + ' the last row scrolls clear of the bar ' + JSON.stringify(S)); }
      assert.deepEqual(r.errors, [], tag + ' no page errors');
      if (w === 393 && rows === 'many') await shot(r, `framed-${w}-safe${safe}.png`);
      await r.ctx.close();
    }
    // 4. On its own in a browser the bar still clears the screen's safe area.
    {
      const r = await open(browser, {framed: false, safe: SAFE}), S = await look(r);
      assert.ok(Math.abs((S.vh - S.bar.b) - (25 + SAFE)) <= 0.5, 'standalone: 25 px over the safe area ' + JSON.stringify(S.bar));
      await shot(r, 'standalone-safe.png'); await r.ctx.close();
    }
    // 3. Unread 0, one digit and two digits: whole, with at least 12 px either side, symmetric within 1 px.
    for (const skin of ['nebula', 'wide']) for (const w of [393, 320]) for (const [unread, want] of [[0, 'Unread0'], [null, 'Unread4'], [12, 'Unread12']]) {
      const r = await open(browser, {w, skin, unread}); await r.frame().locator('.u-ml-tab[data-tab=unread]').click(); await r.page.waitForTimeout(400);
      const S = await look(r), tag = `${skin} ${w} ${want}:`;
      assert.equal(S.unread.text, want, tag + ' label');
      assert.ok(S.tabs.find(t => t.tab === 'unread').on, tag + ' Unread active');
      assert.ok(S.tabs.every(t => !t.cut), tag + ' nothing clipped ' + JSON.stringify(S.tabs));
      assert.ok(S.unread.padL >= 12 && S.unread.padR >= 12 && Math.abs(S.unread.padL - S.unread.padR) <= 1, tag + ' roomy, symmetric ' + JSON.stringify(S.unread));
      if (skin === 'nebula' && w === 393) await shot(r, `unread-active-${want}.png`);
      await r.ctx.close();
    }
    console.log('messages bar position: all checks passed; shots in', out);
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
