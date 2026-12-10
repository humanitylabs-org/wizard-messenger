// Issue 728: photos in a LINE post a contact shares into a chat (not an album update) show as one album with the post
// text as caption. Before, the bridge sent only a notice ("You received a LINE post notification."). The rows below are
// what the box stores from the patched bridge's output (tests/test_line_post_photos.py feeds that output through the
// real ingest). Synthetic API only, no container: PLAYWRIGHT_MODULE=... node tests/line_post_photos_browser.cjs [outdir]
// BEFORE=1 renders the old notice (evidence only).
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'line-post-shots');
const before = process.env.BEFORE === '1';
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const now = Date.now(), min = 60e3;
const COLORS = {$red: '#c33', $green: '#3a6', $blue: '#36c'};
const svg = (fill, w, h) => `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}"><rect width="${w}" height="${h}" fill="${fill}"/></svg>`;
const TEXT = '3BR condo, 45 sqm, 2 baths\nNear BTS, 18,000/month';
const group = {id: 'eng', display_name: 'Khun Nok (agent)', identities: [{id: 'eng-i', network: 'line', kind: 'dm', label: 'Khun Nok (agent)'}], labels: [], unread: 0, muted: false, low_priority: false, last: {text: '[Photo]', timestamp: now - min, outgoing: false}, language: '', peer_read_ts: 0};
const base = {identity_id: 'eng-i', network: 'line', sender: 'Khun Nok (agent)', outgoing: false, reactions: []};
const photo = (id, i, original) => ({...base, id, original, timestamp: now - (9 - i) * 1000, timeline_order: i + 1, msgtype: 'm.image', album: 'line:post-644239773993271552', media: {w: 800, h: 600, mime: 'image/jpeg', thumb: true, album_index: i, album_count: 3}});
const OLD = [{...base, id: '$notice', original: 'You received a LINE post notification.\n\nPreview:\n' + TEXT, timestamp: now - min, timeline_order: 1, msgtype: 'm.notice'}];
const NEW = [photo('$red', 0, 'LINE post\n\n' + TEXT), photo('$green', 1, ''), photo('$blue', 2, '')];

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({viewport: {width: 412, height: 860}, deviceScaleFactor: 2, isMobile: true, hasTouch: true, colorScheme: 'dark'});
  await ctx.addInitScript(() => {
    const noop = () => {};
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop}};
    const mark = () => { const r = document.documentElement; if (!r) return false; r.dataset.wzHosted = ''; return true; };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const ownKey = '11'.repeat(32), identity = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
  const messages = before ? OLD : NEW;
  await page.route('https://messenger.test/**', async route => {
    const req = route.request(), url = new URL(req.url()), p = url.pathname.slice(1);
    const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
    if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
    if (p === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: []})});
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity});
    if (p === 'api/contacts') return ok({contacts: []});
    if (p === 'api/invites') return ok({invites: []});
    if (p === 'api/dms') return ok({dms: []});
    if (p === 'api/unified/people') return ok({people: [], seq: 5});
    if (p === 'api/unified/groups') return ok({groups: [group], seq: 5});
    if (p === 'api/unified/people/eng') return ok({person: group, messages, has_more: false, next_cursor: null, seq: 5, typing: []});
    if (p.startsWith('api/unified/media/')) return route.fulfill({status: 200, contentType: 'image/svg+xml', body: svg(COLORS[decodeURIComponent(p.split('/')[3] || '')] || '#888', 800, 600)});
    if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
    if (p.startsWith('api/')) return ok({});
    const file = path.join(root, p || 'index.html');
    if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
  });
  await page.goto('https://messenger.test/');
  await page.locator('.u-person', {hasText: 'Khun Nok'}).first().click({timeout: 20000});
  await page.locator(before ? '.u-timeline .u-row' : '.u-timeline img').first().waitFor({timeout: 15000});
  await page.waitForTimeout(800);
  const shot = path.join(out, before ? 'before.png' : 'after.png');
  await page.screenshot({path: shot});
  const albums = await page.locator('.u-timeline .u-album').count();
  const rows = await page.locator('.u-timeline .u-row').count();
  if (!before) {
    assert.equal(albums, 1, 'the post photos are one album');
    assert.equal(await page.locator('.u-timeline .u-album img').count(), 3, 'the album holds all three photos');
    assert.equal(rows, 1, 'one message for the post');
    const text = await page.locator('.u-timeline .u-row').first().innerText();
    assert.match(text, /3BR condo, 45 sqm/, 'the post text is the caption');
    assert.deepEqual(errors, []);
  }
  console.log(JSON.stringify({before, albums, rows, shot}));
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
