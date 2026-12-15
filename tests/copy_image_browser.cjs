// Issue 812 (switch copy-image, off by default): a photo message's menu (hold, or right-click) offers Copy image next to
// Save; it puts the picture on the clipboard as image/png, so it pastes into another chat, a doc or Wizard's Chats.
// An album copies the photo that was held. A JPEG original is turned into a PNG; an original this browser can't draw
// (HEIC) falls back to the screen copy. Where the browser has no image clipboard it says "Copy is not available here".
// Videos and text get no Copy image; text Copy, Save and the rest of the menu stay as they were, and with the switch
// off the menu is exactly as before.
// Synthetic API, no container: PLAYWRIGHT_MODULE=~/work/pw/node_modules/playwright [STATIC_DIR=<main>/static]
//   node tests/copy_image_browser.cjs [outdir]
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'copy-image-shots');
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const now = Date.now(), min = 60e3, PNG = fs.readFileSync(path.join(__dirname, '..', 'icon-192.png'));
const svg = (fill, w, h) => `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}"><rect width="${w}" height="${h}" fill="${fill}"/></svg>`;
const person = {id: 'ann', display_name: 'Ann Lee', identities: [{id: 'ann-i', network: 'telegram', kind: 'person', label: 'Ann Lee'}], labels: [], unread: 0, muted: false, low_priority: false, last: {text: 'See you at six', timestamp: now - min, outgoing: false}};
const base = (id, i, extra) => ({id, identity_id: 'ann-i', network: 'telegram', sender: 'Ann Lee', outgoing: false, original: '', translated: '', timestamp: now - (9 - i) * min, timeline_order: i + 1, reactions: [], ...extra});
const photo = (id, i, mime = 'image/jpeg') => base(id, i, {msgtype: 'm.image', media: {w: 800, h: 600, mime, thumb: true}});
const MESSAGES = [
  photo('$photo', 0),
  base('$video', 1, {msgtype: 'm.video', media: {w: 800, h: 600, mime: 'video/mp4', thumb: true}}),
  {...photo('$a1', 2), album: 'alb', photos: [photo('$a1', 2), photo('$a2', 2, 'image/heic')]},
  base('$text', 3, {msgtype: 'm.text', original: 'See you at six'}),
];

async function run(browser, {on, noClipboard = false}) {
  const ctx = await browser.newContext({viewport: {width: 412, height: 860}, deviceScaleFactor: 2, colorScheme: 'dark'});
  await ctx.grantPermissions(['clipboard-read', 'clipboard-write'], {origin: 'https://messenger.test'});
  await ctx.addInitScript(nc => {
    const noop = () => {};
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop}};
    if (nc) delete window.ClipboardItem;
    // What was written: the types of every ClipboardItem handed to the clipboard.
    window.__writes = [];
    const write = navigator.clipboard?.write?.bind(navigator.clipboard);
    if (write) navigator.clipboard.write = items => { window.__writes.push(items.map(i => [...i.types])); return write(items); };
  }, noClipboard);
  const page = await ctx.newPage(), errors = [], fetched = [];
  page.on('pageerror', e => errors.push(e.message));
  const ownKey = '11'.repeat(32), identity = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
  const SWITCHES = {contract: 'wizard.app-switches/1', switches: [{id: 'copy-image', name: 'Copy image', on, default: false, issues: ['humanitylabs-org/wizard-messenger#812']}]};
  await page.route('https://messenger.test/**', async route => {
    const req = route.request(), url = new URL(req.url()), p = url.pathname.slice(1);
    const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
    if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
    if (p === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(SWITCHES)});
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity});
    if (p === 'api/contacts') return ok({contacts: []});
    if (p === 'api/invites') return ok({invites: []});
    if (p === 'api/dms') return ok({dms: []});
    if (p === 'api/unified/people') return ok({people: [person], seq: 5});
    if (p === 'api/unified/groups') return ok({groups: [], seq: 5});
    if (p === 'api/unified/people/ann') return ok({person, messages: MESSAGES, has_more: false, next_cursor: null, seq: 5, typing: []});
    if (p.startsWith('api/unified/media/')) {
      const id = decodeURIComponent(p.slice('api/unified/media/'.length)), kind = url.searchParams.get('kind') || 'original';
      fetched.push(id + ':' + kind);
      // The original: a picture sent as JPEG (bytes the browser draws), and $a2 is an iPhone HEIC it can't draw.
      if (kind === 'original' && id === '$a2') return route.fulfill({status: 200, contentType: 'image/heic', body: Buffer.alloc(4000, 3)});
      if (kind === 'original') return route.fulfill({status: 200, contentType: 'image/jpeg', body: PNG});
      return route.fulfill({status: 200, contentType: 'image/svg+xml', body: svg(id === '$a2' ? '#d22' : '#36a', 800, 600)});
    }
    if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
    if (p.startsWith('api/')) return ok({});
    const file = path.join(root, p || 'index.html');
    if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
  });
  await page.goto('https://messenger.test/');
  await page.locator('.u-person', {hasText: 'Ann Lee'}).first().click({timeout: 20000});
  await page.locator('.u-row[data-id="$text"]').waitFor({timeout: 15000});
  await page.waitForTimeout(1500);
  const menu = page.locator('.u-menu[role="menu"]');
  const items = async () => (await menu.locator('.u-act').allTextContents()).map(s => s.trim());
  const close = async () => { await page.keyboard.press('Escape'); await menu.waitFor({state: 'detached', timeout: 3000}); await page.waitForTimeout(600); };
  const open = async target => { await target.scrollIntoViewIfNeeded(); await target.click({button: 'right'}); await menu.waitFor({timeout: 5000}); };
  const clip = () => page.evaluate(async () => {
    try {
      const [item] = await navigator.clipboard.read(), type = item.types.find(t => t.startsWith('image/'));
      if (!type) return {types: item.types};
      const blob = await item.getType(type), bmp = await createImageBitmap(blob), c = document.createElement('canvas');
      c.width = bmp.width; c.height = bmp.height; const g = c.getContext('2d'); g.drawImage(bmp, 0, 0);
      return {types: item.types, type, w: bmp.width, h: bmp.height, px: [...g.getImageData(Math.floor(bmp.width / 2), Math.floor(bmp.height / 2), 1, 1).data]};
    } catch (e) { return {error: String(e)}; }
  });
  const copy = async () => {
    await page.evaluate(() => navigator.clipboard.writeText('before').catch(() => {}));
    await menu.getByRole('menuitem', {name: 'Copy image'}).click();
    await page.locator('.u-toast').first().waitFor({timeout: 8000});
    const toast = await page.locator('.u-toast').allInnerTexts();
    await page.waitForTimeout(300);
    return {toast, clip: await clip()};
  };
  const tag = on ? (noClipboard ? 'on-noclip' : 'on') : 'off';
  const r = {tag, menus: {}, copies: {}, errors, fetched};
  for (const id of ['$photo', '$video', '$text']) {
    await open(page.locator(`.u-row[data-id="${id}"] .u-message`).first());
    r.menus[id] = await items();
    if (id === '$photo') await page.screenshot({path: path.join(out, `photo-menu-${tag}.png`)});
    await close();
  }
  // The album: right-click its second photo.
  await open(page.locator('.u-row[data-id="$a1"] .u-media').nth(1));
  r.menus.$a2 = await items(); await close();
  if (on) {
    await open(page.locator('.u-row[data-id="$photo"] .u-message').first());
    r.copies.$photo = await copy();
    await page.screenshot({path: path.join(out, `copied-${tag}.png`)});
    if (!noClipboard) {
      await page.waitForTimeout(1800);
      await open(page.locator('.u-row[data-id="$a1"] .u-media').nth(1));
      r.copies.$a2 = await copy();
    }
  }
  r.writes = await page.evaluate(() => window.__writes);
  console.log(JSON.stringify(r));
  await ctx.close();
  return r;
}

