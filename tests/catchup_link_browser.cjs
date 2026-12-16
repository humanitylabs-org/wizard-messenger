// Issue 863: Catch me up on a box like James's (Tinfoil app connected, Messenger never linked), in the real app UI.
// Stage: CATCHUP_TINFOIL=1 AGENT_STAGE_DIR=<dir> python tests/catchup_stage.py <port> (real TinfoilLink + a stand-in
// Tinfoil app on port+1; this script routes the page's /wizard-tinfoil/api/* calls to it).
// Checks, on the phone (390x844) and the desktop window (1440x900 and 900x800), in two skins:
//  1. Linked on tap: Catch me up produces a summary and tinfoil-link.json exists afterwards (the 2.5 s page-load link
//     is held back here, so only the tap can make it).
//  2. Tinfoil disconnected: the sheet itself says why in plain words with one action, never "No summary yet." alone.
//  3. A chat with nothing to summarize says so inside the sheet.
// SHOTS=<dir> writes screenshots.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR; const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const SHOTS = process.env.SHOTS; if (SHOTS) fs.mkdirSync(SHOTS, {recursive: true});
const SKINS = {
  dark: {scheme: 'dark', bg: '#000000', ink: '#f7f7f7', ink2: '#c4c4c4', ink3: '#8a8a8a', line2: 'rgba(255,255,255,.26)', accent: '#ffffff', on: '#000000', glass: '#000000'},
  landscapes: {scheme: 'dark', bg: '#0B0A10', ink: '#ffffff', ink2: 'rgba(255,255,255,.80)', ink3: 'rgba(255,255,255,.58)', line2: 'rgba(255,255,255,.28)', accent: '#7A5CFF', on: '#ffffff', glass: 'linear-gradient(160deg,#1d2a44,#4a3150 50%,#0b0a10)'},
};
const tokens = p => ({canvas: 'transparent', base: p.bg, surface: `color-mix(in srgb, ${p.ink} 6%, transparent)`, 'surface-raised': `color-mix(in srgb, ${p.ink} 10%, transparent)`,
  text: p.ink, 'text-secondary': p.ink2, 'text-muted': p.ink3, border: p.line2, accent: p.accent, 'accent-soft': `color-mix(in srgb, ${p.accent} 16%, transparent)`, 'on-accent': p.on});
