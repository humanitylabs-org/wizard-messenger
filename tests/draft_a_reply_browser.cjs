// Draft a reply (issue 566, on for everyone; issue 962 moved it out of the row's hold / right-click menu into the
// open chat's ⋯ only, and dropped the greyed item without Draft-only). The open chat's ⋯ offers "Draft a reply",
// which asks the agent for ONE draft now without watching the chat. While the request is open the composer shows
// "Agent is drafting…" with Cancel; once the agent saves a draft (the box clears the request) the line goes and
// the draft lands in the composer. With no agent at Draft-only the item is simply absent, in any menu.
// Synthetic API only; phone (412) + desktop (1280).
// PLAYWRIGHT_MODULE=... node tests/draft_a_reply_browser.cjs [outdir]
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'draft-a-reply-shots');
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const now = Date.now(), min = 60e3;
const ident = (id, net, label) => [{id: id + '-i', network: net, kind: 'person', label}];
const person = (id, name, net, text, ago, extra = {}) => ({id, display_name: name, identities: ident(id, net, name), labels: [], unread: 0, muted: false, low_priority: false, last: {text, timestamp: now - ago * min, outgoing: true}, language: '', peer_read_ts: 0, last_read_ts: 0, ...extra});
const runs = [['412', {width: 412, height: 860}, 'draft_only'], ['1280', {width: 1280, height: 860}, 'draft_only'],
  ['412-readonly', {width: 412, height: 860}, 'read_only']];
