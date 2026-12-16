// Issue 855 (switch gifs-everywhere): Telegram GIFs and stickers in every chat. Staged by tests/gifs_everywhere_stage.py
// (real ViewServer + UnifiedInbox send path and Marmot mirror; Telegram bridge picker routes, Matrix and wnd stand-ins).
//  - switch off: a WhatsApp chat's picker has Emoji only and a pick there is refused (nothing changes);
//  - switch on, phone 390 and desktop 1440 / 900: WhatsApp, Signal, Slack and Wizard chats show Emoji / GIFs / Stickers;
//    WhatsApp GIF = one m.video with fi.mau.gif and no Telegram reference, WhatsApp/Signal sticker = one m.sticker without
//    fi.mau.bridged_sticker, Slack (room takes no stickers) sticker = m.image; a Wizard chat sends gif.* / sticker.webp
//    through the engine and both show as GIF / sticker (also the ones Ana sent); Telegram keeps its sticker reference;
//  - NO_TELEGRAM=1 stage: the GIFs tab says to connect Telegram and its button opens Telegram's sign-in.
// AGENT_STAGE_DIR=<dir> python3 tests/gifs_everywhere_stage.py <port> &  then  WIZARD_WEB_DIR=<wizard-ux>/web node tests/gifs_everywhere_browser.cjs
// SHOTS=<dir> writes before/after screenshots.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const SHOTS = process.env.SHOTS; if (SHOTS) fs.mkdirSync(SHOTS, {recursive: true});
const NO_TG = !!process.env.NO_TELEGRAM;
const sends = () => fs.readFileSync(st.sends, 'utf8').split('\n').filter(Boolean).map(l => JSON.parse(l)).filter(x => x.method === 'PUT' && /\/send\//.test(x.path));
const engineSent = () => fs.existsSync(st.sent) ? JSON.parse(fs.readFileSync(st.sent, 'utf8')) : [];
const WEB = process.env.WIZARD_WEB_DIR;
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};
const P = {scheme: 'dark', bg: '#000000', ink: '#f7f7f7'};

async function setup(browser, viewport) {
  const phone = viewport.width < 640;
  const ctx = await browser.newContext({viewport, deviceScaleFactor: 1, colorScheme: 'dark', ...(phone ? {isMobile: true, hasTouch: true} : {})});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    // Real-page stages need wizard-ux web/ (the shared WizardApp client) at /wizard-os-home/.
    const u = new URL(r.request().url());
    if (!WEB) return r.continue({url: 'http://127.0.0.1:8796' + u.pathname});
    const f = path.join(WEB, u.pathname.replace(/^\/wizard-os-home\//, ''));
    if (!fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
    return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
  });
  await ctx.addInitScript(p => {
    const mark = () => { const r = document.documentElement; if (!r) return false; r.dataset.colorScheme = p.scheme; r.style.colorScheme = p.scheme; r.style.setProperty('--wz-base', p.bg); r.style.setProperty('--wz-text', p.ink); r.style.background = p.bg; return true; };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
  }, P);
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(st.origin + '/');
  await page.locator('.u-person').first().waitFor({timeout: 20000});
  return {ctx, page, errors, phone};
}
const tap = (t, loc, o) => t.phone ? loc.tap(o) : loc.click(o);
async function open(t, name) {
  const {page} = t;
  if (await page.locator('.u-thread-body').count() && t.phone) { await tap(t, page.locator('.u-back').first()); await page.locator('.u-person').first().waitFor(); }
  await tap(t, page.locator('.u-person', {hasText: name}).first());
  await page.locator('.u-thread-body .u-row').first().waitFor();
  await page.locator('.u-composer .u-pick-btn').waitFor({timeout: 5000});
  await page.waitForTimeout(600);
}
const tabs = page => page.locator('.u-picker .u-pick-tab').allInnerTexts();
async function openPanel(t) {
  if (!(await t.page.locator('.u-picker:not([hidden])').count())) await tap(t, t.page.locator('.u-composer .u-pick-btn'));
  await t.page.locator('.u-picker:not([hidden])').waitFor({timeout: 3000});
}
async function waitFor(fn, n, tag) {
  for (let i = 0; i < 80 && fn().length < n; i++) await new Promise(r => setTimeout(r, 100));
  assert.ok(fn().length >= n, tag);
}
async function pick(t, tab, cls) {
  await openPanel(t);
  await tap(t, t.page.locator('.u-picker .u-pick-tab', {hasText: tab}));
  await t.page.locator(`.u-picker .u-pick-tile.${cls} img`).first().waitFor({timeout: 5000});
  await tap(t, t.page.locator(`.u-picker .u-pick-tile.${cls}`).first());
}
async function sendMatrix(t, tab, cls, tag) {
  const n0 = sends().length;
  await pick(t, tab, cls);
  await waitFor(sends, n0 + 1, tag + ' one Matrix send');
  const got = sends().slice(n0); assert.equal(got.length, 1, tag + ' exactly one send');
  return got[0];
}
async function setSwitch(on) {
  const r = await fetch(st.origin + '/api/view/switches', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Wizard-Switch': '1', 'X-Messenger-CSRF': st.csrf, Origin: st.origin, Cookie: 'wizard_messenger_session=' + st.cookie},
    body: JSON.stringify({id: 'gifs-everywhere', on})});
  assert.equal(r.status, 200, 'switch flip ' + r.status + ' ' + await r.text());
}
// The sent GIF plays its own file, never the picker's still preview (that left the bubble blank).
async function gifPlays(page, tag) {
  await page.waitForFunction(() => { const v = [...document.querySelectorAll('.u-row.outgoing .u-media.gif video')].at(-1); return v && !/picker\/media/.test(v.currentSrc || v.src) && !v.error && v.readyState >= 1; }, null, {timeout: 8000})
    .catch(async () => assert.fail(tag + ' sent GIF does not play: ' + JSON.stringify(await page.evaluate(() => { const v = [...document.querySelectorAll('.u-row.outgoing .u-media.gif video')].at(-1); return v && {src: v.currentSrc || v.src, err: v.error?.code, rs: v.readyState}; }))));
}
const shot = async (page, name) => { if (!SHOTS) return; await page.waitForTimeout(400); await page.screenshot({path: path.join(SHOTS, name)}); };