const ok = body => ({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result: body})});
const tinfoil = (p, body) => fetch(st.tinfoil + p, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
const unlink = () => fs.rmSync(st.link_file, {force: true});
async function setup(browser, p, viewport) {
  const phone = viewport.width < 640;
  const ctx = await browser.newContext({viewport, deviceScaleFactor: 2, colorScheme: p.scheme, ...(phone ? {isMobile: true, hasTouch: true} : {})});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  const WEB = process.env.WIZARD_WEB_DIR, TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json'};
  await ctx.route('**/wizard-os-home/**', r => {
    const f = WEB && path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
    return f && fs.existsSync(f) && fs.statSync(f).isFile() ? r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)}) : r.fulfill({status: 404, body: ''});
  });
  // The sibling Tinfoil app (same origin on a box): its owner routes go to the stand-in.
  await ctx.route('**/wizard-tinfoil/api/**', async r => {
    const u = new URL(r.request().url()), res = await fetch(st.tinfoil + u.pathname.replace(/^.*\/wizard-tinfoil/, ''), {method: r.request().method(), headers: {'Content-Type': 'application/json'}, body: r.request().postData() || undefined});
    return r.fulfill({status: res.status, contentType: 'application/json', body: await res.text()});
  });
  await ctx.route(/\/api\/unified\/people\/[^/]+\/(read|unread)$/, r => r.request().method() === 'POST' ? r.fulfill(ok({ok: true})) : r.continue());
  await ctx.route(/\/api\/unified\/updates/, async r => { await new Promise(res => setTimeout(res, 800)); return r.fulfill(ok({seq: 0})); });
  await ctx.addInitScript(([scheme, tk, glass]) => {
    const mark = () => { const r = document.documentElement; if (!r) return false; r.dataset.wzHosted = ''; r.dataset.colorScheme = scheme; r.style.colorScheme = scheme;
      for (const [k, v] of Object.entries(tk)) r.style.setProperty('--wz-' + k, v); r.style.background = glass; return true; };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
    // Hold back the page-load link (2.5 s after mount) so only the Catch me up tap can make it.
    const later = window.setTimeout; window.setTimeout = (fn, ms, ...a) => later(fn, ms === 2500 ? 3600000 : ms, ...a);
  }, [p.scheme, tokens(p), p.glass]);
  const page = await ctx.newPage(), errors = []; page.on('pageerror', e => errors.push(e.message));
  await page.goto(st.origin + '/'); await page.locator('.u-person').first().waitFor({timeout: 20000});
  return {ctx, page, errors, phone};
}
const open = async (t, name) => { const row = t.page.locator('.u-person', {hasText: name}).first(); if (t.phone) await row.tap(); else await row.click(); await t.page.locator('.u-thread-head').first().waitFor(); await t.page.waitForTimeout(1300); };
const tap = (t, loc) => t.phone ? loc.tap() : loc.click();
const answer = async page => { const b = page.locator('.u-cu-body button', {hasText: 'Just this once'}); await Promise.race([b.waitFor({timeout: 4000}).then(() => b.click()), page.locator('.u-cu-running, .u-cu-bullet, .u-cu-unlinked').first().waitFor({timeout: 4000})]).catch(() => {}); };
const sheetText = page => page.locator('#u-overlay .u-sheet').innerText();
const shot = async (t, name) => { if (SHOTS) await t.page.screenshot({path: path.join(SHOTS, name + '.png')}); };
const closeSheet = async t => { await t.page.mouse.click(5, 5); await t.page.waitForTimeout(700); };
async function run(browser, skin, viewport, chat) {
  const tag = skin + '-' + viewport.width + 'x' + viewport.height;
  const t = await setup(browser, SKINS[skin], viewport), page = t.page, sheet = page.locator('#u-overlay .u-sheet');
  // 1. Tinfoil connected, Messenger unlinked: the tap links and the summary comes.
  await tinfoil('/mode', {connected: true}); unlink();
  await open(t, chat);
  await tap(t, page.locator('.u-catchup-btn')); await sheet.waitFor(); await answer(page);
  await page.locator('.u-cu-bullet').first().waitFor({timeout: 20000}).catch(async () => { await shot(t, tag + '-FAIL-link'); throw new Error(tag + ': no summary; sheet says: ' + await sheetText(page)); });
  assert.ok(fs.existsSync(st.link_file), tag + ': tinfoil-link.json exists after Catch me up');
  await shot(t, tag + '-1-summary');
  await closeSheet(t);
  // 2. Tinfoil disconnected (and the link gone with it): the reason is inside the sheet, with one action.
  await tinfoil('/mode', {connected: false}); unlink();
  await tap(t, page.locator('.u-catchup-btn')); await sheet.waitFor();
  await page.locator('.u-cu-body button').first().waitFor();
  const refresh = page.locator('.u-cu-body button', {hasText: 'Refresh'}); if (await refresh.count()) await tap(t, refresh);
  await answer(page);
  await page.locator('.u-cu-unlinked').waitFor({timeout: 10000}).catch(async () => { await shot(t, tag + '-FAIL-disconnected'); throw new Error(tag + ': no reason in the sheet; it says: ' + await sheetText(page)); });
  const said = await sheetText(page);
  assert.match(said, /Tinfoil/, tag + ': the reason names Tinfoil: ' + said);
  assert.ok(!/No summary yet/.test(said), tag + ': not "No summary yet." ' + said);
  assert.equal(await page.locator('.u-cu-body button').count(), 1, tag + ': exactly one action');
  await shot(t, tag + '-2-disconnected');
  await closeSheet(t);
  // 2b. Tinfoil connected again, but Messenger's link was removed on the Tinfoil page: the sheet says so with Connect,
  // and Connect links and summarizes.
  await tinfoil('/mode', {connected: true});
  fs.writeFileSync(st.link_file, JSON.stringify({provider: 'tinfoil', removedAt: '2026-12-16T00:00:00Z'}));
  await tap(t, page.locator('.u-catchup-btn')); await sheet.waitFor(); await page.locator('.u-cu-body button').first().waitFor();
  if (await refresh.count()) await tap(t, refresh);
  await answer(page);
  await page.locator('.u-cu-unlinked').waitFor({timeout: 10000});
  assert.match(await sheetText(page), /removed on the Tinfoil page/, tag + ': says the link was removed');
  await shot(t, tag + '-2b-removed');
  await tap(t, page.locator('.u-cu-body button', {hasText: 'Connect'}));
  await page.locator('.u-cu-bullet').first().waitFor({timeout: 20000}).catch(async () => { throw new Error(tag + ': Connect did not summarize: ' + await sheetText(page)); });
  assert.match(fs.readFileSync(st.link_file, 'utf8'), /"token"/, tag + ': Connect made the link');
  await closeSheet(t);
  assert.deepEqual(t.errors, [], tag + ': no page errors');
  await t.ctx.close();
  // 3. Nothing to summarize: said inside the sheet (a fresh window: the list is hidden while a chat is open on a phone).
  const t2 = await setup(browser, SKINS[skin], viewport); return empty(t2, tag, chat);
}
async function empty(t, tag, chat) {
  const page = t.page, sheet = page.locator('#u-overlay .u-sheet');
  await open(t, 'Zed');
  await tap(t, page.locator('.u-catchup-btn')); await sheet.waitFor(); await answer(page);
  await page.getByText('There is nothing to summarize here yet.').first().waitFor({timeout: 8000}).catch(async () => { await shot(t, tag + '-FAIL-empty'); throw new Error(tag + ': empty chat; sheet says: ' + await sheetText(page)); });
  assert.ok(await sheet.getByText('There is nothing to summarize here yet.').isVisible(), tag + ': the sentence is inside the sheet');
  await shot(t, tag + '-3-empty');
  assert.deepEqual(t.errors, [], tag + ': no page errors');
  await t.ctx.close();
  console.log('ok', tag, chat);
}
(async () => {
  const browser = await chromium.launch();
  try {
    await run(browser, 'landscapes', {width: 390, height: 844}, 'Lena');
    await run(browser, 'landscapes', {width: 1440, height: 900}, 'Bram');
    await run(browser, 'landscapes', {width: 900, height: 800}, 'Family');
    await run(browser, 'dark', {width: 390, height: 844}, 'Mia');
    await run(browser, 'dark', {width: 1440, height: 900}, 'Noor');
    console.log('catchup link: all checks passed');
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
