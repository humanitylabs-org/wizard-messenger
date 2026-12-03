// Issue 528 / 542 (app switch bottom-tabs, off by default; also on while Wizard's own wizard/phone-bottom-tabs is): on a
// phone, Human chats' WHOLE top menu (the one row: All / Unread / Medium / Low tabs, Search, Filters, QR, ⋯) moves to the
// very bottom of Messenger's screen (inside Wizard: right above its bar), exactly as it looks at the top: the row is
// pixel-identical to the switch-off top row (the Human chats header switch on), only its hairline faces the chats. In
// Wizard's phone there is no title of its own (Wizard's one app header names it, wizard-os issue 1205). The tabs do what they did. The + button stands above the row. Flipping the box's
// switch off live brings the menu back to the top; the desktop shell and a wide window are never touched; with the
// switch off nothing changes. Under 600 px the tabs, Filters and + live in the one filter bar of issue 547 (on for
// everyone), which floats just above this row.
// Synthetic API only, no container: PLAYWRIGHT_MODULE=... node tests/bottom_tabs_browser.cjs [outdir]
// SHOTS_ONLY=1 writes the 412 px pitch shots (off.png, on.png) and stops.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'bottom-tabs-shots');
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const SWITCH = 'bottom-tabs', HEADER = 'human-chats-header', TWEAK = 'wizard/phone-bottom-tabs', PHONE_BAR = 'wizard/phone-chat-bar';
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const now = Date.now(), min = 60e3;
const base = (id, name, net, text, unread, ago) => ({id, display_name: name, avatar: null, identities: [{id: id + '-i', network: net, kind: 'person', label: name}], labels: [], unread, muted: false, low_priority: false, last: {text, timestamp: now - ago * min, outgoing: false}, language: '', peer_read_ts: 0});
const PEOPLE = [base('ana', 'Ana Silva', 'whatsapp', 'Are we still on for dinner tonight?', 2, 1), base('ben', 'Ben Okafor', 'signal', 'Sent you the photos from Saturday', 0, 12),
  base('chloe', 'Chloe Martin', 'telegram', 'Haha yes exactly', 1, 45), base('dan', 'Dan Wu', 'line', 'See you tomorrow', 0, 120),
  base('eve', 'Eve Adams', 'whatsapp', 'Lunch on Friday?', 0, 200), base('finn', 'Finn Berg', 'signal', 'Got it, thanks', 0, 300),
  base('gia', 'Gia Rossi', 'telegram', 'Photos are up', 0, 400), base('hal', 'Hal Moore', 'line', 'On my way', 0, 500),
  base('ivy', 'Ivy Chen', 'whatsapp', 'Call me later', 0, 600), base('jon', 'Jon Park', 'signal', 'Sounds good', 0, 700)];

async function open(browser, {w, h, shell, tweaks = '', on, header = false}) {
  const mobile = w < 600, state = {on, header};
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
      if (route.request().method() === 'POST') { const b = JSON.parse(route.request().postData() || '{}'); if (b.id === SWITCH && 'on' in b) state.on = b.on; if (b.id === HEADER && 'on' in b) state.header = b.on; }
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: [
        {id: HEADER, name: 'Human chats header', description: '', on: state.header, default: false, issues: ['humanitylabs-org/wizard-messenger#514'], tried: false, vote: null},
        {id: SWITCH, name: 'Tabs at the bottom', description: '', on: state.on, default: false, issues: ['humanitylabs-org/wizard-messenger#528'], tried: false, vote: null}]})});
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

