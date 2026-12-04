// Issue 624: a photo this phone can't draw ("The source image could not be decoded.") never shows a raw browser error
// and is never dropped. Picked, it stays in the box as a file and goes out as the original file; saved in a draft, it
// loads as a file tile and the rest of the draft still loads.
// Usage: AGENT_STAGE_DIR=<dir> python3 tests/agent_drafts_stage.py <port> &
//        AGENT_STAGE_DIR=<dir> SHELL_DIR=<wizard-ux>/web node tests/undecodable_photo_browser.cjs
// STATIC_DIR=<other>/static runs another unified.js (before). SHOTS=<dir> saves phone shots (412 px wide).
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR || '/tmp/agentkeys';
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const auth = {Authorization: 'Bearer ' + st.agents.Oscar};
const staticDir = process.env.STATIC_DIR || path.join(__dirname, '../static');
const drafts = async () => (await (await fetch(st.origin + '/api/drafts', {headers: auth})).json()).result.drafts.filter(d => d.person_id === st.alice);
const until = async (fn, what, ms = 30000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await fn()) return; await new Promise(r => setTimeout(r, 150)); } throw new Error('timed out: ' + what); };
// An iPhone/Samsung HEIF original that reached the picker as image/jpeg, and bytes that start like a JPEG but are not one.
const HEIC = fs.readFileSync(path.join(__dirname, 'fixtures/photo-96x64.heic'));
const BROKEN = Buffer.concat([Buffer.from([0xff, 0xd8, 0xff, 0xe0]), Buffer.alloc(4000, 0x5a)]);
const PNG = fs.readFileSync(path.join(__dirname, '../evidence/01-chats.png'));
const CASES = (process.env.CASES || '1,2,3').split(',');
const RAW = /could not be decoded|InvalidStateError|EncodingError|DOMException/i;

async function serve(ctx) {
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route(/\/(unified\.js|unified\.css)(\?|$)/, route => {
    const file = path.basename(new URL(route.request().url()).pathname);
    return route.fulfill({status: 200, contentType: file.endsWith('.js') ? 'text/javascript' : 'text/css', body: fs.readFileSync(path.join(staticDir, file))});
  });
  await ctx.route('**/wizard-os-home/**', r => {
    if (!process.env.SHELL_DIR) return r.continue();
    const file = path.join(process.env.SHELL_DIR, 'core', path.basename(new URL(r.request().url()).pathname));
    return r.fulfill({status: 200, contentType: file.endsWith('.css') ? 'text/css' : 'text/javascript', body: fs.existsSync(file) ? fs.readFileSync(file) : ''});
  });
}
async function open(browser) {
  const ctx = await browser.newContext({viewport: {width: 412, height: 860}, isMobile: true, hasTouch: true});
  await serve(ctx);
  const sends = [], uploads = [];
  await ctx.route(/\/api\/unified\/people\/[^/]+\/upload\?/, r => { const q = new URL(r.request().url()).searchParams; uploads.push(q.get('kind') + ':' + (q.get('name') || '')); return r.continue(); });
  await ctx.route(/\/api\/unified\/people\/[^/]+\/send(\?|$)/, r => { sends.push(JSON.parse(r.request().postData() || '{}')); return r.continue(); });
  const page = await ctx.newPage(), errors = [], toasts = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.exposeFunction('__toast', t => toasts.push(t));
  await page.addInitScript(() => new MutationObserver(ms => { for (const m of ms) for (const n of m.addedNodes) if (n.classList?.contains('u-toast')) window.__toast(n.textContent); }).observe(document, {childList: true, subtree: true}));
  await page.goto(st.origin + '/'); await page.locator('.u-person', {hasText: 'Alice Example'}).first().click();
  const field = page.locator('textarea[aria-label="Message"]'); await field.waitFor(); await page.waitForTimeout(1200);
  const notices = () => page.evaluate(() => [...document.querySelectorAll('#u-error, .u-draft-note, .u-toast')].map(e => e.textContent).filter(Boolean).join(' | '));
  const chips = () => page.evaluate(() => [...document.querySelectorAll('.u-attach-strip .ch-att')].map(c => ({text: c.textContent.trim() + ' ' + (c.getAttribute('aria-label') || c.title || c.querySelector('[title]')?.title || ''), img: !!c.querySelector('img[src^="blob:"]'), preparing: c.classList.contains('u-attach-preparing')})));
  return {ctx, page, field, sends, uploads, errors, toasts, notices, chips};
}

