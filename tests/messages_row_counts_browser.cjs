// Issue 662 (switch messages-row-counts): on the phone Messages list each unread chat shows its own unread-message
// number at the right of the preview line (99+ above 99, grey for muted/Medium/Low); read rows keep that space empty.
// Switch off: no row counts at all. The title, Unread N, phone-bar badge and no row marks stay as they are.
// Synthetic API only, no container: PLAYWRIGHT_MODULE=... node tests/messages_row_counts_browser.cjs [outdir]
// SHOTS_ONLY=1 takes the 412 px off/on shots only.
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

async function open(browser, {w = 393, h = 776, shell = 'phone', skin = 'nebula', folded = false, unread = null, counts = false}) {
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
    if (p === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: [{id: 'messages-row-counts', name: 'Unread counts on chat rows', on: counts, default: false, issues: ['humanitylabs-org/wizard-messenger#662']}]})});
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
  const box = n => { const b = n.getBoundingClientRect(); return {l: b.left, r: b.right, t: b.top, b: b.bottom, w: b.width, h: b.height}; };
  const rows = [...document.querySelectorAll('.u-list .u-ml-row')].filter(seen).map(n => {
    const name = n.querySelector('strong'), msg = n.querySelector('.u-snippet'), time = n.querySelector('.u-when'), c = n.querySelector('.u-ml-count');
    return {name: name.textContent.trim(), row: box(n), msg: box(msg), time: time ? box(time) : null, timeCut: time ? time.scrollWidth > time.clientWidth : false,
      count: c && seen(c) ? {...box(c), text: c.textContent, muted: c.classList.contains('muted'), cut: c.scrollWidth > c.clientWidth + 0.5, bg: getComputedStyle(c).backgroundColor} : null,
      bottom: box(n.querySelector('.u-chat-bottom')), msgEllipsis: getComputedStyle(msg).textOverflow};
  });
  const head = document.querySelector('.u-ml-head');
  return {mark: document.documentElement.hasAttribute('data-messages-list'), vw: innerWidth, rows, counts: document.querySelectorAll('.u-ml-count').length,
    title: head?.querySelector('.u-ml-name')?.textContent, buttons: head ? [...head.querySelectorAll('button')].map(b => b.getAttribute('aria-label')) : [],
    tabs: [...document.querySelectorAll('.u-ml-tab')].map(t => t.textContent), unreadLabel: document.querySelector('.u-ml-tab[data-tab=unread]')?.getAttribute('aria-label') || '',
    dots: document.querySelectorAll('.u-ml-dot').length, badge: window.__badge};
});
const shot = (r, name) => r.page.screenshot({path: path.join(out, name)});
const WANT = {'David Cooper': ['2', false], 'Maya Lin': ['1', false], 'Busy Group Chat with a long name too': ['99+', false], 'Wizard team': ['3', false], 'AXM production': ['1', false],
  'Priya Shah': ['1', true], 'Mo Medium': ['1', true], 'Lou Low': ['2', true]};

(async () => {
  const browser = await chromium.launch({args: ['--no-sandbox']});
  try {
    if (process.env.SHOTS_ONLY) {
      for (const counts of [false, true]) { const r = await open(browser, {w: 412, h: 915, counts}); await shot(r, counts ? 'row-counts-on-412.png' : 'row-counts-off-412.png'); await r.ctx.close(); }
      console.log('shots in', out); return;
    }
    const keep = S => JSON.stringify({title: S.title, buttons: S.buttons, tabs: S.tabs, unreadLabel: S.unreadLabel, dots: S.dots, badge: S.badge, names: S.rows.map(x => x.name), heights: S.rows.map(x => Math.round(x.row.h))});
    for (const skin of ['nebula', 'light', 'wide']) for (const w of [320, 360, 393, 412]) {
      const tag = `${skin} ${w}:`;
      const off = await open(browser, {w, skin, h: 915}), O = await look(off);
      assert.ok(O.mark, tag + ' phone Messages list');
      assert.equal(O.counts, 0, tag + ' switch off: no row counts');
      if (w === 412) await shot(off, `off-${skin}-412.png`);
      assert.deepEqual(off.errors, [], tag + ' no page errors (off)'); await off.ctx.close();
      const on = await open(browser, {w, skin, h: 915, counts: true}), S = await look(on);
      if (w === 412 || w === 320) await shot(on, `on-${skin}-${w}.png`);
      // Unchanged: title without a count, Search + New message, Unread N, the same phone-bar badge, no row marks, row heights.
      assert.equal(keep(S), keep(O), tag + ' everything but the counts is unchanged');
      assert.equal(S.title, 'Messages'); assert.equal(S.dots, 0, tag + ' no row marks');
      for (const x of S.rows) {
        const want = WANT[x.name], t = tag + ' ' + x.name + ' ' + JSON.stringify(x);
        if (!want) { assert.equal(x.count, null, t + ' read row keeps the space empty'); assert.ok(Math.abs(x.msg.r - x.bottom.r) < 1, t + ' read row preview runs to the edge'); continue; }
        assert.ok(x.count, t + ' unread row shows its count');
        assert.equal(x.count.text, want[0], t + ' count text'); assert.equal(x.count.muted, want[1], t + ' muted look');
        assert.ok(!x.count.cut && x.count.w >= 19.5 && x.count.h >= 19.5, t + ' count whole');
        assert.ok(Math.abs(x.count.r - x.bottom.r) < 1, t + ' count at the far right of the preview line');
        assert.ok(x.msg.r <= x.count.l - 4, t + ' preview ends before the count');
        assert.ok(x.count.t >= x.row.t && x.count.b <= x.row.b, t + ' count inside the row');
        assert.ok(x.time && !x.timeCut && x.time.r <= w, t + ' time whole');
        assert.ok(Math.abs(x.time.r - x.count.r) < 1.5, t + ' count lines up under the time');
      }
      const muted = S.rows.find(x => x.name === 'Priya Shah').count.bg, loud = S.rows.find(x => x.name === 'David Cooper').count.bg;
      assert.notEqual(muted, loud, tag + ' muted count looks different');
      assert.deepEqual(on.errors, [], tag + ' no page errors (on)'); await on.ctx.close();
    }
    // Desktop shell: no Messages list, no row counts there.
    const d = await open(browser, {w: 1280, h: 844, shell: 'desktop', counts: true}), D = await look(d);
    assert.ok(!D.mark && D.counts === 0, 'desktop untouched'); await d.ctx.close();
    console.log('messages row counts: all checks passed; shots in', out);
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
