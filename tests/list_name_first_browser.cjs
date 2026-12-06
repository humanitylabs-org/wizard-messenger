// Issue 649 (app switch list-name-first): on the phone Messages list, the chat name is the big line in the skin's main
// text colour and the message preview the small, regular, grey line under it (the "You:" prefix muted); an unread row
// has a bold name and the preview in the main text colour. With the switch off the rows are exactly as before, and with
// it on nothing but those two lines changes (row height, picture, badge, time, dot, hairline, card, header, bottom bar).
// Checked in Nebula and Light; the switch follows the box live and a reload paints it at once.
// Synthetic API only, no container: PLAYWRIGHT_MODULE=... node tests/list_name_first_browser.cjs [outdir]
// SHOTS=1 also saves 412 px wide shots (off.png / on.png) for the pitch.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'list-name-first-shots');
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.png': 'image/png'};
const now = Date.now(), min = 60e3;
const base = (id, name, net, text, unread, ago, extra = {}) => ({id, display_name: name, avatar: null, identities: [{id: id + '-i', network: net, kind: 'person', label: name}], labels: [], unread, unread_mentions: 0, muted: false, low_priority: false, last: {text, timestamp: now - ago * min, outgoing: false}, language: '', peer_read_ts: 0, ...extra});
const group = (id, name, net, text, unread, ago, extra = {}) => ({...base(id, name, net, text, unread, ago, extra), identities: [{id: id + '-i', network: net, kind: 'group', label: name}]});
const LONG_NAME = 'Elena Park with a really long name that goes on and on', LONG_TEXT = 'Sounds good, and a long message that has to end before the time does';
const PEOPLE = [base('david', 'David Cooper', 'whatsapp', 'Can you send the invoice today?', 2, 9, {labels: ['Work']}), base('maya', 'Maya Lin', 'signal', 'Are we still on for Saturday?', 1, 24),
  base('priya', 'Priya Shah', 'telegram', 'Thanks, got it', 1, 180, {muted: true}), base('sam', 'Sam Ortiz', 'whatsapp', 'See you then', 0, 300, {last: {text: 'See you then', timestamp: now - 300 * min, outgoing: true}}),
  base('elena', LONG_NAME, 'line', LONG_TEXT, 0, 3000), base('mo', 'Mo Medium', 'telegram', 'Medium one', 1, 400, {medium_priority: true}),
  base('lou', 'Lou Low', 'signal', 'Low one', 0, 500, {low_priority: true})];
const GROUPS = [group('wt', 'Wizard team', 'whatsapp', 'Release notes are up', 3, 41), group('axm', 'AXM production', 'telegram', 'Samples shipped this morning', 1, 120, {unread_mentions: 1})];
const LABELS = ['Family', 'Work'];
const SKINS = {
  nebula: {scheme: 'dark', tokens: {canvas: 'transparent', base: '#0b0817', surface: 'color-mix(in srgb, #f3efff 6%, transparent)', 'surface-raised': 'color-mix(in srgb, #f3efff 10%, transparent)', text: '#f3efff', 'text-secondary': '#b9b0d8', 'text-muted': '#7d74a3', border: 'rgba(205,190,255,.24)', accent: '#b99bff', 'on-accent': '#0b0817', 'font-ui': 'Roboto, system-ui, sans-serif'}},
  light: {scheme: 'light', tokens: {canvas: 'transparent', base: '#f6f3ec', surface: 'color-mix(in srgb, #1d1b17 6%, transparent)', 'surface-raised': 'color-mix(in srgb, #1d1b17 10%, transparent)', text: '#1d1b17', 'text-secondary': '#4a463e', 'text-muted': '#7a7468', border: 'rgba(60,50,30,.18)', accent: '#6b4bd8', 'on-accent': '#fffdf8', 'font-ui': 'Roboto, system-ui, sans-serif'}},
};