(async () => {
  const browser = await chromium.launch();
  try {
    const off = await run(browser, {on: false});
    assert.deepEqual(off.errors, []);
    for (const id of Object.keys(off.menus)) assert.ok(!off.menus[id].includes('Copy image'), 'off: no Copy image on ' + id);
    const on = await run(browser, {on: true});
    assert.deepEqual(on.errors, []);
    // Switch on: the photo menus gain Copy image right before Save; every other item and its order is unchanged.
    for (const id of ['$photo', '$a2']) {
      const want = [...off.menus[id]]; want.splice(want.findIndex(x => /^Save/.test(x)), 0, 'Copy image');
      assert.deepEqual(on.menus[id], want, id + ': Copy image before Save, the rest unchanged');
    }
    for (const id of ['$video', '$text']) assert.deepEqual(on.menus[id], off.menus[id], id + ': menu unchanged (no Copy image)');
    assert.ok(on.menus.$text.includes('Copy'), 'text Copy stays');
    // A JPEG original lands on the clipboard as image/png, at its own size.
    assert.deepEqual(on.copies.$photo.toast, ['Image copied']);
    assert.deepEqual(on.copies.$photo.clip.types, ['image/png'], 'the clipboard holds a PNG');
    assert.equal(on.copies.$photo.clip.w, 192, 'the original, not a thumbnail');
    assert.ok(on.fetched.includes('$photo:original'));
    // The album's held photo (an undrawable HEIC original) is copied from its screen copy: red, 800 wide.
    assert.deepEqual(on.copies.$a2.toast, ['Image copied']);
    assert.deepEqual(on.copies.$a2.clip.types, ['image/png']);
    assert.equal(on.copies.$a2.clip.w, 800);
    assert.ok(on.copies.$a2.clip.px[0] > 200 && on.copies.$a2.clip.px[2] < 60, 'the held photo ($a2, red), not the first: ' + on.copies.$a2.clip.px);
    assert.deepEqual(on.writes, [[['image/png']], [['image/png']]], 'each copy wrote one image/png ClipboardItem');
    const nc = await run(browser, {on: true, noClipboard: true});
    assert.deepEqual(nc.copies.$photo.toast, ['Copy is not available here'], 'no image clipboard: says so');
    assert.deepEqual(nc.copies.$photo.clip.types, ['text/plain'], 'clipboard untouched');
    console.log('copy_image_browser: ok');
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