(async () => {
  const browser = await chromium.launch(), summary = [];
  for (const [tag, viewport, level] of runs) {
    const PEOPLE = [person('james', 'James Carter', 'whatsapp', 'See you Tuesday then', 2)];
    let DRAFTS = [];
    const watch = {watched: [], all_unread: false, stats: {sent_as_drafted: 0, edited: 0, discarded: 0, total: 0}, requested: {}};
    const box = {posts: []};
    const ctx = await browser.newContext({viewport, deviceScaleFactor: 2, colorScheme: 'dark', isMobile: viewport.width < 600, hasTouch: viewport.width < 600});
    await ctx.addInitScript(() => {
      const noop = () => {};
      window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop}};
    });
    const page = await ctx.newPage(), errors = [];
    page.on('pageerror', e => errors.push(e.message));
    const ownKey = '11'.repeat(32), own = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
    const LV = [['no_access', 'No access'], ['read_only', 'Read-only'], ['draft_only', 'Draft-only']];
    const state = () => ({on: true, ...watch, request_ttl: 1800000});
    await page.route('https://messenger.test/**', async route => {
      const req = route.request(), url = new URL(req.url()), p = url.pathname.slice(1);
      const body = () => JSON.parse(req.postData() || '{}');
      const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
      if (p === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: []})});
      if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
      if (p === 'api/status') return ok({state: 'ready', account_configured: true});
      if (p === 'api/identity') return ok({identity: own});
      if (p === 'api/contacts') return ok({contacts: []});
      if (p === 'api/invites') return ok({invites: []});
      if (p === 'api/dms') return ok({dms: []});
      if (p === 'api/view/agents') return ok({wizard_agents: [{id: 'hermes', label: 'Oscar', level, level_label: level, main: true}], wizard_levels: LV.map(([id, l]) => ({id, label: l})), agents: [], app_key: {level: 'no_access'}, levels: [], log: []});
      if (p === 'api/drafts') {
        if (req.method() === 'POST') { const b = body(), row = {id: 'own' + DRAFTS.length, person_id: b.person_id, identity_id: b.identity_id, state: 'draft', revision: 1, text: b.text, attachments: [], updated: Date.now(), created_by: {id: 'owner', name: 'You'}}; DRAFTS.push(row); return ok({draft: row}); }
        return ok({drafts: DRAFTS});
      }
      const d = /^api\/drafts\/([^/]+)$/.exec(p);
      if (d && req.method() === 'DELETE') { DRAFTS = DRAFTS.filter(x => x.id !== d[1]); return ok({deleted: true}); }
      if (d && req.method() === 'POST') { const b = body(), row = DRAFTS.find(x => x.id === d[1]); if (row) Object.assign(row, {text: b.text, revision: row.revision + 1, updated: Date.now(), updated_by: {id: 'owner', name: 'You'}}); return ok({draft: row}); }
      if (d) return ok({draft: DRAFTS.find(x => x.id === d[1])});
      if (p === 'api/unified/draft-watch') {
        if (req.method() === 'POST') {
          const b = body(); box.posts.push(b);
          if ('once' in b) {
            if (b.once) watch.requested = {...watch.requested, [b.person_id]: Date.now()}; else { const r = {...watch.requested}; delete r[b.person_id]; watch.requested = r; }
          } else if (b.person_id) watch.watched = b.on ? [...new Set([...watch.watched, b.person_id])] : watch.watched.filter(x => x !== b.person_id);
        }
        return ok(state());
      }
      if (p === 'api/unified/people') return ok({people: PEOPLE, seq: 5});
      if (p === 'api/unified/groups') return ok({groups: [], seq: 5});
      if (p === 'api/unified/directory') return ok({people: PEOPLE, groups: []});
      const thread = /^api\/unified\/people\/([^/]+)$/.exec(p);
      if (thread) return ok({person: PEOPLE[0], messages: [{id: 'm0', person_id: 'james', identity_id: 'james-i', network: 'whatsapp', sender: 'James Carter', outgoing: false, original: 'Can you do Tuesday at 3?', timestamp: now - 5 * min, msgtype: 'm.text'}, {id: 'm1', person_id: 'james', identity_id: 'james-i', network: 'whatsapp', sender: 'You', outgoing: true, original: 'See you Tuesday then', timestamp: now - 2 * min, msgtype: 'm.text'}], has_more: false, next_cursor: null, seq: 5, typing: []});
      if (p.endsWith('/read')) return ok({});
      if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
      if (p.startsWith('api/')) return ok({});
      const file = path.join(root, p || 'index.html');
      if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
      return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
    });
    const shot = name => page.screenshot({path: path.join(out, `${name}-${tag}.png`)});
    await page.goto('https://messenger.test/');
    const row = page.locator('.u-person', {hasText: 'James Carter'});
    await row.waitFor({timeout: 15000});
    await page.waitForTimeout(1200); // switches + draft-watch + agents sync
    const phone = viewport.width < 600;
    const items = () => page.locator('.u-menu .u-act').allInnerTexts();
    const rowMenu = async () => {
      if (phone) {
        const b = await row.boundingBox(), cdp = await ctx.newCDPSession(page), pt = {x: b.x + b.width / 2, y: b.y + b.height / 2};
        await cdp.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: [pt]});
        await page.waitForTimeout(650);
        await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []});
      } else await row.click({button: 'right'});
      await page.locator('.u-menu').waitFor({timeout: 5000});
      return items();
    };
    const closeMenu = async () => { await page.keyboard.press('Escape'); await page.waitForFunction(() => !document.querySelector('.u-menu'), null, {timeout: 5000}); };
    const headMenu = async () => { await page.locator('[aria-label="Chat options"]').last().click(); await page.locator('.u-menu').waitFor({timeout: 5000}); return items(); };
    const line = page.locator('.u-composer .u-drafting').last();
    const openChat = async () => {
      for (let i = 0; i < 3 && !(await page.locator('.u-composer textarea').count()); i++) { await row.click(); await page.waitForTimeout(1500); }
      await page.locator('.u-composer textarea').waitFor({timeout: 10000});
    };
    let list = await rowMenu();
    // Issue 962: the hold / right-click menu never offers Draft a reply (or Agent keeps a draft ready) at all now.
    assert.ok(!list.includes('Draft a reply') && !list.includes('Agent keeps a draft ready'), JSON.stringify(list));
    await shot('row-menu');
    await closeMenu();
    await openChat();
    if (level === 'read_only') {
      list = await headMenu();
      assert.equal(await page.locator('.u-menu .u-act', {hasText: 'Draft a reply'}).count(), 0, 'no disabled item without Draft-only: ' + JSON.stringify(list));
      await shot('thread-menu');
      await closeMenu();
    } else {
      list = await headMenu();
      assert.ok(list.includes('Draft a reply'), JSON.stringify(list));
      await shot('thread-menu');
      await page.locator('.u-menu .u-act', {hasText: 'Draft a reply'}).click();
      await page.waitForFunction(() => !document.querySelector('.u-menu'));
      assert.deepEqual(box.posts.at(-1), {person_id: 'james', once: true});
      assert.deepEqual(watch.watched, [], 'never turns on the watch');
      await page.waitForTimeout(600);
      await page.waitForFunction(() => [...document.querySelectorAll('.u-composer .u-drafting')].some(el => !el.hidden && el.offsetHeight > 0), null, {timeout: 5000});
      assert.match(await line.innerText(), /Agent is drafting…/);
      await shot('drafting');
      list = await headMenu();
      assert.ok(list.includes('Cancel Draft a reply'), JSON.stringify(list));
      await closeMenu();
      // The agent saves a draft: the box clears the request; the line goes and the draft lands in the composer.
      DRAFTS = [{id: 'a1', person_id: 'james', identity_id: 'james-i', state: 'draft', revision: 1, text: 'Great, see you Tuesday at 3!', attachments: [], updated: Date.now(), created_by: {id: 'agent:a', name: 'Oscar'}, agent_text: 'Great, see you Tuesday at 3!'}];
      watch.requested = {};
      const t0 = Date.now();
      await page.waitForFunction(() => document.querySelector('.u-composer textarea')?.value === 'Great, see you Tuesday at 3!', null, {timeout: 12000});
      await page.waitForFunction(() => [...document.querySelectorAll('.u-composer .u-drafting')].every(el => el.hidden), null, {timeout: 5000});
      summary.push(`${tag}: draft in composer ${Date.now() - t0} ms after the agent saved it`);
      await shot('drafted');
      // Ask again from the header ⋯, then Cancel from the line.
      list = await headMenu();
      assert.ok(list.includes('Draft a reply'), JSON.stringify(list));
      await page.locator('.u-menu .u-act', {hasText: 'Draft a reply'}).click();
      await page.waitForFunction(() => [...document.querySelectorAll('.u-composer .u-drafting')].some(el => !el.hidden), null, {timeout: 5000});
      await line.locator('.u-drafting-cancel').click();
      await page.waitForFunction(() => [...document.querySelectorAll('.u-composer .u-drafting')].every(el => el.hidden), null, {timeout: 5000});
      assert.deepEqual(box.posts.slice(-2), [{person_id: 'james', once: true}, {person_id: 'james', once: false}]);
      assert.deepEqual(watch.requested, {});
      assert.deepEqual(watch.watched, []);
    }
    assert.deepEqual(errors, [], 'no page errors');
    summary.push(`${tag}: ok`);
    await ctx.close();
  }
  await browser.close();
  console.log(summary.join('\n'));
})().catch(e => { console.error(e); process.exit(1); });
