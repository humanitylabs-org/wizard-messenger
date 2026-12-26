// Report spam & block from the chat menu (issue 511, always on; issue 962 moved it out of the row's hold /
// right-click menu into the open chat's ⋯ only). A one-to-one chat's header ⋯ menu ends with "Report spam & block"
// on Telegram and Signal and "Block & delete" on WhatsApp, Instagram and Facebook; LINE chats and groups get
// nothing, and the hold / right-click menu never offers it at all (Mark as read/unread, Mute, Priority, Labels
// only). A confirm comes first; the chat leaves the list at once; a refusal brings it back with the bridge's own
// words; Settings › Blocked unblocks it again.
// Synthetic box only; phone + desktop.
// PLAYWRIGHT_MODULE=... [STATIC_DIR=...] [ONLY=412] node tests/spam_block_browser.cjs [outdir]
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {openSettings, ML} = require('./helpers/messages_list.cjs');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'spam-block-shots');
fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const now = Date.now(), min = 60e3, D = ':messenger.internal';
const person = (id, name, net, text, ago, kind = 'person') => ({id, display_name: name, identities: [{id: id + '-i', network: net, kind, label: name, address: '!' + id + D}],
  accounts: kind === 'person' ? [{network: net, value: id + '1', label: name}] : [], labels: [], unread: 1, unread_mentions: 0, muted: false, low_priority: false,
  last: {text, timestamp: now - ago * min, outgoing: false}, language: '', peer_read_ts: 0, last_read_ts: 0});
