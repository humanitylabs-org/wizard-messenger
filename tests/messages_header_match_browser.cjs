// Issue 663 (bug, always on): the phone Messages header matches the Agents (Wizard chats) title bar: an 18 px title in
// the same weight and line height, Search and New message as 40 x 40 px targets with 20 x 20 px glyphs, the bar 56 px
// tall and both actions on the Agents actions' row (centre 30 px from the top, 2 px apart, 8 px from the right edge).
// Search and New message still open the same controls; nothing clips or overlaps at 320 and 393 px.
// Synthetic API only, no container: PLAYWRIGHT_MODULE=... node tests/messages_header_match_browser.cjs [outdir]
// UX_DIR=<wizard-ux checkout> also renders the real Agents bar (web/core/chats-title-bar.css) and compares with it.
// SHOTS_ONLY=1 takes the 412 px shot only.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'messages-row-counts-shots');
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.png': 'image/png'};
const now = Date.now(), min = 60e3;
const base = (id, name, net, text, unread, ago, extra = {}) => ({id, display_name: name, avatar: null, identities: [{id: id + '-i', network: net, kind: 'person', label: name}], labels: [], unread, unread_mentions: 0, muted: false, low_priority: false, last: {text, timestamp: now - ago * min, outgoing: false}, language: '', peer_read_ts: 0, ...extra});
const group = (id, name, net, text, unread, ago, extra = {}) => ({...base(id, name, net, text, unread, ago, extra), identities: [{id: id + '-i', network: net, kind: 'group', label: name}]});
const LONG_NAME = 'Elena Park with a really long name that goes on and on', LONG_TEXT = 'Sounds good, and a long message that has to end before the time does';
const PEOPLE = [base('david', 'David Cooper', 'whatsapp', 'Can you send the invoice today?', 2, 9, {labels: ['Work']}), base('maya', 'Maya Lin', 'signal', 'Are we still on for Saturday?', 1, 24), base('big', 'Busy Group Chat with a long name too', 'telegram', 'So many messages in here that the preview has to stop early', 150, 30),
  base('priya', 'Priya Shah', 'telegram', 'Thanks, got it', 1, 180, {muted: true}), base('sam', 'Sam Ortiz', 'whatsapp', 'See you then', 0, 300),
  base('elena', LONG_NAME, 'line', LONG_TEXT, 0, 3000), base('mo', 'Mo Medium', 'telegram', 'Medium one', 1, 400, {medium_priority: true}),
  base('lou', 'Lou Low', 'signal', 'Low one', 2, 500, {low_priority: true})];
const GROUPS = [group('wt', 'Wizard team', 'whatsapp', 'Release notes are up', 3, 41), group('axm', 'AXM production', 'telegram', 'Samples shipped this morning', 1, 120, {unread_mentions: 1})];
const LABELS = ['Family', 'Work'];
const SKINS = {
  nebula: {scheme: 'dark', tokens: {canvas: 'transparent', base: '#0b0817', surface: 'color-mix(in srgb, #f3efff 6%, transparent)', 'surface-raised': 'color-mix(in srgb, #f3efff 10%, transparent)', text: '#f3efff', 'text-secondary': '#b9b0d8', 'text-muted': '#7d74a3', border: 'rgba(205,190,255,.24)', accent: '#b99bff', 'on-accent': '#0b0817', 'font-ui': 'Roboto, system-ui, sans-serif'}},
  light: {scheme: 'light', tokens: {canvas: 'transparent', base: '#f6f3ec', surface: 'color-mix(in srgb, #1d1b17 6%, transparent)', 'surface-raised': 'color-mix(in srgb, #1d1b17 10%, transparent)', text: '#1d1b17', 'text-secondary': '#4a463e', 'text-muted': '#7a7468', border: 'rgba(60,50,30,.18)', accent: '#6b4bd8', 'on-accent': '#fffdf8', 'font-ui': 'Roboto, system-ui, sans-serif'}},
  // A wide fallback font (a box or phone without Roboto): every label must still be whole at 320 px.
  wide: {scheme: 'light', tokens: {canvas: 'transparent', base: '#f6f3ec', surface: 'color-mix(in srgb, #1d1b17 6%, transparent)', 'surface-raised': 'color-mix(in srgb, #1d1b17 10%, transparent)', text: '#1d1b17', 'text-secondary': '#4a463e', 'text-muted': '#7a7468', border: 'rgba(60,50,30,.18)', accent: '#6b4bd8', 'on-accent': '#fffdf8', 'font-ui': '"DejaVu Sans", Verdana, sans-serif'}},
};

