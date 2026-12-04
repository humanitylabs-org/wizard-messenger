// Issue 592 (James, 3 Dec 2026: "The photos attachment, let's make that UX the exact same as the one in chats"):
// Messenger's + opens Wizard's own attach menu (wizard-ux core/context-menu.js + .css, the menu Chats' + opens),
// picked photos sit in Wizard's attachment-chip tray, send as one album, the thread shows Chats' photo grid and a tap
// opens Wizard's viewer; Back closes only the menu or the viewer. (Sending: tests/video_send_browser.cjs, real stage.)
// Synthetic API, no container: Messenger's static files framed in a minimal Wizard shell built from the real
// wizard-ux core files (SHELL_DIR), skin tokens applied the way app-client's applyTheme does.
//   SHELL_DIR=<wizard-ux checkout> PLAYWRIGHT_MODULE=... node tests/chats_attach_sheet_browser.cjs [outdir]
// STATIC_DIR=<other checkout>/static BEFORE=1 only takes the screenshots (for a before shot).
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'chats-attach-sheet-shots');
const SHELL = process.env.SHELL_DIR; assert.ok(SHELL, 'SHELL_DIR (a wizard-ux checkout) is required');
const BEFORE = process.env.BEFORE === '1';
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.png': 'image/png'};
const now = Date.now(), min = 60e3;
const PNG = fs.readFileSync(path.join(__dirname, '..', 'icon-192.png'));
const person = {id: 'ann', display_name: 'Ann Lee', identities: [{id: 'ann-i', network: 'telegram', kind: 'person', label: 'Ann Lee'}], labels: [], unread: 0, muted: false, low_priority: false,
  last: {text: 'Photos', timestamp: now - min, outgoing: true}, language: '', peer_read_ts: 0};
// Phone-shaped (4:3) photos: the grid's tiles are square anyway, as in Chats.
const album = [0, 1, 2].map(i => ({id: '$p' + i, album: 'matrix:$album', identity_id: 'ann-i', network: 'telegram', sender: 'You', outgoing: true, original: i === 0 ? 'Three photos' : '',
  timeline_order: i + 1, timestamp: now - min, msgtype: 'm.image', media: {w: 640, h: 480, mime: 'image/png', thumb: true}, reactions: []}));
// Two skins' tokens (a dark and a light one), as the shell pushes them to a hosted app.
const SKINS = {
  dark: {canvas: '#07050f', base: '#110d1f', chrome: '#161126', overlay: '#1b1530', surface: '#1d1733', 'surface-raised': '#262040', text: '#efeaff', 'text-secondary': '#c9c0e6', 'text-muted': '#8f86ad', border: '#3a3158', accent: '#a98bff', 'accent-soft': '#2c2350', 'on-accent': '#0b0716', 'reader-surface': '#15111f'},
  light: {canvas: '#f4f1ea', base: '#fbf8f1', chrome: '#efe9dc', overlay: '#e8e1d2', surface: '#f1ebdf', 'surface-raised': '#ffffff', text: '#2b2418', 'text-secondary': '#4d4434', 'text-muted': '#7c715d', border: '#d6ccb8', accent: '#9a5b14', 'accent-soft': '#f1e2cc', 'on-accent': '#ffffff', 'reader-surface': '#fffdf8'},
};
const shell = `<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="stylesheet" href="/wizard-os-home/core/chats.css"><style>html,body{margin:0;height:100%;background:#111}iframe{border:0;position:fixed;inset:0;width:100%;height:100%}</style></head>
<body><iframe id="frame" src="/"></iframe>
<script>window.WizCore = {apps: () => ({APPS: [{id: 'messenger', name: 'Messenger', url: '/', kind: 'web'}]})};</script>
<script src="/wizard-os-home/core/app-services-windows.js"></script><script src="/wizard-os-home/core/app-services-boundary.js"></script><script src="/wizard-os-home/core/app-services.js"></script><script src="/wizard-os-home/core/chat-kit.js"></script>
<script>WizAppServices.attach(document.getElementById('frame'), {appId: 'messenger', path: '/', isVisible: () => true});
// The shell's Back stack (core/escape-back.js): its own viewer first, then the app.
window.__back = () => WosChat.viewer.isOpen() ? (WosChat.viewer.close(), 'viewer') : WizAppServices.back(document.getElementById('frame'), () => {});</script></body></html>`;

