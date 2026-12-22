// Issue 906: sticker suggestions while typing, like Telegram (an emoji) and LINE (a word). Staged by
// tests/pickers_stage.py (real ViewServer + UnifiedInbox send path; the Telegram bridge's picker routes and Matrix are
// mocked, every Matrix send lands in sends.jsonl). Recent: 😀😺🙀, Favourites: 😻😼, packs Cats (8) and Dogs (❤️ 😂 😍 🐶,
// in neither Recent nor Favourites). Checks at phone 390x844 (touch), desktop 1440x900 and 900x800, two skins:
//  - typing 😂 in a Telegram chat shows a strip with the Dogs pack's 😂 sticker within a second; a tap sends ONE
//    m.sticker carrying fi.mau.bridged_sticker for that sticker and takes 😂 out of the draft (the rest stays);
//  - in a WhatsApp chat "love" shows the heart stickers, favourites first (😻, then ❤️ 😍); a tap sends it there;
//  - 😀 puts the Recent sticker first; a word with no matching sticker, or no sticker library (no Telegram), shows nothing;
//  - Back closes the strip and stays in the chat; a tap outside closes it; the box keeps focus; no page errors.
// Run: AGENT_STAGE_DIR=<dir> python3 tests/pickers_stage.py <port> (in the background), then
//      node tests/sticker_suggest_browser.cjs [outdir]
// SHOTS=<dir> writes a screenshot per layout; OFF=1 checks main's behaviour (no strip ever) for the before shot.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR || '/home/oscar/.hermes/cache/scratch/pickers-stage';
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const out = path.resolve(process.argv[2] || process.env.EVIDENCE_DIR || dir); fs.mkdirSync(out, {recursive: true});
const SHOTS = process.env.SHOTS; if (SHOTS) fs.mkdirSync(SHOTS, {recursive: true});
const WEB = process.env.WIZARD_WEB_DIR;
const P = {
  dark: {scheme: 'dark', bg: '#000000', ink: '#f7f7f7', ink2: '#c4c4c4', ink3: '#8a8a8a', line2: 'rgba(255,255,255,.26)', accent: '#ffffff', on: '#000000', glass: '#141414'},
  light: {scheme: 'light', bg: '#ffffff', ink: '#000000', ink2: '#2e2e2e', ink3: '#6b6b6b', line2: 'rgba(0,0,0,.32)', accent: '#000000', on: '#ffffff', glass: '#f0f0f0'},
  'landscapes-light': {scheme: 'light', bg: '#EEF1F4', ink: '#111216', ink2: 'rgba(17,18,22,.76)', ink3: 'rgba(17,18,22,.54)', line2: 'rgba(0,0,0,.26)', accent: '#5B3FE6', on: '#ffffff', glass: 'linear-gradient(160deg,#cfd8e3,#eef1f4 55%,#e6dccf)'},
};
const tokens = p => ({canvas: 'transparent', base: p.bg, surface: `color-mix(in srgb, ${p.ink} 6%, transparent)`, 'surface-raised': `color-mix(in srgb, ${p.ink} 10%, transparent)`,
  text: p.ink, 'text-secondary': p.ink2, 'text-muted': p.ink3, border: p.line2, accent: p.accent, 'accent-soft': `color-mix(in srgb, ${p.accent} 16%, transparent)`, 'on-accent': p.on});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};
