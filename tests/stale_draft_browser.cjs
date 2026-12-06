// Stale drafts (issue 651): the client shows exactly the drafts the box has. An agent's draft that this device opened
// (so the composer and this device's saved drafts held its words) and that the agent then deleted, or that was sent or
// discarded on another device, disappears from the chat list and the composer at the latest on a reload, and is never
// written back to the box. Words typed on this device that never reached the box still survive a reload.
// Synthetic, stateful drafts API; phone (412) and desktop (1280); normal and compact list.
// node tests/stale_draft_browser.cjs [outdir]   (STATIC_DIR=<other>/static runs the same steps on another build)
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'stale-draft-shots');
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const now = Date.now(), min = 60e3;
const ident = (id, net, kind, label) => [{id: id + '-i', network: net, kind, label}];
const person = (id, name, net, text, ago, extra = {}) => ({id, display_name: name, identities: ident(id, net, 'person', name), labels: [], unread: 0, muted: false, low_priority: false, last: {text, timestamp: now - ago * min, outgoing: false}, language: '', peer_read_ts: 0, ...extra});
const OWNER = {id: 'owner', name: 'You'}, AGENT = {id: 'hermes', name: 'Hermes'};

(async () => {
  const browser = await chromium.launch(), summary = [];
  for (const [label, viewport] of [['412', {width: 412, height: 860}], ['1280', {width: 1280, height: 860}]]) for (const view of ['chats', 'compact']) {
    const PEOPLE = [
      person('james', 'James Carter', 'whatsapp', 'On my way, 10 minutes', 2),
      person('kenji', 'Kenji Tanaka', 'line', 'See you tomorrow', 40),
      person('marco', 'Marco Bianchi', 'telegram', 'Invoice sent', 300),
      person('ana', 'Ana Souza', 'signal', 'Thanks!', 400),
      person('sunny', 'Sunny Lee', 'line', 'Ok', 500),
    ];
    const GROUPS = [
      {...person('fam', 'Family', 'whatsapp', 'Dinner Sunday?', 12), identities: ident('fam', 'whatsapp', 'group', 'Family'), last: {text: 'Dinner Sunday?', timestamp: now - 12 * min, sender: 'Ana Souza', outgoing: false}},
    ];
    // The box's drafts: three agent drafts (Marco, Ana, Family) and one the owner wrote on another device (Kenji).
    const drafts = new Map(Object.entries({
      d1: {id: 'd1', person_id: 'marco', identity_id: 'marco-i', state: 'draft', revision: 1, text: 'Here is the PDF', attachments: [], updated: now - 60e3, created_by: AGENT, updated_by: AGENT},
      d2: {id: 'd2', person_id: 'ana', identity_id: 'ana-i', state: 'draft', revision: 1, text: 'Thanks Ana, talk soon', attachments: [], updated: now - 90e3, created_by: AGENT, updated_by: AGENT},
      d3: {id: 'd3', person_id: 'fam', identity_id: 'fam-i', state: 'draft', revision: 1, text: 'Sunday works for us', attachments: [], updated: now - 80e3, created_by: AGENT, updated_by: AGENT},
      d4: {id: 'd4', person_id: 'kenji', identity_id: 'kenji-i', state: 'draft', revision: 2, text: 'Bring the documents', attachments: [], updated: now - 70e3, created_by: OWNER, updated_by: OWNER},
    }));
    const deleted = [], posted = [];
    let offline = false; // drafts writes fail (the box is unreachable) while set
    let seq = 0;
    const ctx = await browser.newContext({viewport, deviceScaleFactor: 1});
    await ctx.addInitScript(v => {
      const noop = () => {};
      window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop}};
      // Sunny's draft was kept on this device by an older Messenger (no link to a box draft); the box has none.
      try { if (!sessionStorage.getItem('seeded')) { localStorage.setItem('messenger.inboxView', v); localStorage.setItem('messenger-drafts-v2', JSON.stringify({sunny: {text: 'Happy birthday Sunny', at: Date.now() - 3600e3}})); sessionStorage.setItem('seeded', '1'); } } catch { /* fixture */ }
    }, view);
    const page = await ctx.newPage(), errors = [];
    page.on('pageerror', e => errors.push(e.message));
    const ownKey = '11'.repeat(32);
    const own = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
    const jpeg = Buffer.from([0xff, 0xd8, 0xff]);
    await page.route('https://messenger.test/**', async route => {
      const req = route.request(), url = new URL(req.url()), p = url.pathname.slice(1), m = req.method();
      const body = () => JSON.parse(req.postData() || '{}');
      const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
      const err = (status, code) => route.fulfill({status, contentType: 'application/json', body: JSON.stringify({ok: false, error: {code, message: code}})});
      if (p === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: []})});
      if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
      if (p === 'api/status') return ok({state: 'ready', account_configured: true});
      if (p === 'api/identity') return ok({identity: own});
      if (p === 'api/contacts') return ok({contacts: []});
      if (p === 'api/invites') return ok({invites: []});
      if (p === 'api/dms') return ok({dms: []});
      if (p === 'api/drafts' && m === 'GET') return ok({drafts: [...drafts.values()]});
      if (p.startsWith('api/drafts') && m !== 'GET' && offline) return err(503, 'server_restarting');
      if (p === 'api/drafts' && m === 'POST') {
        const b = body(), id = 'n' + (++seq); posted.push(b);
        const row = {id, person_id: b.person_id, identity_id: b.identity_id, state: 'draft', revision: 1, text: b.text, attachments: [], updated: Date.now(), created_by: OWNER, updated_by: OWNER};
        drafts.set(id, row); return ok({draft: row});
      }
      const one = /^api\/drafts\/([^/]+)$/.exec(p);
      if (one) {
        const row = drafts.get(one[1]); if (!row) return err(404, 'not_found');
        if (m === 'GET') return ok({draft: row});
        const b = body(); if (b.revision !== row.revision) return err(409, 'draft_changed');
        if (m === 'DELETE') { drafts.delete(row.id); deleted.push(row.id); return ok({deleted: true}); }
        Object.assign(row, {text: b.text, identity_id: b.identity_id, revision: row.revision + 1, updated: Date.now()});
        return ok({draft: row});
      }
      if (/^api\/drafts\/[^/]+\/attachments\/[^/]+$/.test(p)) return route.fulfill({status: 200, contentType: 'image/jpeg', body: jpeg});
      if (p === 'api/unified/people') return ok({people: PEOPLE, seq: 5});
      if (p === 'api/unified/groups') return ok({groups: GROUPS, seq: 5});
      const thread = /^api\/unified\/people\/([^/]+)$/.exec(p);
      if (thread) {
        const id = decodeURIComponent(thread[1]), pr = [...PEOPLE, ...GROUPS].find(x => x.id === id);
        return ok({person: pr, messages: [], has_more: false, next_cursor: null, seq: 5, typing: []});
      }
      if (p.endsWith('/read')) return ok({});
      if (p === 'api/unified/connectors') return ok({providers: ['whatsapp', 'telegram', 'signal', 'line'].map(network => ({network, label: network, supported: true, state: 'connected', flows: [], logins: [{id: 'l'}]}))});
      if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
      if (p.startsWith('api/')) return ok({});
      const file = path.join(root, p || 'index.html');
      if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
      return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
    });
    const tag = `${label}-${view}`;
    const shot = name => page.screenshot({path: path.join(out, `${name}-${tag}.png`)});
    const row = name => page.locator('#unified-inbox .u-person, #u-pane-list .u-person', {hasText: name}).first();
    // The row's draft mark: "Draft: …" in the normal list, the "Draft" chip in the compact one.
    const mark = async name => { const r = row(name); const el = r.locator(view === 'compact' ? '.u-state.draft' : '.u-snippet.draft'); return await el.count() ? (await el.innerText()).trim() : null; };
    const draftLine = text => view === 'compact' ? 'Draft' : 'Draft: ' + text;
    const box = page.locator('.u-composer textarea');
    const backToList = async () => {
      if (viewport.width < 700) await page.getByRole('button', {name: 'Back'}).first().click();
      else await row('James Carter').click(); // desktop: picking another chat leaves this one
      await page.waitForTimeout(400);
    };
    const open = async (name, text) => {
      await row(name).click(); await box.waitFor();
      for (let i = 0; i < 60 && (await box.inputValue()) !== text; i++) await page.waitForTimeout(150);
      assert.equal(await box.inputValue(), text, `${tag}: ${name} composer shows the box's draft`);
      await page.waitForTimeout(300);
      await backToList();
    };
    const reload = async () => { await page.reload(); await row('James Carter').waitFor({timeout: 15000}); await page.waitForTimeout(2300); };
    await page.goto('https://messenger.test/');
    await row('James Carter').waitFor({timeout: 15000});
    await page.waitForTimeout(2300); // the server draft index loads 1.5 s after mount
    assert.equal(await mark('Sunny Lee'), null, `${tag}: a draft an older version kept, gone from the box, is not shown`);
    // This device opens each chat, so its composer (and this device's saved drafts) hold the box's words.
    await open('Marco Bianchi', 'Here is the PDF');
    await open('Ana Souza', 'Thanks Ana, talk soon');
    await open('Family', 'Sunday works for us');
    await open('Kenji Tanaka', 'Bring the documents');
    for (const [n, t] of [['Marco Bianchi', 'Here is the PDF'], ['Ana Souza', 'Thanks Ana, talk soon'], ['Family', 'Sunday works for us'], ['Kenji Tanaka', 'Bring the documents']]) assert.equal(await mark(n), draftLine(t), `${tag}: ${n} shows its draft`);
    await shot('1-before');
    // On the box: the agent deletes Marco's draft, Ana's is sent from another device, Family's discarded there, and
    // the owner's Kenji draft is sent from the phone. Then a hard refresh.
    for (const id of ['d1', 'd2', 'd3', 'd4']) drafts.delete(id);
    const postsBefore = posted.length;
    await reload();
    for (const n of ['Marco Bianchi', 'Ana Souza', 'Family', 'Kenji Tanaka']) assert.equal(await mark(n), null, `${tag}: ${n}'s gone draft is not shown after a reload`);
    await shot('2-after-reload');
    // Opening the chat shows an empty composer, and nothing is written back to the box.
    await row('Marco Bianchi').click(); await box.waitFor(); await page.waitForTimeout(2500);
    assert.equal(await box.inputValue(), '', `${tag}: Marco's composer is empty`);
    await backToList(); await page.waitForTimeout(1500);
    assert.equal(posted.length, postsBefore, `${tag}: no gone draft was saved back to the box ${JSON.stringify(posted.slice(postsBefore))}`);
    assert.equal(await mark('Marco Bianchi'), null, `${tag}: Marco still clean`);
    // Without a reload too: a new agent draft shows, then disappears from the list on the next check once deleted.
    drafts.set('d5', {id: 'd5', person_id: 'ana', identity_id: 'ana-i', state: 'draft', revision: 1, text: 'See you at 6', attachments: [], updated: Date.now(), created_by: AGENT, updated_by: AGENT});
    await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange'))); await page.waitForTimeout(1200);
    await open('Ana Souza', 'See you at 6');
    drafts.delete('d5');
    await page.waitForTimeout(2200); // past the 2 s the last drafts list is reused
    await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange'))); await page.waitForTimeout(1500);
    assert.equal(await mark('Ana Souza'), null, `${tag}: Ana's deleted draft leaves the list without a reload`);
    // Words this device typed while the box could not take them still survive a reload, and reach the box later.
    offline = true;
    await row('James Carter').click(); await box.waitFor(); await box.fill('Running late, sorry'); await page.waitForTimeout(1500);
    if (viewport.width < 700) await page.getByRole('button', {name: 'Back'}).first().click(); else await row('Marco Bianchi').click();
    await page.waitForTimeout(500);
    await reload();
    assert.equal(await mark('James Carter'), draftLine('Running late, sorry'), `${tag}: unsaved words survive a reload`);
    offline = false;
    await row('James Carter').click(); await box.waitFor(); await page.waitForTimeout(2500);
    assert.equal(await box.inputValue(), 'Running late, sorry', `${tag}: unsaved words are back in the composer`);
    assert.ok([...drafts.values()].some(d => d.person_id === 'james' && d.text === 'Running late, sorry'), `${tag}: unsaved words reach the box`);
    assert.deepEqual(errors.filter(e => !/server_restarting|restarting/i.test(e)), [], `${tag}: no page errors`);
    summary.push(`${tag}: ok`);
    await ctx.close();
  }
  await browser.close();
  console.log(summary.join('\n'));
})().catch(e => { console.error(e); process.exit(1); });