async function open(browser, {phone, skin, shellFiles = true}) {
  const viewport = phone ? {width: 412, height: 860} : {width: 1280, height: 860};
  const ctx = await browser.newContext({viewport, deviceScaleFactor: 2, isMobile: phone, hasTouch: phone, colorScheme: skin === 'light' ? 'light' : 'dark',
    ...(phone ? {userAgent: 'Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36 WizardOS-Android/0.9.0'} : {})});
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const ownKey = '11'.repeat(32), identity = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
  await ctx.route('https://messenger.test/**', async route => {
    const req = route.request(), url = new URL(req.url()), p = url.pathname.slice(1);
    const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
    if (p === '__shell/') return route.fulfill({status: 200, contentType: 'text/html', body: shell});
    const core = /^wizard-os-home\/core\/([a-z-]+\.(js|css))$/.exec(p);
    if (core) {
      const f = path.join(SHELL, 'web/core', core[1]);
      if (!shellFiles && /^context-menu\./.test(core[1])) return route.fulfill({status: 404, body: ''});
      return fs.existsSync(f) ? route.fulfill({status: 200, contentType: TYPES[path.extname(f)], body: fs.readFileSync(f)}) : route.fulfill({status: 404, body: ''});
    }
    if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
    if (p === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: []})});
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity});
    if (p === 'api/contacts') return ok({contacts: []});
    if (p === 'api/invites') return ok({invites: []});
    if (p === 'api/dms') return ok({dms: []});
    if (p === 'api/unified/people') return ok({people: [person], seq: 5});
    if (p === 'api/unified/groups') return ok({groups: [], seq: 5});
    if (p === 'api/unified/people/ann') return ok({person, messages: album, has_more: false, next_cursor: null, seq: 5, typing: []});
    if (p.startsWith('api/unified/media/')) return route.fulfill({status: 200, contentType: 'image/png', body: PNG});
    if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
    if (p === 'api/drafts') return ok({drafts: []});
    if (p.startsWith('api/')) return ok({});
    const file = path.join(root, p || 'index.html');
    if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
  });
  await page.goto('https://messenger.test/__shell/');
  const app = page.frameLocator('#frame'), frame = () => page.frame({url: /messenger\.test\/$/});
  await app.locator('.u-person', {hasText: 'Ann Lee'}).first().waitFor({timeout: 20000});
  // What app-client's applyTheme does with the shell's appearance push.
  await frame().evaluate(t => { const r = document.documentElement; for (const [k, v] of Object.entries(t)) r.style.setProperty('--wz-' + k, v); r.dataset.wzHosted = ''; }, SKINS[skin]);
  await app.locator('.u-person', {hasText: 'Ann Lee'}).first().click();
  await app.locator('.u-album .u-media').nth(2).waitFor({timeout: 15000});
  await page.waitForTimeout(500);
  const tap = async loc => phone ? loc.tap() : loc.click();
  return {ctx, page, app, frame, errors, tap, shot: name => page.screenshot({path: path.join(out, `${phone ? 'phone' : 'desktop'}-${skin}-${name}.png`)})};
}