async function open(browser, {w = 393, h = 776, shell = 'phone', skin = 'nebula', folded = false, unread = null}) {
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
    if (p === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: []})});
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

// The Agents title bar as wizard-ux draws it (web/core/chats-title-bar.css, the list's .ch-tbar), measured the same way.
// Without UX_DIR the numbers come from that file (issue 663 measured the same on a phone).
const AGENTS = {height: 56, title: {size: 18, line: 21.6, weight: '600', mid: 30}, button: {w: 40, h: 40, svg: 20, mid: 30, gap: 2, right: 8}};
async function agentsBar(browser, w) {
  const dir = process.env.UX_DIR; if (!dir) return null;
  const css = fs.readFileSync(path.join(dir, 'web/core/chats-title-bar.css'), 'utf8');
  const ctx = await browser.newContext({viewport: {width: w, height: 200}, deviceScaleFactor: 1});
  const page = await ctx.newPage(), svg = '<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/></svg>';
  await page.setContent(`<!doctype html><style>:root{--wz-font-ui:Roboto,system-ui,sans-serif}body{margin:0;font-family:var(--wz-font-ui)}button{font:inherit}</style><style>${css}</style>
    <div class="ch-list"><div class="ch-top ch-tbar"><h1 class="ch-tbar-t"><span>Agents</span></h1><button class="ch-tbar-b">${svg}</button><button class="ch-tbar-b">${svg}</button></div></div>`);
  const m = await page.evaluate(() => {
    const bar = document.querySelector('.ch-tbar').getBoundingClientRect(), t = document.querySelector('.ch-tbar-t'), cs = getComputedStyle(t), tb = t.getBoundingClientRect();
    const bs = [...document.querySelectorAll('.ch-tbar-b')].map(b => { const r = b.getBoundingClientRect(), s = b.querySelector('svg').getBoundingClientRect(); return {l: r.left, r: r.right, w: r.width, h: r.height, mid: r.top + r.height / 2 - bar.top, svg: s.width}; });
    return {height: bar.height, title: {size: parseFloat(cs.fontSize), line: parseFloat(cs.lineHeight), weight: cs.fontWeight, mid: tb.top + tb.height / 2 - bar.top},
      button: {w: bs[0].w, h: bs[0].h, svg: bs[0].svg, mid: bs[0].mid, gap: bs[1].l - bs[0].r, right: innerWidth - bs[1].r}};
  });
  await ctx.close(); return m;
}
const look = r => r.frame().evaluate(() => {
  const head = document.querySelector('.u-ml-head'); if (!head) return null;
  const hb = head.getBoundingClientRect(), t = head.querySelector('.u-ml-title'), cs = getComputedStyle(t), tb = t.getBoundingClientRect(), name = head.querySelector('.u-ml-name');
  const bs = [...head.querySelectorAll('.u-ml-actions > button')].map(b => { const r = b.getBoundingClientRect(), s = b.querySelector('svg').getBoundingClientRect();
    return {label: b.getAttribute('aria-label'), l: r.left, r: r.right, t: r.top, b: r.bottom, w: r.width, h: r.height, mid: r.top + r.height / 2 - hb.top, svg: {w: s.width, h: s.height, l: s.left, r: s.right, t: s.top, b: s.bottom}}; });
  return {mark: document.documentElement.hasAttribute('data-messages-list'), vw: innerWidth, height: hb.height, top: hb.top,
    title: {text: name.textContent, size: parseFloat(cs.fontSize), line: parseFloat(cs.lineHeight), weight: cs.fontWeight, mid: tb.top + tb.height / 2 - hb.top, r: name.getBoundingClientRect().right, cut: name.scrollWidth > name.clientWidth},
    buttons: bs, firstRow: document.querySelector('.u-ml-row')?.getBoundingClientRect().top ?? null, sheet: document.querySelector('#u-overlay .u-sheet h2')?.textContent || '',
    view: document.getElementById('unified-inbox').dataset.view, search: !!document.querySelector('#unified-inbox input.u-search')};
});
const shot = (r, name) => r.page.screenshot({path: path.join(out, name), clip: {x: 0, y: 0, width: r.w, height: 360}});
const near = (a, b, d = 0.6) => Math.abs(a - b) <= d;