(async () => {
  for (const d of await drafts()) await fetch(st.origin + '/api/drafts/' + d.id, {method: 'DELETE', headers: {...auth, 'Content-Type': 'application/json'}, body: JSON.stringify({revision: d.revision})});
  assert.equal((await drafts()).length, 0, 'start from a fresh stage (no draft for Alice)');
  const browser = await chromium.launch();
  const shots = process.env.SHOTS;
  // 1. Picked: an undecodable "JPEG" next to a good photo. Both stay in the box; the bad one is a file and goes as one.
  if (CASES.includes('1')) {
    const t = await open(browser);
    await t.page.locator('input[type=file]').setInputFiles([
      {name: 'IMG_624.jpg', mimeType: 'image/jpeg', buffer: HEIC},
      {name: 'good-624.png', mimeType: 'image/png', buffer: PNG},
    ]);
    await until(async () => (await t.chips()).filter(c => !c.preparing).length >= 2 || RAW.test(await t.notices()), 'both picked items settle', 20000).catch(() => {});
    await t.page.waitForTimeout(600);
    const seen = await t.notices(), chips = await t.chips();
    console.log('picked: notices=' + JSON.stringify(seen) + ' chips=' + JSON.stringify(chips) + ' toasts=' + JSON.stringify(t.toasts));
    if (shots) await t.page.screenshot({path: path.join(shots, 'picked.png')});
    assert.ok(!RAW.test(seen + t.toasts.join(' ')), 'no raw browser error reaches the owner: ' + seen);
    assert.equal(chips.length, 2, 'the photo this phone cannot draw is not dropped from the box');
    const bad = chips.find(c => /IMG_624/.test(c.text));
    assert.ok(bad && !bad.img, 'it sits in the box as a file: ' + JSON.stringify(chips));
    assert.ok(chips.some(c => c.img), 'the good photo is still a photo');
    assert.ok(t.toasts.some(x => /can.t be shown here.*sent as a file/i.test(x)), 'a plain sentence says what happens: ' + JSON.stringify(t.toasts));
    await until(async () => (await drafts())[0]?.attachments?.length === 2, 'both saved to the draft');
    await t.field.fill('Photos 624');
    await t.page.getByRole('button', {name: 'Send', exact: true}).last().click();
    await until(async () => t.sends.length >= 2 && (await drafts()).length === 0, 'the photo and the file are sent and the draft ends');
    console.log('sends: ' + JSON.stringify(t.sends.map(s => s.upload_id || s.upload_ids)));
    assert.ok(t.sends.some(s => /^draft:image:/.test(s.upload_id || '')), 'the good photo goes as a photo');
    assert.ok(t.sends.some(s => /^draft:file:/.test(s.upload_id || '')), 'the undecodable one goes as the original file');
    await t.page.waitForTimeout(800);
    assert.ok(!RAW.test(await t.notices()), 'still no raw error after sending');
    assert.deepEqual(t.errors, [], 'no page errors');
    await t.ctx.close();
  }
  // 2. Send tapped the moment it was picked, while it is still being prepared: it still goes, as a file.
  if (CASES.includes('2')) {
    const t = await open(browser);
    await t.page.locator('input[type=file]').setInputFiles([{name: 'IMG_6242.jpg', mimeType: 'image/jpeg', buffer: BROKEN}]);
    await t.page.getByRole('button', {name: 'Send', exact: true}).last().click();
    await until(async () => t.sends.length >= 1, 'the quick send goes out');
    await t.page.waitForTimeout(800);
    const seen = await t.notices();
    console.log('quick send: ' + JSON.stringify(t.sends.map(s => s.upload_id || s.upload_ids)) + ' notices=' + JSON.stringify(seen));
    assert.ok(/^draft:file:/.test(t.sends[0].upload_id || '') || t.uploads.includes('file:IMG_6242.jpg'), 'sent as a file: ' + JSON.stringify(t.sends[0]) + ' ' + JSON.stringify(t.uploads));
    assert.ok(!RAW.test(seen + t.toasts.join(' ')), 'no raw browser error: ' + seen);
    assert.equal(await t.page.locator('.u-msg.failed, .u-failed').count(), 0, 'no failed bubble');
    assert.deepEqual(t.errors, [], 'no page errors');
    await until(async () => (await drafts()).length === 0, 'no draft left');
    await t.ctx.close();
  }
  // 3. A saved draft: words, an undecodable JPEG and a good PNG. Everything loads; the bad one is a file tile.
  if (CASES.includes('3')) {
    const identity_id = (await (await fetch(st.origin + '/api/unified/people/' + st.alice, {headers: auth})).json()).result.person.identities[0].id;
    let r = await fetch(st.origin + '/api/drafts', {method: 'POST', headers: {...auth, 'Content-Type': 'application/json'}, body: JSON.stringify({person_id: st.alice, identity_id, text: 'Draft with photos 624'})});
    let d = (await r.json()).result.draft;
    for (const [name, type, body] of [['broken-624.jpg', 'image/jpeg', BROKEN], ['good-624.png', 'image/png', PNG]]) {
      r = await fetch(st.origin + '/api/drafts/' + d.id + '/attachments?revision=' + d.revision + '&name=' + name, {method: 'PUT', headers: {...auth, 'Content-Type': type}, body});
      assert.equal(r.status, 200); d = (await r.json()).result.draft;
    }
    assert.equal(d.attachments[0].mime, 'image/jpeg', 'the box keeps it as a JPEG (its first bytes say so)');
    const t = await open(browser);
    await until(async () => (await t.chips()).length >= 2 || RAW.test(await t.notices()), 'the draft loads', 20000).catch(() => {});
    await t.page.waitForTimeout(800);
    const seen = await t.notices(), chips = await t.chips(), text = await t.field.inputValue();
    console.log('draft: text=' + JSON.stringify(text) + ' notices=' + JSON.stringify(seen) + ' chips=' + JSON.stringify(chips));
    if (shots) await t.page.screenshot({path: path.join(shots, 'draft.png')});
    assert.ok(!RAW.test(seen + t.toasts.join(' ')), 'no raw browser error: ' + seen);
    assert.equal(text, 'Draft with photos 624', 'the draft words load');
    assert.equal(chips.length, 2, 'both attachments are in the tray');
    assert.ok(chips.some(c => /broken-624/.test(c.text) && !c.img), 'the undecodable one is a file tile');
    assert.ok(chips.some(c => c.img), 'the good photo loads as a photo');
    await t.page.getByRole('button', {name: 'Send', exact: true}).last().click();
    await until(async () => t.sends.length >= 2, 'the draft is sent');
    console.log('draft sends: ' + JSON.stringify(t.sends.map(s => s.upload_id || s.upload_ids)) + ' uploads=' + JSON.stringify(t.uploads));
    const asFile = t.sends.some(s => /^draft:file:/.test(s.upload_id || '')) || t.uploads.includes('file:broken-624.jpg');
    assert.ok(asFile, 'the undecodable one goes as the original file');
    assert.ok(!t.uploads.some(u => /^image:broken/.test(u)), 'never as a photo the box would refuse');
    assert.deepEqual(t.errors, [], 'no page errors');
    await t.ctx.close();
  }
  await browser.close();
  console.log('PASS issue 624: undecodable photos go as files, never a raw error');
})().catch(e => { console.error(e); process.exit(1); });