(async () => {
  const browser = await chromium.launch(), summary = [];
  for (const [phone, skin] of [[true, 'dark'], [true, 'light'], [false, 'dark']]) {
    const t = await open(browser, {phone, skin}), {page, app, tap} = t, where = `${phone ? 'phone' : 'desktop'} ${skin}`;
    await t.shot('thread');
    const plus = app.locator('.u-attach').first();
    await tap(plus); await page.waitForTimeout(300);
    await t.shot('menu');
    if (BEFORE) { await t.ctx.close(); continue; }
    // 1. The menu is Wizard's own (Chats'): opaque skin panel, round icon tiles, same items in the same order, no dimming.
    const menu = app.locator('.wos-context-menu');
    await menu.waitFor({timeout: 3000});
    const look = await menu.evaluate(m => ({cls: m.className, bg: getComputedStyle(m).backgroundColor, items: [...m.querySelectorAll('[role=menuitem]')].map(b => b.textContent.trim()),
      tiles: [...m.querySelectorAll('.wos-cm-tile svg')].length, tile: getComputedStyle(m.querySelector('.wos-cm-tile')).backgroundColor, dim: !!document.querySelector('.u-menu-layer')}));
    assert.match(look.cls, /wos-cm-icons/, `${where}: Wizard's icon menu`);
    assert.deepEqual(look.items, phone ? ['Photo or video', 'Camera', 'File'] : ['Photo or video', 'File'], `${where}: Chats' order`);
    assert.equal(look.tiles, look.items.length, `${where}: every item has its round icon tile`);
    assert.notEqual(look.bg, 'rgba(0, 0, 0, 0)', `${where}: opaque panel`);
    assert.notEqual(look.tile, 'rgba(0, 0, 0, 0)', `${where}: tinted tile`);
    assert.equal(look.dim, false, `${where}: the screen is not darkened`);
    assert.equal(await plus.getAttribute('aria-expanded'), 'true');
    // Back closes the menu only; the chat stays open.
    assert.equal(await page.evaluate(() => window.__back()), 'handled');
    await page.waitForTimeout(200);
    assert.equal(await app.locator('.wos-context-menu').count(), 0, `${where}: Back closes the menu`);
    assert.equal(await app.locator('.u-album').count(), 1, `${where}: Back left the chat open`);
    assert.equal(await plus.getAttribute('aria-expanded'), 'false');
    // An outside tap closes it.
    await tap(plus); await menu.waitFor({timeout: 3000});
    if (phone) await page.touchscreen.tap(300, 250); else await page.mouse.click(900, 250);
    await page.waitForTimeout(200);
    assert.equal(await app.locator('.wos-context-menu').count(), 0, `${where}: outside tap closes the menu`);
    // Each item opens the matching picker.
    const want = {'Photo or video': {accept: 'image/*,video/*', multiple: true, capture: null}, Camera: {accept: 'image/*', multiple: false, capture: 'environment'}, File: {accept: '*/*', multiple: true, capture: null}};
    for (const item of look.items) {
      await page.waitForTimeout(500);
      await tap(plus); await menu.waitFor({timeout: 3000});
      const [chooser] = await Promise.all([page.waitForEvent('filechooser', {timeout: 5000}), tap(menu.getByRole('menuitem', {name: item, exact: true}))]);
      const input = app.locator('.u-composer input[type=file], form input[type=file]').first();
      const got = {accept: await input.getAttribute('accept'), multiple: chooser.isMultiple(), capture: await input.getAttribute('capture')};
      assert.deepEqual(got, want[item], `${where}: ${item} opens its picker`);
      if (item !== 'Photo or video') continue;
      // 2. Three photos: Wizard's chip tray; Remove takes one out.
      await chooser.setFiles([0, 1, 2].map(i => ({name: `p${i}.png`, mimeType: 'image/png', buffer: PNG})));
      const chips = app.locator('.u-attach-strip .ch-att.ch-attimg');
      await chips.nth(2).waitFor({timeout: 10000});
      assert.equal(await app.locator('.u-attach-strip .ch-att').count(), 3, `${where}: three photo chips`);
      await page.waitForTimeout(300);
      await t.shot('tray');
      await tap(chips.nth(1).getByRole('button', {name: 'Remove'}));
      assert.equal(await app.locator('.u-attach-strip .ch-att').count(), 2, `${where}: remove keeps the others`);
    }
    // 3. Chats' grid: 3 photos = one wide on top, two square below, each rounded.
    const rects = await app.locator('.u-album .u-media').evaluateAll(els => els.map(el => { const r = el.getBoundingClientRect(); return {w: r.width, h: r.height, y: r.y, radius: parseFloat(getComputedStyle(el).borderTopLeftRadius)}; }));
    assert.ok(rects[0].w > rects[1].w * 1.9, `${where}: first photo spans the width`);
    assert.ok(rects[1].y > rects[0].y + rects[0].h - 1 && Math.abs(rects[1].y - rects[2].y) < 1, `${where}: two below it`);
    for (const r of rects) assert.ok(Math.abs(r.w - r.h) < 2, `${where}: square tiles (${r.w}x${r.h})`);
    assert.ok(rects.every(r => r.radius >= 10), `${where}: rounded tiles`);
    // Tap one: Wizard's viewer with the chat's photos; Back closes the viewer only.
    await tap(app.locator('.u-album .u-media').nth(1));
    await page.locator('.mviewer.open .mv-stage img').waitFor({timeout: 5000});
    const st = await page.evaluate(() => window.WosChat.viewer.state);
    assert.equal(st.open, true);
    assert.equal(st.n, 3, `${where}: the chat's photos swipe as one gallery`);
    await t.shot('viewer');
    assert.equal(await page.evaluate(() => window.__back()), 'viewer');
    await page.waitForTimeout(300);
    assert.equal(await page.evaluate(() => window.WosChat.viewer.state.open), false, `${where}: Back closes the viewer`);
    assert.equal(await app.locator('.u-album').count(), 1, `${where}: and the chat stays open`);
    assert.deepEqual(t.errors, [], `${where}: no page errors`);
    summary.push(`${where}: Wizard's menu, chip tray, Chats' grid, viewer and Back`);
    await t.ctx.close();
  }
  if (!BEFORE) {
    // Without Wizard's menu file (Messenger on its own), + still opens Messenger's own menu.
    const t = await open(browser, {phone: true, skin: 'dark', shellFiles: false});
    await t.tap(t.app.locator('.u-attach').first());
    await t.app.locator('.u-menu.u-attach-menu').waitFor({timeout: 3000});
    summary.push('no shell menu file: Messenger\'s own menu stands in');
    await t.ctx.close();
  }
  await browser.close();
  console.log(summary.join('\n')); console.log('pass chats_attach_sheet_browser');
})().catch(e => { console.error(e); process.exit(1); });