(async () => {
  const browser = await chromium.launch({args: ['--no-sandbox']});
  try {
    if (process.env.SHOTS_ONLY) {
      const r = await open(browser, {w: 412, h: 915}); r.w = 412; await shot(r, 'header-412.png'); await r.ctx.close();
      console.log('shots in', out); return;
    }
    for (const skin of ['nebula', 'light', 'wide']) for (const w of [320, 393, 412]) {
      const tag = `${skin} ${w}:`, A = (await agentsBar(browser, w)) || AGENTS;
      const r = await open(browser, {w, skin, h: 852}); r.w = w; const S = await look(r);
      assert.ok(S && S.mark, tag + ' phone Messages list');
      if (skin === 'nebula') await shot(r, `header-${w}.png`);
      const t = tag + ' ' + JSON.stringify(S) + ' agents ' + JSON.stringify(A);
      // The bar: 56 px tall, like Agents.
      assert.ok(near(S.height, 56) && near(A.height, 56), t + ' 56 px bar');
      // The title: Agents' size, line height and weight, on Agents' vertical centre.
      assert.equal(S.title.text, 'Messages');
      assert.ok(near(S.title.size, A.title.size) && near(S.title.line, A.title.line) && S.title.weight === String(A.title.weight), t + ' title type');
      assert.ok(near(S.title.mid, A.title.mid, 1), t + ' title on the Agents row');
      assert.ok(!S.title.cut, t + ' title whole');
      // Search and New message: 40 x 40 targets with 20 x 20 glyphs, on the Agents actions' row, 2 px apart, 8 px from the edge.
      assert.deepEqual(S.buttons.map(b => b.label), ['Search', 'New message'], tag + ' the same two actions');
      for (const b of S.buttons) {
        assert.ok(near(b.w, A.button.w) && near(b.h, A.button.h), t + ' ' + b.label + ' 40 x 40');
        assert.ok(near(b.svg.w, A.button.svg) && near(b.svg.h, A.button.svg), t + ' ' + b.label + ' 20 x 20 glyph');
        assert.ok(near(b.mid, A.button.mid, 1), t + ' ' + b.label + ' on the Agents actions row');
        assert.ok(b.svg.l >= b.l && b.svg.r <= b.r && b.svg.t >= b.t && b.svg.b <= b.b && b.r <= w, t + ' ' + b.label + ' glyph inside, nothing clipped');
      }
      const [find, fresh] = S.buttons;
      assert.ok(near(fresh.l - find.r, A.button.gap, 1) && near(w - fresh.r, A.button.right, 1), t + ' Agents spacing');
      assert.ok(S.title.r <= find.l, t + ' title and actions do not overlap');
      assert.ok(S.firstRow != null && S.firstRow >= S.top + S.height - 0.5, t + ' list starts under the bar');
      assert.deepEqual(r.errors, [], tag + ' no page errors');
      // Search still opens the search field; New message still opens New chat.
      if (skin === 'nebula') {
        await r.app.locator('.u-ml-head [aria-label=Search]').click(); await r.page.waitForTimeout(500);
        const X = await r.frame().evaluate(() => ({view: document.getElementById('unified-inbox').dataset.view, field: !!document.querySelector('#unified-inbox input.u-search')}));
        assert.ok(X.view === 'search' && X.field, tag + ' Search opens the search field ' + JSON.stringify(X));
        await r.ctx.close();
        const n = await open(browser, {w, skin, h: 852});
        await n.app.locator('.u-ml-compose').click(); await n.page.waitForTimeout(700);
        assert.equal(await n.frame().evaluate(() => document.querySelector('#u-overlay .u-sheet h2')?.textContent || ''), 'New chat', tag + ' New message opens New chat');
        await n.ctx.close();
      } else await r.ctx.close();
    }
    console.log('messages header match: all checks passed; shots in', out);
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
