// Issue 539: a WhatsApp chat whose contact sits under a privacy ID (LID) was titled with the masked number
// "+152****7550", so neither the name nor the full number found it. The box's own answers come from
// tests/whatsapp_lid_stage.py (real ConnectorInbox after one sync with a fake mautrix-whatsapp); this page serves them
// to the real view at phone size and checks the Inbox row, Search with the number in several formats, and the sender
// name in the shared group.
//   python tests/whatsapp_lid_stage.py <stage>   (REPO_DIR=<main checkout> for the before stage)
//   STAGE=<stage> node tests/whatsapp_lid_browser.cjs <outdir>   (BEFORE=1 STATIC_DIR=<main>/static: shots only;
//   LOOKED=<name> when the stage ran with that push name)
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const L = require('../static/app.js');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static'));
const stage = path.resolve(process.env.STAGE || 'whatsapp-lid-stage');
const out = path.resolve(process.argv[2] || 'whatsapp-lid-shots'); fs.mkdirSync(out, {recursive: true});
const BEFORE = !!process.env.BEFORE;
const read = f => JSON.parse(fs.readFileSync(path.join(stage, f)));
const PEOPLE = read('people.json'), GROUPS = read('groups.json'), THREADS = read('threads.json');
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const PRETTY = '+1 520-668-7550', MASK = /\*\*\*\*|∙∙/;
const TITLE = process.env.LOOKED || PRETTY; // LOOKED=<push name>: the stage ran with a push name the bridge knows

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
  await page.locator('.u-person', {hasText: 'Maria Lopez'}).waitFor({timeout: 15000});
  const list = await page.locator('#unified-inbox .u-list').innerText();
  results.listHasMasked = MASK.test(list);
  results.listHasTitle = list.includes(TITLE);
  await shot('list');
  results.search = {};
  for (const q of [PRETTY, '+15206687550', '520-668-7550', '(520) 668-7550', '5206687550']) {
    if (!(await page.locator('input.u-search').count())) await page.locator('#unified-inbox .u-header button[aria-label="Search"]').click();
    await page.locator('input.u-search').fill(q);
    await page.waitForTimeout(400);
    const names = await page.locator('.u-list .u-chat-result strong').allTextContents();
    results.search[q] = names;
    if (q === '520-668-7550') await shot('search');
  }
  await page.locator('input.u-search').fill('');
  await page.goBack().catch(() => {});
  await page.goto('https://messenger.test/');
  await page.locator('.u-person', {hasText: 'Hiking club'}).first().click();
  await page.locator('text=Trailhead at 7').first().waitFor({timeout: 10000});
  const thread = await page.locator('body').innerText();
  results.groupHasMasked = MASK.test(thread);
  results.groupHasSender = thread.includes(process.env.LOOKED || '+15206687550') || thread.includes(TITLE);
  await shot('group');
  results.errors = errors;
  fs.writeFileSync(path.join(out, 'results.json'), JSON.stringify(results, null, 1));
  console.log(JSON.stringify(results));
  await browser.close();
  if (BEFORE) return;
  assert.equal(results.listHasMasked, false, 'no masked number in the Inbox');
  assert.equal(results.listHasTitle, true, 'the chat shows the real number (or the push name)');
  for (const [q, names] of Object.entries(results.search)) assert.deepEqual(names, [TITLE], q);
  assert.equal(results.groupHasMasked, false, 'no masked sender in the shared group');
  assert.equal(results.groupHasSender, true, 'the group shows who wrote by name or number');
  assert.deepEqual(errors, []);
  console.log('ok');
})().catch(e => { console.error(e); process.exit(1); });
