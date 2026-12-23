// Issue 928 reopened (James, 23 Dec 2026: "still not seeing a chat update as read after I open it and go back").
// The phone case the first fix missed: the new message is already in the copy saved on the device, the page starts
// again (the phone app coming back), and the box takes seconds to answer the chat itself. Open it, glance, leave before
// the box answered: what was on screen is read on the box (real read code, no stand-in), and the list row says so.
// Leaving = Back on a phone, Escape or another chat on the desktop, or a notification's #chat= link then Back.
// Stage: AGENT_STAGE_DIR=<dir> python tests/unread_divider_stage.py <port> &  then
//   AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web node tests/seen_read_slow_box_browser.cjs [outdir]
// Needs a stage that writes messages on request (incoming.json); each round adds one new message to Cora.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR; if (!dir) throw new Error('set AGENT_STAGE_DIR to the stage folder');
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const OUT = path.resolve(process.argv[2] || process.env.EVIDENCE_DIR || dir); fs.mkdirSync(OUT, {recursive: true});
const WEB = process.env.WIZARD_WEB_DIR, SLOW_MS = +(process.env.SLOW_MS || 2500), GLANCE_MS = 800;
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};
const push = text => fs.writeFileSync(path.join(dir, 'incoming.json'), JSON.stringify({chat: 'cora', text}));

async function setup(browser, viewport) {
  const phone = viewport.width < 640;
  const ctx = await browser.newContext({viewport, deviceScaleFactor: 1, ...(phone ? {isMobile: true, hasTouch: true} : {})});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const u = new URL(r.request().url());
    if (!WEB) return r.fulfill({status: 404, body: ''});
    const f = path.join(WEB, u.pathname.replace(/^\/wizard-os-home\//, ''));
    if (!fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
    return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
  });
  const t = {reads: [], slow: false, phone};
  // A box far away: only the chat's own GET is slow. Reads go through to the real box code.
  await ctx.route(/\/api\/unified\/people\//, async r => {
    const u = r.request().url();
    if (r.request().method() === 'POST' && /\/read$/.test(u)) t.reads.push(r.request().postDataJSON().timestamp);
    if (t.slow && r.request().method() === 'GET' && /\/people\/[^/?]+\?limit=/.test(u)) await new Promise(res => setTimeout(res, SLOW_MS));
    return r.continue();
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(st.origin + '/');
  await page.locator('.u-person').first().waitFor({timeout: 20000});
  return Object.assign(t, {ctx, page, errors});
}
const boxUnread = async page => (await page.evaluate(async () => (await (await fetch('api/unified/people')).json()).result.people)).find(p => p.display_name === 'Cora').unread;
const badge = page => page.evaluate(() => { const r = [...document.querySelectorAll('.u-person')].find(e => e.textContent.includes('Cora')); return r ? (r.querySelector('.u-badge')?.textContent || '').trim() : null; });
const shows = (page, text) => page.waitForFunction(x => [...document.querySelectorAll('.u-row.incoming')].some(e => e.textContent.includes(x)), text, {timeout: 20000});

async function round(t, tag, how) {
  const {page} = t, text = 'Fresh news ' + tag + ' ' + how;
  push(text);
  await page.waitForFunction(() => { const r = [...document.querySelectorAll('.u-person')].find(e => e.textContent.includes('Cora')); return r && r.querySelector('.u-badge'); }, null, {timeout: 15000});
  await page.waitForTimeout(1500); // saved on this device
  assert.equal(await boxUnread(page), 1, tag + ' ' + how + ': the box counts the new message');
  t.slow = true; t.reads.length = 0;
  if (how === 'notification') { await page.goto('about:blank'); await page.goto(st.origin + '/#chat=' + st.cora); }
  else {
    await page.reload(); await page.locator('.u-person').first().waitFor(); await page.waitForTimeout(1200);
    const row = page.locator('.u-person', {hasText: 'Cora'}).first();
    if (t.phone) await row.tap(); else await row.click();
  }
  await shows(page, text);
  const at = Date.now();
  await page.waitForTimeout(GLANCE_MS);
  if (how === 'other chat') await page.locator('.u-person', {hasText: 'Bram'}).first().click();
  else if (t.phone || how === 'notification') await page.locator('.u-back').first().click();
  else await page.keyboard.press('Escape');
  assert.ok(Date.now() - at < SLOW_MS, tag + ' ' + how + ': left before the box answered');
  await page.waitForTimeout(700);
  assert.equal(t.reads.length, 1, tag + ' ' + how + ': one read sent on leaving');
  if (how !== 'other chat') assert.equal(await badge(page), '', tag + ' ' + how + ': the list row is read');
  t.slow = false;
  await page.waitForTimeout(SLOW_MS);
  assert.equal(await boxUnread(page), 0, tag + ' ' + how + ': the box has it read');
  await page.screenshot({path: path.join(OUT, `slow-box-${tag}-${how.replace(/ /g, '-')}.png`)});
  return tag + ' ' + how + ': glance ' + GLANCE_MS + ' ms with the box ' + SLOW_MS + ' ms away, leave: read on the box, row read';
}

(async () => {
  const browser = await chromium.launch(), done = [];
  for (const [viewport, hows] of [[{width: 390, height: 844}, ['list', 'notification']], [{width: 1440, height: 900}, ['list', 'other chat']], [{width: 900, height: 800}, ['list']]]) {
    const t = await setup(browser, viewport), tag = viewport.width + 'x' + viewport.height;
    for (const how of hows) done.push(await round(t, tag, how));
    assert.deepEqual(t.errors, [], tag + ' page errors');
    await t.ctx.close();
  }
  await browser.close();
  for (const d of done) console.log('ok', d);
  fs.writeFileSync(path.join(OUT, 'seen-read-slow-box.json'), JSON.stringify(done, null, 2));
})().catch(e => { console.error(e); process.exit(1); });