async function look(frame) {
  return frame().evaluate(() => {
    const seen = n => !!n && n.getClientRects().length > 0 && n.getBoundingClientRect().width > 0 && getComputedStyle(n).visibility !== 'hidden' && getComputedStyle(n).display !== 'none';
    const box = n => { const b = n.getBoundingClientRect(); return {t: Math.round(b.top), b: Math.round(b.bottom), l: Math.round(b.left), r: Math.round(b.right), h: Math.round(b.height), w: Math.round(b.width)}; };
    const accentOf = () => { const p = document.createElement('i'); p.style.color = 'var(--wz-accent, var(--accent))'; document.documentElement.append(p); const c = getComputedStyle(p).color; p.remove(); return c; };
    const f = document.getElementById('u-filters'), seg = f?.querySelector('.u-seg');
    const tabs = seg ? [...seg.querySelectorAll('.u-seg-btn')].filter(seen).map(b => {
      const cs = getComputedStyle(b), c = b.querySelector('.u-seg-count'), ccs = c && getComputedStyle(c);
      return {name: b.querySelector('.u-seg-text').textContent.trim(), count: c && seen(c) ? c.textContent.trim() : '', on: b.getAttribute('aria-checked') === 'true', color: cs.color, weight: +cs.fontWeight, size: cs.fontSize, pad: cs.paddingLeft + ' ' + cs.paddingRight, radius: cs.borderRadius,
        capsule: cs.backgroundImage !== 'none' && /inset/.test(cs.boxShadow), ring: cs.boxShadow, icons: b.querySelectorAll('svg, img').length,
        badge: c && seen(c) ? {h: Math.round(c.getBoundingClientRect().height), bg: ccs.backgroundColor, color: ccs.color, size: ccs.fontSize} : null, ...box(b)};
    }) : [];
    const row = document.querySelector('.u-hc-row'), head = document.querySelector('.u-hc-head');
    const ctl = row && seen(row) ? [...row.querySelectorAll('button')].filter(seen).map(n => (n.getAttribute('aria-label') || n.textContent || '').trim()) : [];
    // Every visible thing in the row, placed relative to the row, with the style that makes its look (issue 542: identical top or bottom).
    const rb = row && row.getBoundingClientRect();
    const print = row && seen(row) ? [...row.querySelectorAll('*')].filter(seen).map(n => { const b = n.getBoundingClientRect(), cs = getComputedStyle(n), ps = getComputedStyle(n, '::after');
      return [n.tagName, n.className?.baseVal ?? n.className, n.textContent.trim().slice(0, 20), Math.round(b.left - rb.left), Math.round(b.top - (row.getBoundingClientRect().top + parseFloat(getComputedStyle(row).borderTopWidth))), Math.round(b.width), Math.round(b.height),
        cs.color, cs.backgroundColor, cs.backgroundImage, cs.boxShadow, cs.fontSize, cs.fontWeight, cs.opacity, cs.borderRadius, cs.padding, ps.content, ps.backgroundColor, ps.height].join('|'); }) : [];
    const people = [...document.querySelectorAll('.u-list .u-person')].filter(seen), list = document.querySelector('.u-list'), fab = document.querySelector('.u-fab');
    return {marks: {low: document.documentElement.hasAttribute('data-bottom-tabs'), one: document.documentElement.hasAttribute('data-human-chats'), bar: document.documentElement.hasAttribute('data-phone-chat-bar')},
      accent: accentOf(), vh: innerHeight, filters: f && seen(f) ? {...box(f), inRow: !!f.closest('.u-hc-row'), nets: !!f.querySelector('.u-netrow') && seen(f.querySelector('.u-netrow')), sw: seg.scrollWidth, cw: seg.clientWidth} : null, tabs,
      titles: [...document.querySelectorAll('h1')].filter(seen).map(n => ({text: n.textContent.trim(), inRow: !!n.closest('.u-hc-row'), ...box(n)})), head: head && seen(head) ? box(head) : null,
      row: row && seen(row) ? {...box(row), ctl, print, bg: getComputedStyle(row).backgroundColor, bt: getComputedStyle(row).borderTopWidth, bb: getComputedStyle(row).borderBottomWidth} : null, people: people.map(n => n.querySelector('.u-name, .u-person-name, strong, b')?.textContent.trim() || n.textContent.trim().slice(0, 12)),
      first: people[0] ? box(people[0]) : null, list: list ? box(list) : null, fab: fab && seen(fab) ? box(fab) : null,
      fbar: seen(document.getElementById('u-fbar')) ? {...box(document.getElementById('u-fbar')), pills: [...document.querySelectorAll('#u-fbar .u-fpill')].map(p => ({kind: p.dataset.kind, on: p.classList.contains('on')}))} : null};
  });
}
const shot = (r, name) => r.page.screenshot({path: path.join(out, name)});
const names = L => L.tabs.map(t => t.name);
// The row's pixels, without its 1 px hairline (it sits under the row at the top and over it at the bottom).
// How many pixels differ by more than 2 levels between two same-size PNGs (decoded in the page). The edge of a round
// badge or corner may anti-alias a little differently on another GPU tile; a moved, restyled or missing item changes
// hundreds or thousands.
async function pixelDiff(page, a, b) {
  return page.evaluate(async ([a, b]) => {
    const load = async src => { const i = new Image(); i.src = src; await i.decode(); const c = document.createElement('canvas'); c.width = i.width; c.height = i.height; const x = c.getContext('2d'); x.drawImage(i, 0, 0); return x.getImageData(0, 0, i.width, i.height); };
    const [p, q] = [await load(a), await load(b)];
    if (p.width !== q.width || p.height !== q.height) return Infinity;
    let off = 0; for (let i = 0; i < p.data.length; i += 4) if (Math.max(...[0, 1, 2].map(k => Math.abs(p.data[i + k] - q.data[i + k]))) > 2) off++;
    return off;
  }, [a, b].map(x => 'data:image/png;base64,' + x.toString('base64')));
}
const rowPixels = (r, row, at) => r.page.screenshot({clip: {x: row.l, y: at === 'top' ? row.t : row.t + 1, width: row.w, height: row.h - 1}});

