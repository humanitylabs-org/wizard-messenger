// Issue 823: Manage labels and the chat's Labels picker on a phone. Both use the Settings sheet (ssSheet: pinned
// title and X, one bounded body that scrolls on its own), real touch swipes scroll that body and never the chat list
// beneath it, the last label and Create stay reachable at a short height and with the keyboard up, short lists don't
// scroll, Back from Manage labels returns to the chat's Labels picker, and the inbox keeps its scroll position.
// Synthetic APIs only. node tests/labels_sheet_scroll_browser.cjs [outdir]   (needs playwright via PLAYWRIGHT_MODULE)
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const L = require('../static/app.js');
const root = path.resolve(__dirname, '../static'), out = path.resolve(process.argv[2] || 'labels-sheet-shots');
fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const now = Date.now(), min = 60e3;
const person = (id, name, net, ago, kind = 'person') => ({id, display_name: name, identities: [{id: id + '-i', network: net, kind, label: name}], labels: [], unread: 0, muted: false, low_priority: false, last: {text: 'Hello ' + name, timestamp: now - ago * min, outgoing: false}, language: '', peer_read_ts: 0});
const SKINS = {
  dark: {base: '#05030c', 'surface-raised': 'color-mix(in srgb, #f3efff 10%, transparent)', text: '#f3efff', 'text-secondary': '#b9b0d8', 'text-muted': '#a59abf', border: 'rgba(205,190,255,.24)', accent: '#b99bff', 'on-accent': '#05030c', glass: '#1d1533'},
  light: {base: '#f5f2ec', 'surface-raised': 'color-mix(in srgb, #211c17 9%, transparent)', text: '#211c17', 'text-secondary': '#62584c', 'text-muted': '#756958', border: '#d4c7b8', accent: '#674a29', 'on-accent': '#ffffff', glass: '#ece6dc'},
};
const CASES = [
  {name: 'phone', viewport: {width: 390, height: 844}, touch: true, scheme: 'dark', many: true},
  {name: 'phone-short', viewport: {width: 360, height: 520}, touch: true, scheme: 'light', many: true},
  {name: 'phone-few', viewport: {width: 412, height: 844}, touch: true, scheme: 'dark', many: false},
  {name: 'desktop-narrow', viewport: {width: 900, height: 800}, touch: false, scheme: 'light', many: true},
  {name: 'desktop-wide', viewport: {width: 1440, height: 900}, touch: false, scheme: 'dark', many: true},
];
(async () => {
  const browser = await chromium.launch(), summary = [];
  for (const C of CASES) {
    const PEOPLE = Array.from({length: 40}, (_, i) => person('p' + i, 'Person ' + String(i).padStart(2, '0'), ['whatsapp', 'telegram', 'signal'][i % 3], i * 7));
    let catalog = C.many ? Array.from({length: 24}, (_, i) => 'Label ' + String(i + 1).padStart(2, '0')) : ['WizardOS'];
    let rev = 1; const calls = [];
    const counts = () => catalog.map(name => ({name, chats: PEOPLE.filter(x => x.labels.includes(name)).length}));
    const cat = extra => ({labels: counts(), rev, ...extra});
    const canon = n => catalog.find(x => x.toLowerCase() === n.toLowerCase());
    const ctx = await browser.newContext({viewport: C.viewport, deviceScaleFactor: 2, colorScheme: C.scheme, hasTouch: C.touch, isMobile: C.touch});
    await ctx.addInitScript(([s, tokens]) => {
      const noop = () => {};
      window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop}};
      const mark = () => {
        const r = document.documentElement; if (!r) return false;
        r.dataset.wzHosted = ''; r.dataset.colorScheme = s; r.style.colorScheme = s;
        for (const [k, v] of Object.entries(tokens)) if (k !== 'glass') r.style.setProperty('--wz-' + k, v);
        r.style.background = tokens.glass; return true;
      };
      if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
    }, [C.scheme, SKINS[C.scheme]]);
    const page = await ctx.newPage(), errors = [];
    page.on('pageerror', e => errors.push(e.message));
    const ownKey = '11'.repeat(32), own = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
    await page.route('https://messenger.test/**', async route => {
      const req = route.request(), url = new URL(req.url()), p = url.pathname.slice(1);
      const body = () => JSON.parse(req.postData() || '{}');
      const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
      if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
      if (p === 'api/status') return ok({state: 'ready', account_configured: true});
      if (p === 'api/identity') return ok({identity: own});
      if (['api/contacts', 'api/invites', 'api/dms'].includes(p)) return ok({contacts: [], invites: [], dms: []});
      if (p === 'api/unified/people') return ok({people: PEOPLE, seq: 5});
      if (p === 'api/unified/groups') return ok({groups: [], seq: 5});
      if (p === 'api/unified/labels' && req.method() === 'GET') return ok(cat());
      if (p === 'api/unified/labels') { calls.push(['create', body().name]); const n = body().name.trim(); if (!canon(n)) { catalog.push(n); catalog.sort(); rev++; } return ok(cat({label: canon(n)})); }
      if (p === 'api/unified/labels/rename') { const {from, to} = body(); calls.push(['rename', from, to]); catalog = catalog.filter(x => x !== from); catalog.push(to); catalog.sort(); rev++; return ok(cat()); }
      if (p === 'api/unified/labels/delete') { const {name} = body(); calls.push(['delete', name]); catalog = catalog.filter(x => x !== name); rev++; return ok(cat()); }
      const m = /^api\/unified\/people\/([^/]+)\/labels$/.exec(p);
      if (m) { const pr = PEOPLE.find(x => x.id === decodeURIComponent(m[1])); pr.labels = body().labels; calls.push(['labels', pr.id]); rev++; return ok({labels: pr.labels, catalog: counts(), rev}); }
      const thread = /^api\/unified\/people\/([^/]+)$/.exec(p);
      if (thread) { const pr = PEOPLE.find(x => x.id === decodeURIComponent(thread[1])); return ok({person: pr, messages: [], has_more: false, next_cursor: null, seq: 5, typing: []}); }
      if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
      if (p.startsWith('api/')) return ok({});
      const file = path.join(root, p || 'index.html');
      if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
      return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
    });
    const cdp = await ctx.newCDPSession(page);
    const tag = `${C.name}-${C.scheme}`, shot = n => page.screenshot({path: path.join(out, `${n}-${tag}.png`)});
    // A finger on the glass: touchstart, ten touchmoves, touchend, as the phone's browser sends them (Chromium then
    // scrolls natively, the same path a phone takes; CDP's synthesizeScrollGesture does nothing headless).
    const drag = async (x, y, dy) => {
      await cdp.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: [{x, y}]});
      for (let i = 1; i <= 10; i++) { await cdp.send('Input.dispatchTouchEvent', {type: 'touchMove', touchPoints: [{x, y: y + dy * i / 10}]}); await page.waitForTimeout(16); }
      await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []});
    };
    // A real finger swipe (Chromium's touch gesture: touchstart, touchmove..., touchend, then native scrolling), or the wheel on desktop.
    const swipeUp = async (x, y, dist) => {
      if (C.touch) await drag(x, y, -dist);
      else { await page.mouse.move(x, y); await page.mouse.wheel(0, dist); }
      await page.waitForTimeout(400);
    };
    const listScroll = () => page.evaluate(() => { const el = [...document.querySelectorAll('#unified-inbox *')].find(x => x.scrollHeight > x.clientHeight + 4 && getComputedStyle(x).overflowY !== 'visible' && !x.closest('.u-overlay')); return el ? el.scrollTop : -1; });
    const outside = async () => { await page.mouse.click(C.viewport.width - 4, 4); await page.waitForTimeout(650); };
    const visible = async loc => { const r = await loc.boundingBox(); const h = await page.evaluate(() => (window.visualViewport?.height || innerHeight)); return !!r && r.y >= 0 && r.y + r.height <= h + 0.5; };
    const ssBody = page.locator('.u-sheet.u-ss .u-ss-body');
    await page.goto('https://messenger.test/');
    await page.locator('.u-person', {hasText: 'Person 00'}).waitFor({timeout: 15000});
    // Scroll the inbox a bit first: label sheets must not move it.
    await swipeUp(C.viewport.width / 2, C.viewport.height / 2, 300); await page.waitForTimeout(600);

    // 1. The chat's Labels picker (row menu > Labels) is the Settings sheet and scrolls on its own.
    await page.locator('.u-person', {hasText: 'Person 09'}).click({button: 'right'});
    await page.getByRole('menuitem', {name: 'Labels'}).click();
    const picker = page.locator('.u-sheet.u-ss[aria-label="Labels"]'); await picker.waitFor();
    await page.waitForTimeout(300);
    const inboxAt = await listScroll(); // read once the row is open (Playwright may scroll the row into view to click it)
    assert.equal(await page.locator('.u-sheet.u-ss .u-ss-head .u-ss-x').count(), 1, 'Labels: Settings sheet header with the round X');
    const style = await page.evaluate(() => { const a = document.querySelector('.u-sheet.u-ss'), cs = getComputedStyle(a); return {radius: cs.borderTopLeftRadius, border: cs.borderTopWidth, bg: cs.backgroundColor}; });
    assert.ok(style.border !== '0px' && style.radius !== '0px', 'Settings chrome: ' + JSON.stringify(style));
    const pick = async () => { const b = await picker.boundingBox(); assert.ok(b.y >= 0 && b.y + b.height <= C.viewport.height + 0.5, 'Labels sheet fits: ' + JSON.stringify(b)); };
    await pick();
    await shot('labels');
    if (C.many) {
      const before = await ssBody.evaluate(b => b.scrollTop);
      const r = await ssBody.boundingBox();
      await swipeUp(r.x + r.width / 2, r.y + r.height * 0.7, Math.min(300, r.height * 0.5));
      const after = await ssBody.evaluate(b => b.scrollTop);
      assert.ok(after > before + 40, `Labels body scrolls with a swipe: ${before} -> ${after}`);
      assert.equal(await listScroll(), inboxAt, 'the swipe never scrolls the Messages list');
    }
    const manageBtn = picker.getByRole('button', {name: 'Manage labels'});
    await manageBtn.scrollIntoViewIfNeeded(); assert.ok(await visible(manageBtn), 'Manage labels reachable');
    // Tick one, Add one: label storage is untouched by the restyle.
    await picker.getByRole('checkbox').first().click();
    await picker.getByLabel('New label').fill('Zeta'); await picker.getByRole('button', {name: 'Add'}).click();
    assert.equal(await picker.getByRole('checkbox', {name: 'Zeta'}).getAttribute('aria-checked'), 'true');

    // 2. Manage labels from the picker: Settings sheet with Back; Back returns to the picker.
    await manageBtn.click();
    const mg = page.locator('.u-sheet.u-ss.u-manage-labels'); await mg.waitFor(); await page.waitForTimeout(300);
    assert.equal(await mg.locator('.u-ss-head .u-ss-back').count(), 1, 'Back in the header when opened from Labels');
    const box = await mg.boundingBox(); assert.ok(box.y >= 0 && box.y + box.height <= C.viewport.height + 0.5, 'Manage labels fits: ' + JSON.stringify(box));
    if (C.many) {
      const r = await ssBody.boundingBox(); let last = -1;
      for (let i = 0; i < 12; i++) { // keep swiping to the end of the list, like a person would
        await swipeUp(r.x + r.width / 2, r.y + r.height * 0.75, Math.min(300, r.height * 0.5));
        await page.waitForTimeout(300); // let a fling settle
        const at = await ssBody.evaluate(b => ({top: b.scrollTop, end: b.scrollTop + b.clientHeight >= b.scrollHeight - 2})); last = at.top; if (at.end) break;
      }
      assert.ok(last > 100, 'Manage labels body scrolled: ' + last);
      assert.equal(await listScroll(), inboxAt, 'the swipe never scrolls the Messages list');
    }
    const lastRow = mg.locator('.u-label-manage').last(), create = mg.getByRole('button', {name: 'Create'});
    assert.ok(await visible(lastRow), 'last label reachable'); assert.ok(await visible(create), 'Create reachable');
    assert.ok(await visible(mg.locator('.u-ss-head .u-ss-x')), 'title and X stay visible');
    if (!C.many) assert.equal(await ssBody.evaluate(b => b.scrollHeight <= b.clientHeight + 1), true, 'a short list needs no scrolling');
    await shot('manage');
    // Keyboard up: the phone shrinks the visible height; the focused New label box and Create stay reachable.
    if (C.touch) {
      await page.setViewportSize({width: C.viewport.width, height: Math.round(C.viewport.height * 0.55)}); await page.waitForTimeout(300);
      const input = mg.getByLabel('New label name'); await input.focus(); await input.scrollIntoViewIfNeeded();
      assert.ok(await visible(input) && await visible(create), 'New label + Create reachable with the keyboard up');
      assert.ok(await visible(mg.locator('.u-ss-head h2')), 'title visible with the keyboard up');
      await input.fill('Ideas'); await create.click(); await mg.locator('.u-label-manage', {hasText: 'Ideas'}).waitFor();
      const ren = mg.locator('.u-label-manage', {hasText: 'Ideas'}); await ren.getByRole('button', {name: 'Rename'}).click();
      const ri = mg.getByLabel('Rename Ideas'); await page.waitForTimeout(100);
      assert.ok(await visible(ri) && await visible(mg.getByRole('button', {name: 'Save'})), 'inline rename reachable with the keyboard up');
      await shot('manage-keyboard');
      await ri.fill('Ideas 2'); await mg.getByRole('button', {name: 'Save'}).click(); await mg.locator('.u-label-manage', {hasText: 'Ideas 2'}).waitFor();
      await page.setViewportSize(C.viewport); await page.waitForTimeout(300);
    } else {
      await mg.getByLabel('New label name').fill('Ideas'); await page.keyboard.press('Enter'); await mg.locator('.u-label-manage', {hasText: 'Ideas'}).waitFor();
      await mg.locator('.u-label-manage', {hasText: 'Ideas'}).getByRole('button', {name: 'Rename'}).click();
      await mg.getByLabel('Rename Ideas').fill('Ideas 2'); await page.keyboard.press('Enter'); await mg.locator('.u-label-manage', {hasText: 'Ideas 2'}).waitFor();
    }
    const del = mg.locator('.u-label-manage', {hasText: 'Ideas 2'}); await del.getByRole('button', {name: 'Delete'}).click();
    await mg.getByRole('button', {name: 'Delete label?'}).click(); await page.waitForTimeout(200);
    assert.ok(!(await mg.innerText()).includes('Ideas 2'), 'deleted');
    assert.deepEqual(calls.filter(c => c[0] !== 'labels').map(c => c[0]), ['create', 'rename', 'delete']);
    await mg.locator('.u-ss-head .u-ss-back').click();
    await picker.waitFor(); assert.equal(await page.locator('.u-sheet').getAttribute('aria-label'), 'Labels', 'Back returns to the chat Labels picker');
    // Escape closes it.
    await page.keyboard.press('Escape'); await page.waitForTimeout(300);
    assert.equal(await page.locator('.u-sheet').count(), 0, 'Escape closes the Labels sheet');

    // 3. Filter > New label (where the app draws Filter): Manage labels with no Back; outside tap closes it.
    await page.locator('.u-ml-pick').click(); await page.locator('.u-fmenu').waitFor(); await page.waitForTimeout(350);
    await page.locator('.u-fmenu').getByRole('menuitem', {name: 'New label'}).click();
    await mg.waitFor(); await page.waitForTimeout(300);
    assert.equal(await mg.locator('.u-ss-back').count(), 0, 'no Back when opened from Filter');
    if (C.many) { const r = await ssBody.boundingBox(); await swipeUp(r.x + r.width / 2, r.y + r.height * 0.7, Math.min(300, r.height * 0.5)); assert.ok(await ssBody.evaluate(b => b.scrollTop) > 40, 'scrolls from Filter too'); }
    await page.locator('.u-ss-x').click(); await page.waitForTimeout(300);
    assert.equal(await page.locator('.u-sheet').count(), 0, 'X closes Manage labels');
    await page.locator('.u-ml-pick').click(); await page.locator('.u-fmenu').waitFor(); await page.waitForTimeout(350);
    await page.locator('.u-fmenu').getByRole('menuitem', {name: 'New label'}).click(); await mg.waitFor(); await page.waitForTimeout(300);
    await outside();
    assert.equal(await page.locator('.u-sheet').count(), 0, 'outside tap closes Manage labels');
    assert.equal(await listScroll(), inboxAt, 'inbox scroll position unchanged');
    // Swipe down from the title closes it (the Settings rule), on touch.
    if (C.touch) {
      await page.locator('.u-ml-pick').click(); await page.locator('.u-fmenu').waitFor(); await page.waitForTimeout(350);
      await page.locator('.u-fmenu').getByRole('menuitem', {name: 'New label'}).click(); await mg.waitFor(); await page.waitForTimeout(300);
      const h = await mg.locator('.u-ss-head').boundingBox();
      await drag(h.x + h.width / 2, h.y + h.height / 2, 260);
      await page.waitForTimeout(500);
      assert.equal(await page.locator('.u-sheet').count(), 0, 'swipe down from the title closes it');
    }
    assert.equal(PEOPLE.length, 40, 'chats untouched');
    assert.deepEqual(errors, [], 'no page errors');
    summary.push(`${tag}: ok`);
    await ctx.close();
  }
  await browser.close();
  console.log(summary.join('\n'));
})().catch(e => { console.error(e); process.exit(1); });
