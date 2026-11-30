// Wizard UX issue 2163 (Wizard's switch wizard/phone-chat-bar, off by default): inside Wizard's phone shell with that
// switch on, the list has no "Human chats" title (Wizard's bottom bar says Humans), its one row is AI chats' twin (48 px,
// 4 px side padding, the tabs, then QR, Search, Filters, ⋯) and it stays one line at any width: QR, then Low, Medium,
// Unread and All move into ⋯ one at a time (Search, Filters and ⋯ never move), a moved tab with a count puts a dot on
// ⋯, and ⋯ lists them first. Messenger's own human-chats-header switch stays off here. Flipping Wizard's switch off live
// brings today's list back; the desktop shell is never touched.
// Synthetic API only, no container: PLAYWRIGHT_MODULE=... node tests/phone_chat_bar_browser.cjs [outdir]
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'phone-chat-bar-shots');
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const SWITCH = 'human-chats-header';
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const now = Date.now(), min = 60e3;
const base = (id, name, net, text, unread, ago) => ({id, display_name: name, avatar: null, identities: [{id: id + '-i', network: net, kind: 'person', label: name}], labels: [], unread, muted: false, low_priority: false, last: {text, timestamp: now - ago * min, outgoing: false}, language: '', peer_read_ts: 0});
const PEOPLE = [base('ana', 'Ana Silva', 'whatsapp', 'Are we still on for dinner tonight?', 2, 1), base('ben', 'Ben Okafor', 'signal', 'Sent you the photos from Saturday', 0, 12),
  base('chloe', 'Chloe Martin', 'telegram', 'Haha yes exactly', 1, 45), base('dan', 'Dan Wu', 'line', 'See you tomorrow', 0, 120)];

async function open(browser, {w, h, shell, tweaks = '', on}) {
  const mobile = w < 600, state = {on};
  const ctx = await browser.newContext({viewport: {width: w, height: h}, deviceScaleFactor: 1, isMobile: mobile, hasTouch: mobile, colorScheme: 'dark'});
  await ctx.addInitScript(() => {
    if (window === top) return; // the stand-in Wizard page
    const noop = () => {};
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop}, titlebar: {set: () => Promise.resolve(true)}};
    const mark = () => { const r = document.documentElement; if (!r) return false; r.dataset.wzHosted = ''; return true; };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const ownKey = '11'.repeat(32), identity = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
  await page.route('https://messenger.test/**', async route => {
    const url = new URL(route.request().url()), p = url.pathname.slice(1);
    const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
    if (p === 'wizard.html') return route.fulfill({status: 200, contentType: 'text/html', body: `<!doctype html><html data-shell="${shell}" data-tweaks="${tweaks}"><meta name="viewport" content="width=device-width,initial-scale=1"><body style="margin:0"><iframe id="app" src="/" style="display:block;border:0;width:${w}px;height:${h}px"></iframe></body></html>`});
    if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
    if (p === 'api/view/switches') {
      if (route.request().method() === 'POST') { const b = JSON.parse(route.request().postData() || '{}'); if (b.id === SWITCH && 'on' in b) state.on = b.on; }
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: [{id: SWITCH, name: 'Human chats header', description: '', on: state.on, default: false, issues: ['humanitylabs-org/wizard-messenger#514'], tried: false, vote: null}]})});
    }
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity});
    if (p === 'api/contacts') return ok({contacts: []});
    if (p === 'api/invites') return ok({invites: []});
    if (p === 'api/dms') return ok({dms: []});
    if (p === 'api/connectors') return ok({providers: ['whatsapp', 'signal', 'telegram', 'line'].map(n => ({network: n, label: n, supported: true, state: 'connected'}))});
    if (p === 'api/unified/people') return ok({people: PEOPLE, seq: 5});
    if (p === 'api/unified/groups') return ok({groups: [], seq: 5});
    if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
    if (p.startsWith('api/')) return ok({});
    const file = path.join(root, p || 'index.html');
    if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
  });
  await page.goto('https://messenger.test/wizard.html');
  const app = page.frameLocator('#app'), frame = () => page.frames().find(f => f !== page.mainFrame());
  await app.locator('.u-person', {hasText: 'Ana Silva'}).first().waitFor({timeout: 20000});
  await page.waitForTimeout(1200); // the box's switch answer (300 ms after mount) and a repaint
  return {ctx, page, app, frame, errors, state};
}