const VIEWPORTS = [['412', {width: 412, height: 860}], ['1280', {width: 1280, height: 860}]].filter(([l]) => !process.env.ONLY || process.env.ONLY === l);
(async () => {
  const browser = await chromium.launch(), summary = [];
  for (const [label, viewport] of VIEWPORTS) {
    const PEOPLE = [person('deals', 'Crypto Deals', 'telegram', '🚀 Earn 300% a week. Click t.me/xyz now', 2),
      person('fern', 'Fern Ito', 'whatsapp', 'Are we still on for Krabi?', 10), person('sig', 'Unknown', 'signal', 'Hey, is this Miguel? I have an offer', 12),
      person('ann', 'Ann Lee', 'line', 'Thanks!', 20)];
    const GROUPS = [person('team', 'Team', 'telegram', 'Lunch?', 30, 'group')];
    const box = {blocks: [], unblocks: [], blocked: new Map(), refuse: {fern: 'WhatsApp did not block them: not logged in'}};
    const ctx = await browser.newContext({viewport, deviceScaleFactor: 2, colorScheme: 'dark', isMobile: label === '412', hasTouch: label === '412'});
    await ctx.addInitScript(() => {
      const noop = () => {};
      window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop}};
    });
    const page = await ctx.newPage(), errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await page.route('https://messenger.test/**', async route => {
      const req = route.request(), url = new URL(req.url()), p = url.pathname.slice(1);
      const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
      const bad = (status, code, message) => route.fulfill({status, contentType: 'application/json', body: JSON.stringify({ok: false, error: {code, message}})});
      if (p === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: []})});
      if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
      if (p === 'api/status') return ok({state: 'ready', account_configured: true});
      if (p === 'api/identity') return ok({identity: {display_name: 'Owner'}});
      if (p === 'api/contacts') return ok({contacts: []});
      if (p === 'api/invites') return ok({invites: []});
      if (p === 'api/dms') return ok({dms: []});
      if (p === 'api/drafts') return ok({drafts: []});
      if (p === 'api/view/agents') return ok({wizard_agents: [], wizard_levels: []});
      if (p === 'api/unified/people') return ok({people: PEOPLE.filter(x => !box.blocked.has(x.id)), seq: 5});
      if (p === 'api/unified/groups') return ok({groups: GROUPS, seq: 5});
      if (p === 'api/unified/directory') return ok({people: PEOPLE, groups: GROUPS});
      if (p === 'api/unified/blocked') {
        return ok({blocked: [...box.blocked.values()]});
      }
      const act = /^api\/unified\/people\/([^/]+)\/(block|unblock)$/.exec(p);
      if (act) {
        const id = decodeURIComponent(act[1]), pr = PEOPLE.find(x => x.id === id), body = JSON.parse(req.postData() || '{}');
        await new Promise(r => setTimeout(r, 400)); // the bridge answers
        if (act[2] === 'unblock') { box.unblocks.push(id); box.blocked.delete(id); return ok({person_id: id, blocked: false}); }
        box.blocks.push({id, body});
        if (box.refuse[id]) return bad(502, 'block_refused', box.refuse[id]);
        box.blocked.set(id, {person_id: id, name: pr.display_name, networks: [pr.identities[0].network], reported: body.report === true, at: Date.now()});
        return ok({person_id: id, blocked: true, reported: body.report === true, networks: [pr.identities[0].network]});
      }
      const thread = /^api\/unified\/people\/([^/]+)$/.exec(p);
      if (thread) {
        const id = decodeURIComponent(thread[1]), pr = [...PEOPLE, ...GROUPS].find(x => x.id === id);
        if (!pr) return bad(404, 'not_found', 'Unknown chat');
        return ok({person: pr, messages: [{id: '$' + id, sender: '@x' + D, sender_name: pr.display_name, outgoing: false, original: pr.last.text, timestamp: pr.last.timestamp, msgtype: 'm.text', network: pr.identities[0].network, identity_id: pr.identities[0].id, reactions: []}], has_more: false, next_cursor: null, seq: 5, typing: []});
      }
      if (p.endsWith('/read')) return ok({});
      if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
      if (p.startsWith('api/')) return ok({});
      const file = path.join(root, p || 'index.html');
      if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
      return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
    });
    const shot = name => page.screenshot({path: path.join(out, `${name}-${label}.png`)});
    const phone = viewport.width < 600;
    const row = name => page.locator('.u-person', {hasText: name}).first();
    const rowMenu = async name => {
      const r = row(name);
      if (phone) { // a real touch long-press (CDP), not a contextmenu event
        const b = await r.boundingBox(), cdp = await ctx.newCDPSession(page), pt = {x: b.x + b.width / 2, y: b.y + b.height / 2};
        await cdp.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: [pt]});
        await page.waitForTimeout(650);
        await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []});
      } else await r.click({button: 'right'});
      await page.locator('.u-menu').waitFor({timeout: 5000});
      return page.locator('.u-menu .u-act').allInnerTexts();
    };
    const closeMenu = async () => { await page.keyboard.press('Escape'); await page.waitForFunction(() => !document.querySelector('.u-menu'), null, {timeout: 5000}); await page.waitForTimeout(500); };
    const back = async () => { if (phone) { await page.getByRole('button', {name: 'Back'}).first().click(); await page.locator('.u-person').first().waitFor({timeout: 5000}); await page.waitForTimeout(300); } };
    const open = async name => {
      // After a CDP touch long-press (rowMenu on phone) the first synthetic click can be eaten by swallowRelease.
      for (let i = 0; i < 3 && !(await page.locator('.u-thread-head', {hasText: name}).count()); i++) { await row(name).click(); await page.waitForTimeout(800); }
      await page.locator('.u-thread-head', {hasText: name}).waitFor({timeout: 10000}); await page.waitForTimeout(600);
    };
    const threadMenu = async () => { await page.getByRole('button', {name: 'Chat options'}).click(); await page.locator('.u-menu').waitFor({timeout: 5000}); return page.locator('.u-menu .u-act').allInnerTexts(); };
    const listed = () => page.locator('.u-list .u-person').evaluateAll(els => els.map(e => e.querySelector('.u-name, .u-person-name, strong')?.textContent || e.textContent));
    await page.goto('https://messenger.test/');
    await row('Crypto Deals').waitFor({timeout: 15000});
    await page.waitForTimeout(900); // switches load

    const blockLabel = items => items.find(t => /Report spam & block|Block & delete/.test(t));
    const offers = {};
    for (const name of ['Crypto Deals', 'Fern Ito', 'Unknown', 'Ann Lee']) {
      // Issue 962: the hold / right-click menu never offers it; it only ever lived in the open chat's ⋯.
      const rItems = await rowMenu(name);
      assert.equal(blockLabel(rItems), undefined, name + ': never in the hold menu: ' + JSON.stringify(rItems));
      if (name === 'Crypto Deals') { assert.deepEqual(rItems, ['Mark as read', 'Mute', 'Priority: Normal', 'Labels'], JSON.stringify(rItems)); await shot('row-menu'); }
      await closeMenu();
      await open(name);
      const tItems = await threadMenu();
      offers[name] = blockLabel(tItems) || null;
      if (offers[name]) assert.equal(tItems.at(-1), offers[name], name + ': the block item is last in the open chat\u2019s \u22ef: ' + JSON.stringify(tItems));
      if (name === 'Crypto Deals') await shot('thread-menu');
      await closeMenu();
      await back();
    }
    assert.deepEqual(offers, {'Crypto Deals': 'Report spam & block', 'Fern Ito': 'Block & delete', Unknown: 'Report spam & block', 'Ann Lee': null});
    // Groups: never (Groups tab when it exists), in either menu.
    const tab = page.getByRole('tab', {name: /Groups/});
    if (await tab.count()) {
      await tab.first().click(); await page.waitForTimeout(500);
      if (await row('Team').count()) { assert.equal(blockLabel(await rowMenu('Team')), undefined, 'no block in a group'); await closeMenu(); }
      const chats = page.getByRole('tab', {name: /Chats|All|Inbox/}); if (await chats.count()) { await chats.first().click(); await page.waitForTimeout(500); }
    }

    // Confirm first, from the open chat's ⋯: Cancel changes nothing.
    await open('Crypto Deals');
    await threadMenu();
    await page.getByRole('menuitem', {name: 'Report spam & block'}).click();
    const sheet = page.locator('.u-sheet[aria-label="Report spam & block?"]');
    await sheet.waitFor({timeout: 5000});
    assert.match(await sheet.innerText(), /Crypto Deals is reported to Telegram as spam and blocked there, and this chat leaves your Inbox\. You can unblock them in Settings › Blocked\./);
    await shot('confirm');
    await sheet.getByRole('button', {name: 'Cancel'}).click(); await page.waitForTimeout(500);
    assert.deepEqual(box.blocks, []);
    await back();
    assert.equal(await row('Crypto Deals').count(), 1);
    // Report & block: the row goes at once, the box is asked once, with the report.
    await open('Crypto Deals');
    await threadMenu();
    await page.getByRole('menuitem', {name: 'Report spam & block'}).click();
    await sheet.getByRole('button', {name: 'Report & block'}).click();
    await page.waitForTimeout(150);
    assert.equal(await row('Crypto Deals').count(), 0, 'the chat leaves the list at once');
    await page.locator('.u-toast', {hasText: 'Reported and blocked'}).waitFor({timeout: 5000});
    assert.deepEqual(box.blocks, [{id: 'deals', body: {report: true}}]);
    await shot('blocked');

    // From the open chat's ⋯: a refusal brings the chat back with the bridge's own words.
    await open('Fern Ito');
    const items = await threadMenu();
    assert.equal(items.at(-1), 'Block & delete', JSON.stringify(items));
    await page.getByRole('menuitem', {name: 'Block & delete'}).click();
    const sheet2 = page.locator('.u-sheet[aria-label="Block & delete?"]');
    await sheet2.waitFor({timeout: 5000});
    assert.match(await sheet2.innerText(), /Fern Ito is blocked on WhatsApp, and this chat leaves your Inbox/);
    await sheet2.getByRole('button', {name: 'Block'}).click();
    await page.locator('.u-toast', {hasText: 'WhatsApp did not block them: not logged in'}).waitFor({timeout: 5000});
    await shot('refused');
    if (phone) await page.waitForTimeout(300);
    assert.equal(await row('Fern Ito').count(), 1, 'a refused block keeps the chat');
    assert.deepEqual(box.blocks.map(b => b.id), ['deals', 'fern']);
    assert.deepEqual(box.blocks[1].body, {report: false});
    if (!phone) { await page.waitForTimeout(100); }
    else if (await page.locator('.u-thread-head').count() && !(await row('Fern Ito').isVisible())) await back();

    // Settings › Blocked: Unblock brings the chat back.
    await page.waitForTimeout(8200); // the refusal toast goes
    if (phone && await page.getByRole('button', {name: 'Back'}).count() && !(await page.locator(ML.filter).first().isVisible())) await back();
    await openSettings(page);
    const blockedList = page.locator('.u-blocked:not([hidden])');
    await blockedList.waitFor({timeout: 8000});
    assert.match(await blockedList.innerText(), /Blocked\s+Crypto Deals\s+Reported and blocked on Telegram\s+Unblock/);
    await blockedList.scrollIntoViewIfNeeded();
    await shot('settings-blocked');
    await page.getByRole('button', {name: 'Unblock Crypto Deals'}).click();
    await page.locator('.u-toast', {hasText: 'Unblocked Crypto Deals'}).waitFor({timeout: 5000});
    await blockedList.waitFor({state: 'hidden', timeout: 5000});
    assert.deepEqual(box.unblocks, ['deals']);
    await page.keyboard.press('Escape'); await page.waitForTimeout(600);
    if (await page.locator('.u-sheet').count()) { await page.locator('.u-sheet').getByRole('button', {name: 'Close'}).first().click().catch(() => {}); await page.waitForTimeout(500); }
    await row('Crypto Deals').waitFor({timeout: 5000});
    assert.deepEqual(errors, []);
    summary.push(label + ' ok');
    await ctx.close();
  }
  await browser.close();
  console.log(summary.join('\n'));
})().catch(e => { console.error(e); process.exit(1); });
