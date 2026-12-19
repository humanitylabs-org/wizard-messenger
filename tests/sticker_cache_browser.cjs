// Issue 917: the Stickers tab, every pack and the suggestion strip open in under a second, from the box's kept copy
// (downloaded ahead by the warm-up loop) and from the device's copy. Staged by tests/pickers_stage.py with
// STICKER_SLOW=<seconds> (the bridge's sticker routes take that long, as on a real box; the warm-up starts at once)
// and LINE_STICKERS=on. Checks at phone 390x844 (touch), desktop 1440x900 and 900x800:
//  - once the box has warmed up, a fresh page (no device copy) shows the Stickers tab with previews, the Cats, Dogs and
//    LINE packs, each in under 1 s, and typing 😂 on that cold page shows the strip in under 1 s;
//  - with the device copy and the box answering slowly (5 s), the tab and a pack still show in under 1 s with no
//    spinner, and typing 😂 still shows the strip in under 1 s (closing and reopening Wizard).
// Run: STICKER_SLOW=8 LINE_STICKERS=on AGENT_STAGE_DIR=<dir> python3 tests/pickers_stage.py <port> (background), then
//      node tests/sticker_cache_browser.cjs. SHOTS=<dir> writes a screenshot per layout.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const SHOTS = process.env.SHOTS; if (SHOTS) fs.mkdirSync(SHOTS, {recursive: true});
const WEB = process.env.WIZARD_WEB_DIR;
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};
const LIMIT = 1000;