const PHONE_BAR = 'wizard/phone-chat-bar';
async function look(frame) {
  return frame().evaluate(() => {
    const seen = n => !!n && n.getClientRects().length > 0 && n.getBoundingClientRect().width > 0 && getComputedStyle(n).visibility !== 'hidden';
    const box = n => { const b = n.getBoundingClientRect(); return {t: Math.round(b.top), b: Math.round(b.bottom), l: Math.round(b.left), r: Math.round(b.right), h: Math.round(b.height), w: Math.round(b.width)}; };
    const row = document.querySelector('.u-hc-row'), cs = row && getComputedStyle(row);
    const ctl = row ? [...row.querySelectorAll('button')].filter(seen).map(n => ({name: (n.querySelector('.u-seg-text')?.textContent || n.getAttribute('aria-label') || '').trim(), ...box(n)})) : [];
    const first = [...document.querySelectorAll('.u-list .u-person')].find(seen);
    return {marks: {bar: document.documentElement.hasAttribute('data-phone-chat-bar'), one: document.documentElement.hasAttribute('data-human-chats')},
      titles: [...document.querySelectorAll('h1')].filter(seen).map(n => n.textContent.trim()), row: row && seen(row) ? {...box(row), sw: row.scrollWidth, cw: row.clientWidth, pl: cs.paddingLeft, pr: cs.paddingRight} : null, ctl,
      first: first ? box(first) : null, out: row ? [...row.querySelectorAll('[data-fit-out]')].map(n => (n.querySelector('.u-seg-text')?.textContent || n.getAttribute('aria-label') || '').trim()) : [],
      dot: !!row?.querySelector('.u-hc-more.fit-dot')};
  });
}
(async () => {
  const browser = await chromium.launch({args: ['--no-sandbox']});
  try {
    const ORDER = ['My QR codes', 'Low', 'Medium', 'Unread', 'All'];
    for (const w of [412, 360, 320, 260, 200]) {
      const r = await open(browser, {w, h: 860, shell: 'phone', tweaks: PHONE_BAR, on: false});
      const L = await look(r.frame);
      await r.page.screenshot({path: path.join(out, `phone-${w}.png`)});
      assert.deepEqual(L.marks, {bar: true, one: true}, w + ': inside Wizard\'s phone with the switch: the one row, no title');
      assert.deepEqual(L.titles, [], w + ': no "Human chats" title');
      assert.ok(L.row && L.row.t <= 6 && L.row.h === 48 && L.row.pl === '4px' && L.row.pr === '4px', w + ': AI chats\' twin row at the top: ' + JSON.stringify(L.row));
      assert.ok(L.row.sw <= L.row.cw + 1 && L.ctl.every(c => c.t >= L.row.t && c.b <= L.row.b + 1 && c.r <= L.row.r + 1), w + ': one line, nothing scrolls or spills: ' + JSON.stringify(L));
      assert.ok(L.first && L.first.t - L.row.b <= 10, w + ': the chats start right under it');
      const names = L.ctl.map(c => c.name), tail = names.slice(-3);
      assert.deepEqual(tail, ['Search', 'Filters', 'Inbox options'], w + ': Search, Filters and ⋯ always stay, last: ' + names);
      assert.deepEqual(L.out.slice().sort((a, b) => ORDER.indexOf(a) - ORDER.indexOf(b)), ORDER.slice(0, L.out.length), w + ': moved in the fixed order: ' + L.out);
      if (w === 412) assert.deepEqual(names, ['All', 'Unread', 'Medium', 'Low', 'My QR codes', 'Search', 'Filters', 'Inbox options'], '412: everything fits, in AI chats\' order');
      assert.equal(L.dot, L.out.includes('Unread'), w + ': a dot on ⋯ only when a tab with a count moved');
      if (w === 200) {
        assert.ok(L.out.includes('Unread'), '200: Unread (2) moved');
        await r.app.locator('.u-hc-more').click();
        const menu = r.app.locator('.u-inbox-menu'); await menu.waitFor({timeout: 5000});
        const items = await menu.locator('.u-act').allTextContents();
        assert.ok(L.out.every(name => items.some(t => t.includes(name === 'My QR codes' ? 'QR' : name))), '⋯ lists what moved first: ' + items);
        await menu.locator('.u-act', {hasText: 'Unread'}).click(); await r.page.waitForTimeout(500);
        const picked = await r.frame().evaluate(() => document.querySelector('.u-seg-btn[data-seg=unread]')?.getAttribute('aria-checked'));
        assert.equal(picked, 'true', 'the menu\'s Unread is the Unread tab\'s tap');
        // Wizard's switch flipped off live: the list is as today (Messenger's own switch is off).
        await r.page.evaluate(() => { document.documentElement.dataset.tweaks = ''; }); await r.page.waitForTimeout(800);
        const O = await look(r.frame);
        assert.deepEqual(O.marks, {bar: false, one: false}, 'flipped off: today\'s list');
      }
      assert.deepEqual(r.errors, [], w + ': no page errors');
      await r.ctx.close();
    }
    // The desktop shell, or Wizard's switch off: nothing changes.
    for (const [shell, tweaks] of [['desktop', PHONE_BAR], ['phone', '']]) {
      const r = await open(browser, {w: 412, h: 860, shell, tweaks, on: false});
      const L = await look(r.frame);
      assert.deepEqual(L.marks, {bar: false, one: false}, shell + ' ' + (tweaks || 'off') + ': untouched');
      await r.ctx.close();
    }
    console.log('phone chat bar: all checks passed; shots in', out);
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