(async () => {
  const browser = await chromium.launch({args: ['--no-sandbox']});
  try {
    if (process.env.SHOTS_ONLY) {
      for (const on of [false, true]) { const r = await open(browser, {w: 412, h: 860, shell: 'phone', on, header: true}); await shot(r, on ? 'on.png' : 'off.png'); await r.ctx.close(); }
      console.log('bottom tabs: pitch shots in', out); return;
    }
    // 1.-3. The switch on, Wizard's phone: the whole one-row menu at the very bottom, exactly the switch-off top row.
    for (const w of [412, 360, 320, 280]) {
      const ref = await open(browser, {w, h: 860, shell: 'phone', on: false, header: true});
      const T = await look(ref.frame); await shot(ref, `top-${w}.png`);
      assert.ok(T.row && T.row.t <= 80 && !T.filters && T.fbar, w + ': reference: the one row on top, the filter bar at the bottom ' + JSON.stringify(T.row));
      const topPx = await rowPixels(ref, T.row, 'top'); await ref.ctx.close();
      const r = await open(browser, {w, h: 860, shell: 'phone', on: true});
      const S = await look(r.frame);
      await shot(r, `on-${w}.png`);
      assert.deepEqual(S.marks, {low: true, one: true, bar: false}, w + ': the bottom menu and the one-row header ' + JSON.stringify(S.marks));
      assert.ok(S.row && Math.abs(S.row.b - S.vh) <= 1, w + ': the whole row is the very bottom of the screen (right above Wizard\'s bar) ' + JSON.stringify({row: S.row, vh: S.vh}));
      assert.ok(!S.filters && S.fbar && S.fbar.b <= S.row.t, w + ': the filter bar floats above that row ' + JSON.stringify({fbar: S.fbar, row: S.row}));
      assert.deepEqual(S.row.ctl, T.row.ctl, w + ': same items in the same order');
      assert.equal(S.row.h, T.row.h, w + ': same height');
      assert.equal(S.row.bg, T.row.bg, w + ': same background');
      assert.deepEqual(S.row.print, T.row.print, w + ': every item placed and styled as at the top');
      assert.ok(!S.tabs.some(t => t.capsule), w + ': no capsule look');
      assert.ok(S.row.bt === '1px' && S.row.bb === '0px' && T.row.bt === '0px' && T.row.bb === '1px', w + ': the hairline faces the chats ' + JSON.stringify({top: [T.row.bt, T.row.bb], bottom: [S.row.bt, S.row.bb]}));
      const botPx = await rowPixels(r, S.row, 'bottom');
      fs.writeFileSync(path.join(out, `row-top-${w}.png`), topPx); fs.writeFileSync(path.join(out, `row-bottom-${w}.png`), botPx);
      const diff = await pixelDiff(r.page, topPx, botPx); assert.ok(diff <= 24, w + ': the bottom row is pixel-identical to the top row (' + diff + ' pixels differ)');
      // Nothing stays on top: Wizard's one app header names Messenger (wizard-os issue 1205, on for everyone), so there is
      // no title of its own; the chats fill the room down to the row; no + (New chat is in ⋯).
      assert.ok(S.titles.length === 0 && !S.head, w + ': no title of its own on top ' + JSON.stringify({titles: S.titles, head: S.head}));
      assert.ok(S.first && S.first.t <= 12 && S.list.b <= S.row.t + 1, w + ': the list fills the room ' + JSON.stringify({first: S.first, list: S.list, row: S.row}));
      assert.ok(!S.fab, w + ': no + ' + JSON.stringify(S.fab));
      if (w === 412) {
        // 4. Same behaviour: Unread shows the unread chats; All brings everyone back.
        await r.app.locator('#u-fbar .u-fpill[data-kind=unread]').click(); await r.page.waitForTimeout(500);
        const U = await look(r.frame); await shot(r, 'on-unread.png');
        assert.ok(U.fbar.pills.find(t => t.kind === 'unread').on, 'Unread is the one shown');
        assert.deepEqual(U.people.filter(n => /Ana|Ben|Chloe|Dan/.test(n)).map(n => n.split(' ')[0]), ['Ana', 'Chloe'], 'Unread lists the unread chats ' + JSON.stringify(U.people));
        await r.app.locator('#u-fbar .u-fpill[data-kind=all]').click(); await r.page.waitForTimeout(400);
        // Filter (the bar's third pill) holds the networks; Search still opens search.
        await r.app.locator('#u-fbar .u-fpill[data-kind=filter]').click();
        const menu = r.app.locator('.u-fmenu'); await menu.waitFor({timeout: 5000});
        const items = await menu.locator('.u-fm-row').allTextContents();
        assert.ok(items.some(t => t.includes('All chats')), 'Filter opens its sheet ' + items);
        await r.page.keyboard.press('Escape'); await r.page.waitForTimeout(300);
        await r.app.locator('.u-hc-row .u-hc-search').click(); await r.page.waitForTimeout(400);
        assert.ok(await r.app.locator('input[type=search], .u-search input').first().isVisible(), 'Search opens');
        await shot(r, 'on-search.png');
        await r.page.keyboard.press('Escape'); await r.page.waitForTimeout(300);
        // 5. Switch off live (the box answers off on the next check): the menu goes back to the top.
        r.state.on = false;
        await r.frame().evaluate(() => document.dispatchEvent(new Event('visibilitychange'))); await r.page.waitForTimeout(1200);
        const O = await look(r.frame); await shot(r, 'flipped-off.png');
        assert.deepEqual(O.marks, {low: false, one: false, bar: false}, 'flipped off: today\'s list ' + JSON.stringify(O.marks));
      }
      assert.deepEqual(r.errors, [], w + ': no page errors');
      await r.ctx.close();
    }
    // Wizard's own switch for the AI chats half turns it on too; with the AI and Humans bar on there is no title and the
    // bottom row is that bar's top row, unchanged.
    for (const tweaks of [TWEAK, TWEAK + ' ' + PHONE_BAR]) {
      const ref = await open(browser, {w: 412, h: 860, shell: 'phone', tweaks: tweaks.replace(TWEAK, '').trim(), on: false, header: true});
      const T = await look(ref.frame); const topPx = await rowPixels(ref, T.row, 'top'); await ref.ctx.close();
      const r = await open(browser, {w: 412, h: 860, shell: 'phone', tweaks, on: false});
      const S = await look(r.frame); await shot(r, `with-${tweaks.replace(/\W+/g, '-')}.png`);
      assert.ok(S.marks.low && S.row && Math.abs(S.row.b - S.vh) <= 1 && S.fbar, tweaks + ': the whole menu at the bottom ' + JSON.stringify({marks: S.marks, row: S.row}));
      assert.deepEqual(S.row.ctl, T.row.ctl, tweaks + ': same items in the same order');
      assert.deepEqual(S.row.print, T.row.print, tweaks + ': every item placed and styled as at the top');
      const botPx = await rowPixels(r, S.row, 'bottom'), tag = tweaks.replace(/\W+/g, '-'); fs.writeFileSync(path.join(out, `row-top-${tag}.png`), topPx); fs.writeFileSync(path.join(out, `row-bottom-${tag}.png`), botPx);
      const diff = await pixelDiff(r.page, topPx, botPx); assert.ok(diff <= 24, tweaks + ': pixel-identical to the top row (' + diff + ' pixels differ)');
      if (tweaks.includes(PHONE_BAR)) assert.ok(S.marks.bar && !S.titles.length, tweaks + ': no title ' + JSON.stringify(S.titles));
      assert.deepEqual(r.errors, [], tweaks + ': no page errors');
      await r.ctx.close();
    }
    // Phone only: the desktop shell and a wide window are untouched; the switch off changes nothing.
    for (const [shell, w, on, tweaks, header] of [['desktop', 412, true, TWEAK, false], ['phone', 800, true, TWEAK, false], ['phone', 412, false, '', false], ['phone', 412, false, '', true]]) {
      const r = await open(browser, {w, h: 860, shell, tweaks, on, header});
      const S = await look(r.frame);
      await shot(r, `untouched-${shell}-${w}-${on ? 'on' : 'off'}${header ? '-header' : ''}.png`);
      assert.deepEqual(S.marks, {low: false, one: header, bar: false}, `${shell} ${w} ${on ? 'on' : 'off'}: untouched ` + JSON.stringify(S.marks));
      if (header) assert.ok(S.row && S.row.t <= 80, 'switch off, header on: the menu on top ' + JSON.stringify(S.row));
      if (w === 800) {
        // A phone-width window that grows past 600 px leaves the bottom menu (and comes back when it narrows).
        await r.page.setViewportSize({width: 412, height: 860}); await r.page.evaluate(() => { document.getElementById('app').style.width = '412px'; }); await r.page.waitForTimeout(900);
        const N = await look(r.frame);
        assert.ok(N.marks.low && N.row && Math.abs(N.row.b - N.vh) <= 1, 'narrowed to a phone: the bottom menu ' + JSON.stringify(N.marks));
      }
      assert.deepEqual(r.errors, [], `${shell} ${w}: no page errors`);
      await r.ctx.close();
    }
    console.log('bottom tabs: all checks passed; shots in', out);
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