async function setup(browser, viewport, ctx) {
  const phone = viewport.width < 640;
  ctx = ctx || await browser.newContext({viewport, deviceScaleFactor: 1, colorScheme: 'dark', ...(phone ? {isMobile: true, hasTouch: true} : {})});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const u = new URL(r.request().url());
    const f = path.join(WEB, u.pathname.replace(/^\/wizard-os-home\//, ''));
    if (!fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
    return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(st.origin + '/');
  await page.locator('.u-person, .u-thread-body .u-row').first().waitFor({timeout: 20000});
  return {ctx, page, errors, phone};
}
const tap = (t, loc) => t.phone ? loc.tap() : loc.click();
async function openChat(t, name) {
  const {page} = t;
  if (await page.locator('.u-thread-body').count()) {
    if (await page.locator('.u-person-head, .u-thread-head').first().textContent().then(x => x.includes(name), () => false)) return;
    if (t.phone) { await tap(t, page.locator('.u-back').first()); await page.locator('.u-person').first().waitFor(); }
  }
  await tap(t, page.locator('.u-person', {hasText: name}).first());
  await page.locator('.u-thread-body .u-row').first().waitFor();
  await page.locator('.u-composer .u-pick-btn').waitFor({timeout: 5000});
}
// Time from the tap to the first preview image painted (loaded) in the sticker grid.
const previewShown = page => page.waitForFunction(() => [...document.querySelectorAll('.u-picker .u-sticker-grid img')].some(i => i.complete && i.naturalWidth > 0), null, {timeout: 15000, polling: 20});
async function stickerTab(t, tag) {
  const {page} = t;
  if (!(await page.locator('.u-picker:not([hidden])').count())) await tap(t, page.locator('.u-composer .u-pick-btn'));
  await page.locator('.u-picker .u-pick-tab', {hasText: 'Stickers'}).waitFor();
  const t0 = Date.now();
  await tap(t, page.locator('.u-picker .u-pick-tab', {hasText: 'Stickers'}));
  await previewShown(page);
  const ms = Date.now() - t0;
  assert.ok(ms < LIMIT, `${tag}: Stickers tab with previews in ${ms} ms`);
  assert.equal(await page.locator('.u-picker .spinner').count(), 0, tag + ': no spinner');
  const packs = {};
  for (const name of ['Cats', 'Dogs', 'Brown & Cony', 'Moving Sally']) {
    const p0 = Date.now();
    await tap(t, page.locator('.u-picker .u-pack', {hasText: name}).first());
    await page.locator('.u-picker .u-pick-head', {hasText: name}).waitFor({timeout: 15000});
    await previewShown(page);
    packs[name] = Date.now() - p0;
    assert.ok(packs[name] < LIMIT, `${tag}: pack ${name} in ${packs[name]} ms`);
  }
  return {ms, packs};
}
async function strip(t, tag) {
  const {page} = t;
  if (await page.locator('.u-picker:not([hidden])').count()) await tap(t, page.locator('.u-composer .u-pick-btn'));
  const box = page.locator('.u-composer textarea');
  await box.evaluate(e => { e.focus(); e.value = ''; e.dispatchEvent(new Event('input', {bubbles: true})); });
  const t0 = Date.now(); await page.keyboard.insertText('ha 😂');
  await page.locator('.u-sticker-suggest:not([hidden]) .u-suggest-tile img').first().waitFor({timeout: 15000});
  const ms = Date.now() - t0;
  assert.ok(ms < LIMIT, `${tag}: 😂 strip in ${ms} ms`);
  await box.evaluate(e => { e.value = ''; e.dispatchEvent(new Event('input', {bubbles: true})); });
  return ms;
}

(async () => {
  // The box warms up: the Telegram list and both packs (each STICKER_SLOW seconds) are kept before the owner opens it.
  const kept = path.join(st.data, 'unified', 'stickers-cache.json');
  for (let i = 0; i < 240; i++) {
    try { if (Object.keys(JSON.parse(fs.readFileSync(kept, 'utf8')).tg).length >= 3 && fs.existsSync(path.join(st.data, 'unified', 'line-stickers.json'))) break; } catch { /* not yet */ }
    await new Promise(r => setTimeout(r, 500));
  }
  const browser = await chromium.launch();
  for (const viewport of [{width: 390, height: 844}, {width: 1440, height: 900}, {width: 900, height: 800}]) {
    const tag = String(viewport.width);
    // 1. A fresh page: no device copy, the box answers from its kept copy.
    let t = await setup(browser, viewport);
    assert.equal(await t.page.evaluate(() => localStorage.getItem('messenger-stickers-v1')), null, tag + ' starts with no device copy');
    await openChat(t, 'Zoe');
    const cold = await stickerTab(t, tag + ' fresh page');
    if (SHOTS) await t.page.screenshot({path: path.join(SHOTS, `tab-${tag}.png`)});
    await t.page.waitForTimeout(600); // the device copy is written shortly after the answers
    const ctx = t.ctx; await t.page.close();
    // A cold page load (new tab, nothing kept in the page) and typing 😂.
    t = await setup(browser, viewport, ctx);
    await openChat(t, 'Zoe');
    const coldStrip = await strip(t, tag + ' cold page');
    await t.page.waitForTimeout(600); // the device copy is written shortly after the answers
    assert.ok(await t.page.evaluate(() => (localStorage.getItem('messenger-stickers-v1') || '').includes('Dogs_Pack')), tag + ' the device keeps a copy');
    await t.page.close();
    // 2. Closing and reopening Wizard while the box answers slowly: the device copy paints at once.
    await ctx.route('**/api/unified/picker/**', async r => { if (!/picker\/media\//.test(r.request().url())) await new Promise(res => setTimeout(res, 5000)); return r.continue(); });
    t = await setup(browser, viewport, ctx);
    await openChat(t, 'Zoe');
    const warm = await stickerTab(t, tag + ' reopened, slow box');
    const warmStrip = await strip(t, tag + ' reopened, slow box');
    assert.deepEqual(t.errors, [], tag + ' page errors');
    await ctx.close();
    console.log('ok', tag, JSON.stringify({fresh: cold, coldStrip, reopened: warm, warmStrip}));
  }
  {
    // 3. A pack added on Telegram shows in a page left open, with no reload: the box's warm-up keeps it within one
    // round (STICKER_WARM_SECONDS), and reopening the tab a minute later asks the box again.
    const t = await setup(browser, {width: 390, height: 844});
    await openChat(t, 'Zoe');
    await stickerTab(t, 'open page');
    assert.equal(await t.page.locator('.u-picker .u-pack', {hasText: 'Birds'}).count(), 0, 'no Birds pack yet');
    await tap(t, t.page.locator('.u-composer .u-pick-btn')); // the panel closes
    const added = Date.now();
    fs.writeFileSync(path.join(dir, 'stickers-added.json'), JSON.stringify({short_name: 'Birds', title: 'Birds', stickers: [0, 1, 2].map(i => (
      {id: String(1200 + i), kind: 'sticker', emoji: '🐦', pack: 'Birds', mime: 'image/webp', w: 512, h: 512, thumb: 'mxc://messenger.internal/st' + i, thumb_mime: 'image/webp'}))}));
    for (let i = 0; i < 240 && !fs.readFileSync(kept, 'utf8').includes('/wizard/stickers/Birds'); i++) await new Promise(r => setTimeout(r, 500));
    assert.ok(fs.readFileSync(kept, 'utf8').includes('/wizard/stickers/Birds'), 'the box kept the added pack');
    const boxMs = Date.now() - added;
    await t.page.waitForTimeout(61000); // the page asks the box again once its last ask is a minute old
    await tap(t, t.page.locator('.u-composer .u-pick-btn'));
    await tap(t, t.page.locator('.u-picker .u-pick-tab', {hasText: 'Stickers'}));
    await t.page.locator('.u-picker .u-pack', {hasText: 'Birds'}).waitFor({timeout: 3000});
    await tap(t, t.page.locator('.u-picker .u-pack', {hasText: 'Birds'}));
    await previewShown(t.page);
    if (SHOTS) await t.page.screenshot({path: path.join(SHOTS, 'pack-added-open-page.png')});
    assert.deepEqual(t.errors, [], 'open page errors');
    await t.ctx.close();
    console.log('ok pack added on Telegram: kept on the box after', boxMs, 'ms, shown in the open page on the next tab open');
  }
  await browser.close();
  console.log('PASS sticker_cache_browser: Stickers tab, every Telegram and LINE pack and the 😂 strip under 1 s from the box copy and the device copy, phone + desktop wide/narrow');
})().catch(e => { console.error('FAIL', e); process.exit(1); });
