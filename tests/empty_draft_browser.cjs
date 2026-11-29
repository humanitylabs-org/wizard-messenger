// Empty drafts (issue 505): a server draft with no words and no attachments never shows "Draft:" (or the compact
// "Draft" chip) in the chat list and never pins its chat to the top; opening that chat removes it from the box; clearing
// a draft's words in the composer removes it too, so nothing comes back on the next poll or after a reload. Real drafts
// (words, or only an attachment, or an agent's) still show as before.
// Synthetic, stateful drafts API; phone (412) and desktop (1280); normal and compact list.
// node tests/empty_draft_browser.cjs [outdir]   (STATIC_DIR=<other>/static runs the same steps on another build)
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'empty-draft-shots');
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
    ];
    const GROUPS = [
      {...person('fam', 'Family', 'whatsapp', 'Dinner Sunday?', 12), identities: ident('fam', 'whatsapp', 'group', 'Family'), last: {text: 'Dinner Sunday?', timestamp: now - 12 * min, sender: 'Ana Souza', outgoing: false}},
    ];
    // The box's drafts: Family's is empty (no words, no files), the cause in issue 505. Marco's is an agent's draft
    // with words, Ana's only has a photo.
    const drafts = new Map(Object.entries({
      e1: {id: 'e1', person_id: 'fam', identity_id: 'fam-i', state: 'draft', revision: 3, text: '', attachments: [], updated: now - 5 * min, created_by: OWNER, updated_by: OWNER},
      d1: {id: 'd1', person_id: 'marco', identity_id: 'marco-i', state: 'draft', revision: 1, text: 'Here is the PDF', attachments: [], updated: now - 60e3, created_by: AGENT, updated_by: AGENT},
      d2: {id: 'd2', person_id: 'ana', identity_id: 'ana-i', state: 'draft', revision: 1, text: '', attachments: [{id: 'a1', name: 'photo.jpg', mime: 'image/jpeg', bytes: 3}], updated: now - 90e3, created_by: OWNER, updated_by: OWNER},
    }));
    const deleted = [];
    let seq = 0;
    const ctx = await browser.newContext({viewport, deviceScaleFactor: 1});
    await ctx.addInitScript(v => {
      const noop = () => {};
      window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop}};
      try { if (!sessionStorage.getItem('seeded')) { localStorage.setItem('messenger.inboxView', v); sessionStorage.setItem('seeded', '1'); } } catch { /* fixture */ }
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
      if (p === 'api/drafts' && m === 'POST') {
        const b = body(), id = 'n' + (++seq);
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
    const order = () => page.$$eval('.u-list .u-person strong', els => els.map(e => e.firstChild?.textContent || e.textContent)).then(n => n.filter(x => !['Agent', 'Reports'].includes(x))); // the pinned Agent/Reports rows are not chats
    // The row's draft mark: "Draft: …" in the normal list, the "Draft" chip in the compact one.
    const mark = async name => { const r = row(name); const el = r.locator(view === 'compact' ? '.u-state.draft' : '.u-snippet.draft'); return await el.count() ? (await el.innerText()).trim() : null; };
    const waitMark = async (name, want, ms = 12000) => {
      const end = Date.now() + ms; let got;
      while (Date.now() < end) { got = await mark(name); if (want instanceof RegExp ? want.test(got || '') : got === want) return got; await page.waitForTimeout(150); }
      await shot('fail');
    throw new Error(`${tag}: ${JSON.stringify([...drafts.values()].map(d => [d.person_id, d.text]))} ${name} draft mark ${JSON.stringify(got)}, wanted ${want}`);
    };
    const backToList = async () => {
      if (viewport.width < 700) await page.getByRole('button', {name: 'Back'}).first().click();
      else await row('James Carter').click(); // desktop: picking another chat leaves this one
      await page.waitForTimeout(400);
    };
    await page.goto('https://messenger.test/');
    await row('James Carter').waitFor({timeout: 15000});
    const draftLine = view === 'compact' ? 'Draft' : null;
    await waitMark('Marco Bianchi', draftLine || 'Draft: Here is the PDF');
    await waitMark('Ana Souza', draftLine || 'Draft: 1 attachment');
    await page.waitForTimeout(1800); // the server draft index loads 1.5 s after mount
    await shot('1-list');
    // 1. The empty draft: no mark, and Family is not pinned above the chats with real drafts or newer messages.
    assert.equal(await mark('Family'), null, `${tag}: empty draft shows no Draft mark`);
    let names = await order();
    assert.deepEqual(names.slice(0, 2).sort(), ['Ana Souza', 'Marco Bianchi'], `${tag}: real drafts lead ${JSON.stringify(names)}`);
    assert.ok(names.indexOf('Family') > names.indexOf('James Carter'), `${tag}: Family sorts by its last message ${JSON.stringify(names)}`);
    // Opening the chat with the empty draft removes it from the box: nothing comes back on a later poll.
    await row('Family').click();
    await page.locator('.u-composer textarea').waitFor();
    for (let i = 0; i < 40 && !deleted.includes('e1'); i++) await page.waitForTimeout(150);
    assert.ok(deleted.includes('e1'), `${tag}: the empty server draft was deleted on open`);
    await backToList();
    assert.equal(await mark('Family'), null, `${tag}: still no mark after leaving`);
    // 2. Words typed and left: "Draft: <words>". Back, delete all words, leave: gone, and gone after a reload.
    await row('Kenji Tanaka').click();
    const box = page.locator('.u-composer textarea'); await box.waitFor();
    await box.fill('Bring the documents');
    await page.waitForTimeout(1200); // autosave
    await backToList();
    await waitMark('Kenji Tanaka', draftLine || 'Draft: Bring the documents');
    await row('Kenji Tanaka').click(); await box.waitFor();
    for (let i = 0; i < 40 && (await box.inputValue()) !== 'Bring the documents'; i++) await page.waitForTimeout(150);
    await box.fill('');
    await page.waitForTimeout(1200);
    await backToList();
    await page.waitForTimeout(500);
    assert.equal(await mark('Kenji Tanaka'), null, `${tag}: cleared draft mark gone`);
    assert.ok(![...drafts.values()].some(d => d.person_id === 'kenji'), `${tag}: cleared draft deleted from the box`);
    await page.reload(); await row('James Carter').waitFor({timeout: 15000}); await page.waitForTimeout(2200);
    assert.equal(await mark('Kenji Tanaka'), null, `${tag}: still gone after reload`);
    assert.equal(await mark('Family'), null, `${tag}: Family still clean after reload`);
    // 3 + 4. Attachment-only and agent drafts show exactly as before.
    assert.equal(await mark('Ana Souza'), draftLine || 'Draft: 1 attachment', `${tag}: attachment-only draft shows`);
    assert.equal(await mark('Marco Bianchi'), draftLine || 'Draft: Here is the PDF', `${tag}: agent draft shows`);
    // A second empty draft arriving while the list is open (another device, an emptied stack) stays hidden.
    drafts.set('e2', {id: 'e2', person_id: 'james', identity_id: 'james-i', state: 'draft', revision: 1, text: '  \n ', attachments: [], updated: Date.now(), created_by: OWNER, updated_by: OWNER});
    await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
    await page.waitForTimeout(1500);
    assert.equal(await mark('James Carter'), null, `${tag}: a blank draft arriving later shows nothing`);
    await shot('2-after');
    assert.deepEqual(errors, [], `${tag}: no page errors`);
    summary.push(`${tag}: ok`);
    await ctx.close();
  }
  await browser.close();
  console.log(summary.join('\n'));
})().catch(e => { console.error(e); process.exit(1); });
