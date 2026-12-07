// Issue 670: Save in the full-screen video player and in a message's long-press menu on a video (and photos) saves the original on the phone. The menu
// used to click a detached <a download> at an address the box answers `inline`: no listener in the page or the shell
// ever saw that click, and Android's WebView plays an inline video instead of handing it to the download manager, so
// on the Android app nothing was saved. Now one route (saveMedia) checks the box has the file, then hands the
// original's address with `save=<name>` (the box answers it as an attachment named that) to a link in the page: the
// Android app's download manager, or the browser's own download (never held in page memory, so big videos save too).
// Synthetic API that answers like the box: `inline` for a plain media address, `attachment` for one with save=.
// PLAYWRIGHT_MODULE=~/work/pw/node_modules/playwright [STATIC_DIR=<main>/static] node tests/media_save_browser.cjs [outdir]
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'media-save-shots');
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const now = Date.now(), min = 60e3, VIDEO = Buffer.alloc(300000, 7), POSTER = fs.readFileSync(path.join(__dirname, '..', 'icon-192.png'));
const person = {id: 'ana', display_name: 'Ana Souza', identities: [{id: 'ana-i', network: 'telegram', kind: 'person', label: 'Ana'}], labels: [], unread: 0, muted: false, low_priority: false, last: {text: 'Video', timestamp: now - min, outgoing: false}};
const when = new Date(now - min), pad = n => String(n).padStart(2, '0');
const NAME = 'Messenger video ' + when.getFullYear() + '-' + pad(when.getMonth() + 1) + '-' + pad(when.getDate()) + ' ' + pad(when.getHours()) + '.' + pad(when.getMinutes()) + '.mp4';
const messages = [
  {id: 'ana-m1', sender: 'Ana Souza', outgoing: false, original: 'Look at this', translated: '', timestamp: now - 3 * min, identity_id: 'ana-i', network: 'telegram', reactions: [], msgtype: 'm.text'},
  {id: '$vid', sender: 'Ana Souza', outgoing: false, original: '', translated: '', timestamp: now - min, identity_id: 'ana-i', network: 'telegram', reactions: [], msgtype: 'm.video', media: {filename: 'video.mp4', size: VIDEO.length, mime: 'video/mp4', duration: 4000, w: 320, h: 240, thumb: true}},
];
async function run(browser, {android, missing, player}) {
  const ctx = await browser.newContext({viewport: {width: 412, height: 860}, deviceScaleFactor: 2, acceptDownloads: true,
    ...(android ? {userAgent: 'Mozilla/5.0 (Linux; Android 14) WizardOS-Android/0.10.112'} : {})});
  await ctx.addInitScript(() => {
    const noop = () => {}; window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop}};
    // What the shell's and the app frame's link handlers see (core/links.js, core/app-client.js listen on the document).
    window.__seen = []; document.addEventListener('click', e => { const a = e.target?.closest?.('a[download]'); if (a) window.__seen.push({href: a.href, name: a.download}); }, true);
  });
  const page = await ctx.newPage(), errors = [], media = [], downloads = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('download', d => downloads.push(d));
  const ownKey = '11'.repeat(32), own = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
  await page.route('https://messenger.test/**', async route => {
    const req = route.request(), url = new URL(req.url()), p = url.pathname.slice(1);
    const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
    if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity: own});
    if (p === 'api/contacts') return ok({contacts: []});
    if (p === 'api/invites') return ok({invites: []});
    if (p === 'api/dms') return ok({dms: []});
    if (p === 'api/unified/people') return ok({people: [person], seq: 5});
    if (p === 'api/unified/groups') return ok({groups: [], seq: 5});
    if (p === 'api/unified/people/ana') return ok({person, messages, has_more: false, next_cursor: null, seq: 5, typing: []});
    if (p.startsWith('api/unified/media/')) {
      if (url.searchParams.get('kind') === 'thumb') return route.fulfill({status: 200, contentType: 'image/png', body: POSTER});
      const save = url.searchParams.get('save');
      media.push({path: decodeURIComponent(p), save, range: req.headers().range || ''});
      if (missing) return route.fulfill({status: 404, contentType: 'application/json', body: JSON.stringify({ok: false, error: {code: 'not_found', message: 'Telegram no longer has this file'}})});
      const disposition = save ? 'attachment; filename="' + save.replace(/[^A-Za-z0-9._-]/g, '_') + '"' : 'inline; filename="video.mp4"';
      return route.fulfill({status: 200, headers: {'Content-Type': 'video/mp4', 'Content-Disposition': disposition, 'Content-Length': String(VIDEO.length)}, body: VIDEO});
    }
    if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
    if (p.startsWith('api/')) return ok({});
    const file = path.join(root, p || 'index.html');
    if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
  });
  const tag = (player ? 'player-' : 'menu-') + (android ? 'android' : 'browser') + (missing ? '-missing' : '');
  await page.goto('https://messenger.test/');
  await page.locator('.u-person', {hasText: 'Ana Souza'}).click();
  const bubble = page.locator('.u-media').last(); await bubble.waitFor({timeout: 15000});
  let save;
  if (player) {
    // The full-screen player (issue 379's videoView): Save sits in its controls next to the scrubber.
    await bubble.click();
    save = page.locator('.u-video-view').getByRole('button', {name: 'Save video'}); await save.waitFor({timeout: 5000});
    await page.evaluate(() => document.querySelector('.u-video-view video')?.pause());
  } else {
    await bubble.click({button: 'right'});
    save = page.getByRole('menuitem', {name: 'Save', exact: true}); await save.waitFor({timeout: 5000});
  }
  await page.screenshot({path: path.join(out, `open-${tag}.png`)});
  media.length = 0;
  await save.click();
  await page.waitForTimeout(1500);
  const seen = await page.evaluate(() => window.__seen), toast = await page.locator('.u-toast').allInnerTexts();
  await page.screenshot({path: path.join(out, `after-save-${tag}.png`)});
  const result = {tag, seen, media, toast, downloads: downloads.map(d => ({url: d.url(), name: d.suggestedFilename()})), errors};
  console.log(JSON.stringify(result));
  await ctx.close();
  return result;
}
(async () => {
  const browser = await chromium.launch();
  try {
    for (const [android, player] of [[true, false], [false, false], [true, true], [false, true]]) {
      const r = await run(browser, {android, player});
      assert.deepEqual(r.errors, []);
      // The link is in the page, so the shell (or the app frame's boundary client) sees it and the Android app gets it.
      assert.equal(r.seen.length, 1, r.tag + ': one download link the page and shell can see');
      const u = new URL(r.seen[0].href);
      assert.equal(decodeURIComponent(u.pathname), '/api/unified/media/$vid', r.tag + ': the original, not a view copy');
      assert.equal(u.searchParams.get('kind'), null, r.tag + ': no kind (the full original)');
      assert.equal(u.searchParams.get('save'), NAME, r.tag + ': the box is asked to answer it as an attachment named ' + NAME);
      assert.equal(r.seen[0].name, NAME);
      assert.ok(r.media.some(x => x.save === NAME && /^bytes=0-0$/.test(x.range)), r.tag + ': the box is asked first (one byte) whether it has the file');
      assert.equal(r.downloads.length, 1, r.tag + ': one download');
      assert.equal(r.downloads[0].name, NAME);
      assert.deepEqual(r.toast, ['Saved'], r.tag + ': says it saved');
    }
    for (const player of [false, true]) {
      const gone = await run(browser, {android: true, missing: true, player});
      assert.equal(gone.seen.length, 0, gone.tag + ': nothing handed over when the box has no file');
      assert.equal(gone.downloads.length, 0);
      assert.deepEqual(gone.toast, ['Telegram no longer has this file'], gone.tag + ': a plain error when it cannot save');
    }
    console.log('media_save_browser: ok');
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