(async () => {
  const browser = await chromium.launch();
  if (NO_TG) {
    await setSwitch(true);
    for (const viewport of [{width: 412, height: 860}, {width: 1440, height: 900}]) {
      const t = await setup(browser, viewport), tag = 'no-telegram-' + viewport.width;
      await open(t, 'Bram'); await openPanel(t);
      assert.deepEqual(await tabs(t.page), ['Emoji', 'GIFs', 'Stickers'], tag + ' tabs show without Telegram');
      await tap(t, t.page.locator('.u-picker .u-pick-tab', {hasText: 'GIFs'}));
      await t.page.locator('.u-picker .u-pick-retry', {hasText: 'Connect Telegram'}).waitFor({timeout: 5000});
      assert.match(await t.page.locator('.u-picker .u-pick-empty').innerText(), /come from your Telegram account/, tag + ' says where they come from');
      await shot(t.page, `no-telegram-${viewport.width}.png`);
      await tap(t, t.page.locator('.u-picker .u-pick-retry'));
      await t.page.waitForTimeout(600);
      assert.equal(await t.page.locator('.u-picker:not([hidden])').count(), 0, tag + ' Connect Telegram closes the panel');
      assert.ok(await t.page.getByText(/Telegram/).count() > 0, tag + ' Telegram sign-in is on screen');
      await shot(t.page, `no-telegram-signin-${viewport.width}.png`);
      assert.deepEqual(t.errors, [], tag + ' page errors');
      await t.ctx.close(); console.log('ok', tag);
    }
    await browser.close(); console.log('PASS gifs_everywhere_browser (no Telegram): tabs show and say to connect Telegram; its button opens the sign-in');
    return;
  }
  // Switch off: nothing changes.
  await setSwitch(false);
  {
    const t = await setup(browser, {width: 412, height: 860});
    await open(t, 'Bram'); await openPanel(t);
    assert.deepEqual(await tabs(t.page), ['Emoji'], 'off: WhatsApp has Emoji only');
    await shot(t.page, 'before-412.png');
    await open(t, 'Ana Wizard'); await openPanel(t);
    assert.deepEqual(await tabs(t.page), ['Emoji'], 'off: Wizard chat has Emoji only');
    const refused = await t.page.evaluate(async ([pid, csrf]) => (await fetch('api/unified/people/' + pid + '/send', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Messenger-CSRF': csrf}, body: JSON.stringify({pick: 'gif-n2000', client_id: 'offpick0001'})})).status, [st.bram, st.csrf]);
    assert.equal(refused, 409, 'off: a pick in WhatsApp is refused');
    assert.deepEqual(t.errors, []); await t.ctx.close(); console.log('ok switch off');
  }
  await setSwitch(true);
  for (const viewport of [{width: 412, height: 860}, {width: 1440, height: 900}, {width: 900, height: 800}]) {
    const t = await setup(browser, viewport), tag = 'on-' + viewport.width, {page} = t;
    // WhatsApp
    await open(t, 'Bram'); await openPanel(t);
    assert.deepEqual(await tabs(page), ['Emoji', 'GIFs', 'Stickers'], tag + ' WhatsApp tabs');
    await tap(t, page.locator('.u-picker .u-pick-tab', {hasText: 'GIFs'}));
    await page.locator('.u-picker .u-pick-tile.gif img').first().waitFor({timeout: 5000});
    await shot(page, `after-gifs-${viewport.width}.png`);
    const n0 = sends().length;
    await tap(t, page.locator('.u-picker .u-pick-tile.gif').first());
    await waitFor(sends, n0 + 1, tag + ' gif sent');
    let s = sends().at(-1);
    assert.match(s.path, /!bram\/send\/m\.room\.message\//, tag + ' WhatsApp GIF is a room message');
    assert.equal(s.body.msgtype, 'm.video'); assert.equal(s.body.info['fi.mau.gif'], true, tag + ' WhatsApp GIF flagged fi.mau.gif');
    assert.equal(s.body.url, 'mxc://messenger.internal/gfull'); assert.ok(!('fi.mau.bridged_sticker' in s.body.info));
    await page.locator('.u-row.outgoing .u-media.gif').last().waitFor({timeout: 5000});
    await gifPlays(page, tag + ' WhatsApp');
    s = await sendMatrix(t, 'Stickers', 'sticker', tag + ' WhatsApp sticker');
    assert.match(s.path, /!bram\/send\/m\.sticker\//, tag + ' WhatsApp sticker is m.sticker');
    assert.ok(!('fi.mau.bridged_sticker' in s.body.info), tag + ' no Telegram reference outside Telegram');
    await page.locator('.u-row.outgoing .u-media.sticker').last().waitFor({timeout: 5000});
    await shot(page, `after-sent-${viewport.width}.png`);
    // Signal
    await open(t, 'Sid');
    s = await sendMatrix(t, 'Stickers', 'sticker', tag + ' Signal sticker');
    assert.match(s.path, /!sid\/send\/m\.sticker\//, tag + ' Signal sticker is m.sticker');
    s = await sendMatrix(t, 'GIFs', 'gif', tag + ' Signal GIF');
    assert.equal(s.body.info['fi.mau.gif'], true, tag + ' Signal GIF flagged');
    // Slack: its room takes no stickers -> the picture.
    await open(t, 'Sam');
    s = await sendMatrix(t, 'Stickers', 'sticker', tag + ' Slack sticker');
    assert.match(s.path, /!sam\/send\/m\.room\.message\//); assert.equal(s.body.msgtype, 'm.image', tag + ' Slack sticker goes as a picture');
    // Telegram unchanged.
    await open(t, 'Zoe');
    s = await sendMatrix(t, 'Stickers', 'sticker', tag + ' Telegram sticker');
    assert.equal(s.body.info['fi.mau.bridged_sticker'].network, 'telegram', tag + ' Telegram keeps the original sticker');
    // Wizard chat
    await open(t, 'Ana Wizard');
    assert.ok(await page.locator('.u-row:not(.outgoing) .u-media.gif').count() >= 1, tag + ' Ana\'s GIF shows as a GIF');
    assert.ok(await page.locator('.u-row:not(.outgoing) .u-media.sticker').count() >= 1, tag + ' Ana\'s sticker shows as a sticker');
    const e0 = engineSent().length;
    await pick(t, 'GIFs', 'gif');
    await waitFor(engineSent, e0 + 1, tag + ' Wizard GIF sent');
    assert.match(engineSent().at(-1).name, /^gif\.(mp4|webm)$/, tag + ' Wizard GIF is named gif.*');
    await pick(t, 'Stickers', 'sticker');
    await waitFor(engineSent, e0 + 2, tag + ' Wizard sticker sent');
    assert.equal(engineSent().at(-1).name, 'sticker.webp', tag + ' Wizard sticker is sticker.webp');
    await page.locator('.u-row.outgoing .u-media.sticker').last().waitFor({timeout: 5000});
    await page.locator('.u-row.outgoing .u-media.gif').last().waitFor({timeout: 5000});
    await gifPlays(page, tag + ' Wizard chat');
    await shot(page, `after-wizard-${viewport.width}.png`);
    assert.ok(await page.evaluate(() => { const b = document.querySelector('.u-thread-body'); return b.scrollWidth <= b.clientWidth + 1; }), tag + ' no sideways overflow');
    assert.deepEqual(t.errors, [], tag + ' page errors');
    await t.ctx.close(); console.log('ok', tag);
  }
  await browser.close();
  console.log('PASS gifs_everywhere_browser: off = Emoji only outside Telegram; on = GIFs/Stickers in WhatsApp, Signal, Slack and Wizard chats at 412/1440/900, sent as the network takes them, Telegram unchanged');
})().catch(e => { console.error('FAIL', e); process.exit(1); });