const sends = () => fs.readFileSync(st.sends, 'utf8').split('\n').filter(Boolean).map(l => JSON.parse(l)).filter(x => x.method === 'PUT' && /\/send\//.test(x.path));

async function setup(browser, p, viewport) {
  const phone = viewport.width < 640;
  const ctx = await browser.newContext({viewport, deviceScaleFactor: 2, colorScheme: p.scheme, ...(phone ? {isMobile: true, hasTouch: true} : {})});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const u = new URL(r.request().url());
    if (!WEB) return r.continue({url: 'http://127.0.0.1:8796' + u.pathname});
    const f = path.join(WEB, u.pathname.replace(/^\/wizard-os-home\//, ''));
    if (!fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
    return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
  });
  await ctx.addInitScript(([scheme, t, glass]) => {
    const mark = () => {
      const r = document.documentElement; if (!r) return false;
      r.dataset.wzHosted = ''; r.dataset.colorScheme = scheme; r.style.colorScheme = scheme;
      for (const [k, v] of Object.entries(t)) r.style.setProperty('--wz-' + k, v);
      r.style.background = glass; return true;
    };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
    // The Mac app has no JS panels: any confirm/alert/prompt would silently fail there.
    window.__panels = 0; window.confirm = () => { window.__panels++; return false; }; window.alert = () => { window.__panels++; }; window.prompt = () => { window.__panels++; return null; };
  }, [p.scheme, tokens(p), p.glass]);
  const page = await ctx.newPage(), errors = [], posts = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('request', r => { if (r.method() === 'POST' && /\/send$/.test(new URL(r.url()).pathname)) posts.push(r.postDataJSON()); });
  await page.goto(st.origin + '/');
  await page.locator('.u-person').first().waitFor({timeout: 20000});
  return {ctx, page, errors, posts, phone};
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
const OFF = !!process.env.OFF;
const strip = page => page.locator('.u-sticker-suggest:not([hidden])');
const typed = (page, v) => page.locator('.u-composer textarea').evaluate((e, v) => { e.focus(); e.value = v; e.setSelectionRange(v.length, v.length); e.dispatchEvent(new Event('input', {bubbles: true})); }, v);
const tiles = page => page.locator('.u-sticker-suggest:not([hidden]) .u-suggest-tile').evaluateAll(l => l.map(b => b.getAttribute('aria-label').replace('Send sticker ', '')));
async function waitSends(n0, n, tag) {
  for (let i = 0; i < 60 && sends().length < n0 + n; i++) await new Promise(r => setTimeout(r, 100));
  const got = sends().slice(n0);
  assert.equal(got.length, n, `${tag}: ${n} Matrix send(s)`);
  return got;
}

(async () => {
  const browser = await chromium.launch();
  const layouts = [{width: 390, height: 844}, {width: 1440, height: 900}, {width: 900, height: 800}];
  for (const [skin, p] of Object.entries(P).filter(([k]) => k !== 'landscapes-light')) for (const viewport of layouts) {
    const tag = skin + '-' + viewport.width;
    const t = await setup(browser, p, viewport), {ctx, page, errors, posts} = t;
    await open(t, 'Zoe');
    const box = page.locator('.u-composer textarea');
    await typed(page, '');
    await tap(t, box);
    const t0 = Date.now(); await page.keyboard.insertText('😂');
    if (OFF) {
      await page.waitForTimeout(1500);
      assert.equal(await page.locator('.u-sticker-suggest').count(), 0, tag + ' before: no suggestion strip');
      if (SHOTS) await page.screenshot({path: path.join(SHOTS, `off-${tag}.png`)});
      await ctx.close(); console.log('ok (off)', tag); continue;
    }
    await strip(page).waitFor({timeout: 1000});
    const ms = Date.now() - t0;
    await page.locator('.u-sticker-suggest .u-suggest-tile img').first().waitFor();
    assert.deepEqual(await tiles(page), ['😂'], tag + ' 😂 shows the Dogs pack sticker');
    const placed = await page.evaluate(() => { const s = document.querySelector('.u-sticker-suggest').getBoundingClientRect(), c = document.querySelector('.u-composer textarea').getBoundingClientRect(); return {above: s.bottom <= c.top + 1, inside: s.left >= 0 && s.right <= innerWidth, bg: getComputedStyle(document.querySelector('.u-sticker-suggest')).backgroundColor}; });
    assert.ok(placed.above && placed.inside, tag + ' strip sits above the box, on screen ' + JSON.stringify(placed));
    assert.ok(!/rgba\(0, 0, 0, 0\)|transparent/.test(placed.bg), tag + ' opaque strip ' + placed.bg);
    if (SHOTS) { await page.waitForTimeout(300); await page.screenshot({path: path.join(SHOTS, `on-${tag}.png`)}); }
    let n0 = sends().length;
    await tap(t, page.locator('.u-sticker-suggest .u-suggest-tile').first());
    let got = await waitSends(n0, 1, tag + ' suggested sticker');
    assert.match(got[0].path, /\/send\/m\.sticker\//, tag + ' a real Telegram sticker (m.sticker)');
    assert.equal(got[0].body.info['fi.mau.bridged_sticker'].id, '1101', tag + ' the 😂 sticker from Dogs');
    assert.equal(await box.inputValue(), '', tag + ' 😂 left the draft, the box is empty');
    assert.equal(await strip(page).count(), 0, tag + ' strip hidden after sending');
    assert.ok(await box.evaluate(e => document.activeElement === e), tag + ' the box kept focus');
    // Recent first.
    await typed(page, '😀'); await strip(page).waitFor({timeout: 1000});
    assert.deepEqual(await tiles(page), ['😀'], tag + ' 😀 shows the Recent sticker');
    // Back closes the strip, one step, and the chat stays open.
    const handled = await page.evaluate(() => { const u = window.MessengerUnified; const can = u.canGoBack(); return can && u.back(); });
    assert.ok(handled, tag + ' Back handled'); await page.waitForTimeout(150);
    assert.equal(await strip(page).count(), 0, tag + ' Back closed the strip');
    assert.equal(await page.locator('.u-composer textarea').count(), 1, tag + ' still in the chat after Back');
    assert.equal(await box.inputValue(), '😀', tag + ' Back left the draft as typed');
    // A tap outside closes it.
    await typed(page, '😼'); await strip(page).waitFor({timeout: 1000});
    // (a pointerdown on the chat itself: a real tap there could land on a bubble and open its menu)
    await page.locator('.u-thread-body').dispatchEvent('pointerdown', {bubbles: true, pointerType: t.phone ? 'touch' : 'mouse'}); await page.waitForTimeout(150);
    assert.equal(await strip(page).count(), 0, tag + ' a tap outside closed the strip');
    // Gone once the emoji is not last, and nothing for a word or emoji with no sticker.
    await typed(page, '😀 and more'); await page.waitForTimeout(300);
    assert.equal(await strip(page).count(), 0, tag + ' no strip once the emoji is not last');
    await typed(page, 'zebra'); await page.waitForTimeout(600);
    assert.equal(await strip(page).count(), 0, tag + ' a word with no matching sticker shows nothing');
    await typed(page, '🚀'); await page.waitForTimeout(300);
    assert.equal(await strip(page).count(), 0, tag + ' an emoji with no sticker shows nothing');
    await typed(page, '');

    // WhatsApp chat: a word (LINE style).
    await open(t, 'Bram');
    await typed(page, ''); // a draft kept on the box from an earlier run goes first
    await tap(t, page.locator('.u-composer textarea'));
    await page.keyboard.insertText('love');
    await strip(page).waitFor({timeout: 3000});
    assert.deepEqual(await tiles(page), ['😻', '❤️', '😍'], tag + ' "love": favourite first, then the Dogs hearts');
    if (SHOTS) { await page.waitForTimeout(300); await page.screenshot({path: path.join(SHOTS, `word-${tag}.png`)}); }
    n0 = sends().length;
    await tap(t, page.locator('.u-sticker-suggest .u-suggest-tile').nth(1));
    got = await waitSends(n0, 1, tag + ' WhatsApp sticker');
    assert.ok(/\/send\/m\.(sticker|room\.message)\//.test(got[0].path) && got[0].body.url, tag + ' sent as a sticker or image ' + got[0].path);
    assert.equal(got[0].body.info?.['fi.mau.bridged_sticker'], undefined, tag + ' no Telegram reference off Telegram');
    assert.equal(await page.locator('.u-composer textarea').inputValue(), '', tag + ' the word left the draft');
    assert.ok(posts.every(x => !x.text || !/love|😂/.test(x.text)), tag + ' the trigger was never sent as text');
    // Issue 940: mid-sentence words never bring the strip up, typed key by key as a person types.
    for (const sentence of ['I love this', 'love this', "haha I love it, that's so funny and happy and so on", 'ok 😂']) {
      await typed(page, ''); await tap(t, page.locator('.u-composer textarea'));
      for (let i = 0; i < sentence.length; i++) {
        if (/[\uD800-\uDBFF]/.test(sentence[i])) { await page.keyboard.insertText(sentence.slice(i, i + 2)); i++; }
        else await page.keyboard.type(sentence[i]);
        if (!/\S\s+\S/.test(sentence.slice(0, i + 1))) continue; // the first word on its own may ask, as before
        await page.waitForTimeout(40);
        assert.equal(await strip(page).count(), 0, `${tag} no strip mid-sentence at "${sentence.slice(0, i + 1)}"`);
      }
      await page.waitForTimeout(400);
      assert.equal(await strip(page).count(), 0, `${tag} no strip after "${sentence}"`);
    }
    // Deleting back to one word brings it back; Escape puts it away.
    await typed(page, ''); await tap(t, page.locator('.u-composer textarea'));
    await page.keyboard.type('love this'); await page.waitForTimeout(300);
    assert.equal(await strip(page).count(), 0, tag + ' "love this": no strip');
    for (let i = 0; i < 5; i++) await page.keyboard.press('Backspace');
    await strip(page).waitFor({timeout: 1000});
    assert.deepEqual(await tiles(page), ['😻', '❤️', '😍'], tag + ' back to "love": the strip is back');
    await page.keyboard.press('Escape'); await page.waitForTimeout(150);
    assert.equal(await strip(page).count(), 0, tag + ' Escape closed it');
    await typed(page, '');
    assert.ok(await page.evaluate(() => { const c = document.querySelector('.u-composer'); return c.scrollWidth <= c.clientWidth + 1; }), tag + ' no sideways overflow');
    assert.deepEqual(errors, [], tag + ' page errors');
    await ctx.close();
    console.log('ok', tag, 'strip in', ms, 'ms');
  }
  if (!OFF) {
    // No sticker library (no Telegram): nothing shows and nothing breaks.
    const t = await setup(browser, P.dark, {width: 390, height: 844}), {ctx, page, errors} = t;
    await page.route('**/api/unified/picker/stickers', r => r.fulfill({status: 409, contentType: 'application/json', body: JSON.stringify({error: {code: 'telegram_needed', message: 'GIFs and stickers come from your Telegram account.'}})}));
    await open(t, 'Bram');
    await typed(page, '😂'); await page.waitForTimeout(800); await typed(page, 'I love'); await page.waitForTimeout(800);
    assert.equal(await strip(page).count(), 0, 'no library: no strip');
    assert.deepEqual(errors, [], 'no library: page errors');
    await ctx.close(); console.log('ok no-library');
  }
  await browser.close();
  console.log(OFF ? 'PASS sticker_suggest_browser (OFF): no strip' : 'PASS sticker_suggest_browser: emoji and word suggestions, tap sends + clears the trigger, Back/outside/none hide it, phone + desktop wide/narrow');
})().catch(e => { console.error('FAIL', e); process.exit(1); });
