// Issue 763: WhatsApp chats take the name the owner saved for the contact (address book) first, then the contact's own
// WhatsApp name, then the number; a person merged with a LINE chat takes the saved name too. The box's own answers come
// from tests/saved_names_stage.py (real ConnectorInbox after an update, with a fake mautrix-whatsapp that names its
// contacts with the repo's template); this page serves them to the real view at phone size and checks the Inbox rows
// and a thread header.
//   python tests/saved_names_stage.py <stage>   (REPO_DIR=<main checkout> for the before stage)
//   STAGE=<stage> node tests/saved_names_browser.cjs <outdir>   (BEFORE=1 STATIC_DIR=<main>/static: shots only)
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const L = require('../static/app.js');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static'));
const stage = path.resolve(process.env.STAGE || 'saved-names-stage');
const out = path.resolve(process.argv[2] || 'saved-names-shots'); fs.mkdirSync(out, {recursive: true});
const BEFORE = !!process.env.BEFORE;
const read = f => JSON.parse(fs.readFileSync(path.join(stage, f)));
const PEOPLE = read('people.json'), GROUPS = read('groups.json'), THREADS = read('threads.json');
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};

(async () => {
  const browser = await chromium.launch(), results = {};
  const ctx = await browser.newContext({viewport: {width: 412, height: 860}, deviceScaleFactor: 2, isMobile: true, hasTouch: true, colorScheme: 'dark'});
  await ctx.addInitScript(() => {
    const noop = () => {};
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop}};
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const ownKey = '11'.repeat(32);
  const own = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
  await page.route('https://messenger.test/**', async route => {
    const req = route.request(), url = new URL(req.url()), p = url.pathname.slice(1);
    const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
    if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity: own});
    if (p === 'api/contacts') return ok({contacts: []});
    if (p === 'api/invites') return ok({invites: []});
    if (p === 'api/dms') return ok({dms: []});
    if (p === 'api/unified/people') return ok({people: PEOPLE, seq: 5});
    if (p === 'api/unified/groups') return ok({groups: GROUPS, seq: 5});
    if (p === 'api/unified/search') return ok({messages: [], next_cursor: null});
    const thread = /^api\/unified\/people\/([^/]+)$/.exec(p);
    if (thread) {
      const id = decodeURIComponent(thread[1]), pr = [...PEOPLE, ...GROUPS].find(x => x.id === id);
      return ok({person: pr, messages: THREADS[id] || [], has_more: false, next_cursor: null, seq: 5, typing: []});
    }
    if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
    if (p.startsWith('api/')) return ok({});
    const file = path.join(root, p || 'index.html');
    if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
  });
  const shot = name => page.screenshot({path: path.join(out, name + '.png')});
  await page.goto('https://messenger.test/');
  await page.locator('.u-person', {hasText: 'Dan the man'}).waitFor({timeout: 15000});
  results.rows = (await page.locator('#unified-inbox .u-person strong, #unified-inbox .u-person .u-name').allTextContents()).map(s => s.trim()).filter(Boolean);
  results.list = await page.locator('#unified-inbox .u-list').innerText();
  await shot('list');
  await page.locator('.u-person', {hasText: 'Message from Cy'}).first().click();
  await page.locator('text=Message from Cy').first().waitFor({timeout: 10000});
  await page.waitForTimeout(400);
  results.header = await page.locator('.u-thread-head, .u-thread header, header').first().innerText().catch(() => '');
  await shot('thread');
  results.errors = errors;
  fs.writeFileSync(path.join(out, 'results.json'), JSON.stringify(results, null, 1));
  console.log(JSON.stringify(results));
  await browser.close();
  if (BEFORE) return;
  for (const name of ['Ana Lopez', 'Bo Martins', 'Cy Okafor', 'Dan the man', 'Mum', '+1 555-555-0105']) assert.ok(results.list.includes(name), name);
  for (const name of ['+1 555-555-0101', 'bo 🌸', '✨Cy✨', 'Fay Silva']) assert.ok(!results.list.includes(name), name);
  assert.ok(results.header.includes('Cy Okafor'), 'thread header: ' + results.header);
  assert.deepEqual(errors, []);
  console.log('ok');
})().catch(e => { console.error(e); process.exit(1); });