async function open(browser, {w = 393, h = 776, shell = 'phone', skin = 'nebula', folded = false, on = false}) {
  const box = {on};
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
    if (p === 'api/view/switches') {
      if (route.request().method() === 'POST') { const b = JSON.parse(route.request().postData() || '{}'); if (b.id === 'list-name-first') box.on = b.on === true; }
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: [{id: 'list-name-first', name: 'Names first in the chat list', description: '', on: box.on, default: false, issues: ['humanitylabs-org/wizard-messenger#649']}]})});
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
  await page.waitForTimeout(1200); // layout settles
  await frame().evaluate(() => document.fonts.ready);
  return {ctx, page, app, frame, errors, box};
}


const look = r => r.frame().evaluate(() => {
  const box = n => { const b = n.getBoundingClientRect(); return [b.left, b.top, b.width, b.height].map(v => Math.round(v * 10) / 10); };
  const lr = n => { const b = n.getBoundingClientRect(); return [b.left, b.width, b.height].map(v => Math.round(v * 10) / 10); };
  const mid = n => { const b = n.getBoundingClientRect(); return Math.round((b.top + b.height / 2) * 10) / 10; };
  const font = n => { const c = getComputedStyle(n); return {color: c.color, size: c.fontSize, weight: c.fontWeight, lh: c.lineHeight}; };
  const rows = [...document.querySelectorAll('.u-list .u-ml-row')].map(n => {
    const name = n.querySelector('.u-chat-top > strong'), msg = n.querySelector('.u-snippet'), who = msg.querySelector('.u-snippet-who');
    return {name: name.textContent, unread: n.classList.contains('unread'), nameFont: font(name), msgFont: font(msg), whoColor: who ? getComputedStyle(who).color : null,
      // The time and the dot keep their size, colour and place across the row; they stay centred on the name's line.
      geo: {row: box(n), av: box(n.querySelector('.u-av-wrap')), net: n.querySelector('.u-net') ? box(n.querySelector('.u-net')) : null, line: getComputedStyle(n, '::before').left,
        when: n.querySelector('.u-when') ? [lr(n.querySelector('.u-when')), font(n.querySelector('.u-when'))] : null,
        dot: n.querySelector('.u-ml-dot') ? [lr(n.querySelector('.u-ml-dot')), n.querySelector('.u-ml-dot').className] : null},
      centres: [name, n.querySelector('.u-when'), n.querySelector('.u-ml-dot')].filter(Boolean).map(mid)};
  });
  const probe = v => { const d = document.createElement('i'); d.style.color = v; document.documentElement.append(d); const c = getComputedStyle(d).color; d.remove(); return c; };
  const other = sel => [...document.querySelectorAll(sel)].map(n => [box(n), getComputedStyle(n).color, getComputedStyle(n).fontSize, getComputedStyle(n).backgroundColor]);
  return {on: document.documentElement.hasAttribute('data-list-name-first'), list: document.documentElement.hasAttribute('data-messages-list'), rows,
    ink: {text: probe('var(--wz-text)'), secondary: probe('var(--wz-text-secondary)'), muted: probe('var(--wz-text-muted)'), accent: probe('var(--wz-accent)')},
    rest: {head: other('.u-ml-head, .u-ml-head *'), card: other('.u-ml-card'), tabs: other('.u-ml-tabs, .u-ml-tab'), btn: other('.u-ml-new'), folds: other('.u-ml-fold')}};
});
const shot = (r, name) => r.page.screenshot({path: path.join(out, name)});
const flip = (r, on) => r.frame().evaluate(async on => {
  // The Try new features card (or the Tracker's Try it) sets the switch on the box; the view follows on its next poll.
  await fetch('api/view/switches', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Wizard-Switch': '1'}, body: JSON.stringify({id: 'list-name-first', on})});
}, on);
const waitOn = (r, on) => r.frame().waitForFunction(on => document.documentElement.hasAttribute('data-list-name-first') === on, on, {timeout: 12000});

(async () => {
  const browser = await chromium.launch({args: ['--no-sandbox']});
  try {
    for (const skin of Object.keys(SKINS)) {
      const r = await open(browser, {skin, folded: true}), OFF = await look(r);
      assert.ok(OFF.list && !OFF.on, skin + ': off by default');
      // Off: today's look (name small accent 600, preview big text 500, 650 unread).
      for (const x of OFF.rows) {
        assert.deepEqual([x.nameFont.color, x.nameFont.size, x.nameFont.weight], [OFF.ink.accent, '13px', '600'], skin + ' off: name as before ' + JSON.stringify(x));
        assert.deepEqual([x.msgFont.color, x.msgFont.size, x.msgFont.weight], [OFF.ink.text, '15px', x.unread ? '650' : '500'], skin + ' off: preview as before ' + JSON.stringify(x));
      }
      if (process.env.SHOTS && skin === 'nebula') { const s = await open(browser, {skin, w: 412, h: 860}); await shot(s, 'off.png'); await s.ctx.close(); }
      await flip(r, true); await waitOn(r, true); await r.page.waitForTimeout(300);
      const ON = await look(r);
      assert.ok(ON.rows.some(x => x.unread) && ON.rows.some(x => !x.unread), skin + ': read and unread rows');
      for (const x of ON.rows) {
        // 1. the name is the big line in the main text colour; the preview small, regular, grey.
        assert.deepEqual(x.nameFont, {color: ON.ink.text, size: '15px', weight: x.unread ? '700' : '500', lh: '19.5px'}, skin + ' on: name ' + JSON.stringify(x));
        // 2. unread: bold name, preview in the main text colour (still regular).
        assert.deepEqual(x.msgFont, {color: x.unread ? ON.ink.text : ON.ink.secondary, size: '13px', weight: '400', lh: '16.25px'}, skin + ' on: preview ' + JSON.stringify(x));
        if (x.whoColor) assert.equal(x.whoColor, ON.ink.muted, skin + ' on: the sender prefix is muted');
      }
      assert.ok(ON.rows.some(x => x.whoColor), skin + ': a row with a sender prefix');
      // 3. nothing else moves or changes colour.
      assert.deepEqual(ON.rows.map(x => x.geo), OFF.rows.map(x => x.geo), skin + ': rows keep their height, picture, time, dot and hairline');
      for (const x of ON.rows) assert.ok(x.centres.every(c => Math.abs(c - x.centres[0]) <= 1), skin + ' on: time and dot on the name line ' + JSON.stringify(x.centres));
      assert.deepEqual(ON.rest, OFF.rest, skin + ': header, card, tabs, new-message button and folds unchanged');
      await shot(r, `on-${skin}-393.png`);
      // A reload paints the rows at once from this device's copy of the box's answer.
      await r.page.reload(); await r.app.locator('.u-person', {hasText: 'Maya Lin'}).first().waitFor({timeout: 20000});
      assert.ok((await look(r)).on, skin + ': on after a reload');
      await flip(r, false); await waitOn(r, false); await r.page.waitForTimeout(300);
      const BACK = await look(r);
      assert.deepEqual(BACK.rows.map(x => [x.nameFont, x.msgFont, x.geo]), OFF.rows.map(x => [x.nameFont, x.msgFont, x.geo]), skin + ': off again is exactly as before');
      assert.deepEqual(r.errors, [], 'no page errors'); await r.ctx.close();
    }
    if (process.env.SHOTS) { const s = await open(browser, {skin: 'nebula', w: 412, h: 860, on: true}); await waitOn(s, true); await s.page.waitForTimeout(300); await shot(s, 'on.png'); await s.ctx.close(); }
    // The desktop shell and a wide window keep today's list (the switch only shapes the phone Messages list).
    for (const [shell, w] of [['desktop', 393], ['phone', 800]]) {
      const x = await open(browser, {w, h: 844, shell, on: true}), S = await look(x);
      assert.ok(!S.list && !S.rows.length, `${shell} ${w}: untouched`); await x.ctx.close();
    }
    console.log('list name first: all checks passed; shots in', out);
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
