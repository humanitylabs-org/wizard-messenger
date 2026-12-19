// Issue 907: the owner's own LINE sticker packs in the Stickers tab (switch line-stickers). Staged by
// tests/pickers_stage.py with LINE_STICKERS=on|off|none (real ViewServer + UnifiedInbox send path; the Telegram and LINE
// bridges' routes and Matrix are stood in, every Matrix send lands in sends.jsonl, every LINE call in line_calls.jsonl).
// on: in a LINE chat, a Telegram chat and a WhatsApp chat the pack row reads TELEGRAM Recent Cats Dogs LINE Brown & Cony
//     Moving Sally; a LINE pack shows its stickers with previews; a LINE sticker in the LINE chat is ONE m.sticker carrying
//     fi.mau.bridged_sticker {network: line} (a native LINE sticker), in the Telegram and WhatsApp chats one m.sticker
//     without it. Dark and light, phone 412 (touch), desktop 1440x900 and 900x800.
// off / none: the pack row is exactly Recent Cats Dogs (off: LINE is never asked).
// AGENT_STAGE_DIR=<dir> LINE_STICKERS=on python3 tests/pickers_stage.py <port> &  then  MODE=on node tests/line_stickers_browser.cjs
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
const tabs = page => page.locator('.u-picker .u-pick-tab').allInnerTexts();
async function openPanel(t) {
  const {page} = t;
  if (!(await page.locator('.u-picker:not([hidden])').count())) await tap(t, page.locator('.u-composer .u-pick-btn'));
  await page.locator('.u-picker:not([hidden])').waitFor({timeout: 3000});
}
async function waitSends(n0, n, tag) {
  for (let i = 0; i < 60 && sends().length < n0 + n; i++) await new Promise(r => setTimeout(r, 100));
  const got = sends().slice(n0);
  assert.equal(got.length, n, `${tag}: ${n} Matrix send(s)`);
  return got;
}
const shot = async (page, name) => { if (!SHOTS) return; await page.mouse.move(2, 2).catch(() => {}); await page.waitForTimeout(350); await page.screenshot({path: path.join(SHOTS, name)}); };

const MODE = process.env.MODE || 'on';
const lineCalls = () => fs.readFileSync(st.line_calls, 'utf8').split('\n').filter(Boolean).map(l => JSON.parse(l));
const rowTexts = page => page.locator('.u-picker .u-pack-row > *').evaluateAll(els => els.map(e => (e.classList.contains('u-pack-src') ? '#' : '') + e.textContent.trim()));
async function stickers(t) {
  const {page} = t;
  await openPanel(t);
  await tap(t, page.locator('.u-picker .u-pick-tab', {hasText: 'Stickers'}));
  await page.locator('.u-picker .u-pick-tile.sticker img').first().waitFor({timeout: 8000});
}

(async () => {
  const browser = await chromium.launch();
  const skins = MODE === 'on' ? ['dark', 'light'] : ['dark'];
  const views = (process.env.VIEWPORTS || '412x860,1440x900,900x800').split(',').map(v => { const [width, height] = v.split('x').map(Number); return {width, height}; });
  for (const skin of skins) for (const viewport of views) {
    const tag = skin + '-' + viewport.width + 'x' + viewport.height;
    const t = await setup(browser, P[skin], viewport), {ctx, page, errors} = t;
    if (MODE !== 'on') {
      await open(t, 'Aiko');
      await stickers(t);
      await page.waitForTimeout(400);
      assert.deepEqual(await rowTexts(page), ['Recent', 'Cats', 'Dogs'], tag + ' the row is as it was');
      assert.equal(await page.locator('.u-pack-src').count(), 0, tag + ' no source headings');
      if (MODE === 'off') assert.deepEqual(lineCalls(), [], tag + ' with the switch off LINE is never asked');
      await shot(page, `line-stickers-${MODE}-${tag}.png`);
      assert.deepEqual(errors, [], tag + ' page errors');
      await ctx.close(); console.log('ok', MODE, tag); continue;
    }
    for (const [who, room] of [['Aiko', '!aiko'], ['Zoe', '!zoe'], ['Bram', '!bram']]) {
      await open(t, who);
      await stickers(t);
      await page.locator('.u-picker .u-pack', {hasText: 'Brown & Cony'}).waitFor({timeout: 8000});
      assert.deepEqual(await rowTexts(page), ['#Telegram', 'Recent', 'Cats', 'Dogs', '#LINE', 'Brown & Cony', 'Moving Sally'], tag + ' ' + who + ' row with one heading per source');
      assert.deepEqual(await page.locator('.u-picker .u-pick-head').allInnerTexts(), ['Recent', 'Favorites'], tag + ' Telegram Recent opens first');
      await tap(t, page.locator('.u-picker .u-pack', {hasText: 'Brown & Cony'}));
      await page.waitForFunction(() => { const imgs = [...document.querySelectorAll('.u-picker .u-sticker-grid .u-pick-tile img')]; return imgs.length === 6 && imgs.every(i => i.complete && i.naturalWidth > 0); }, null, {timeout: 8000});
      assert.deepEqual(await page.locator('.u-picker .u-pick-head').allInnerTexts(), ['Brown & Cony'], tag + ' pack title');
      const on = await page.locator('.u-picker .u-pack.on').allInnerTexts();
      assert.deepEqual(on, ['Brown & Cony'], tag + ' chosen pack is lit');
      const fits = await page.evaluate(() => { const p = document.querySelector('.u-picker'), r = p.getBoundingClientRect(); return [...p.querySelectorAll('.u-sticker-grid .u-pick-tile')].every(e => { const b = e.getBoundingClientRect(); return b.left >= r.left - 1 && b.right <= r.right + 1; }); });
      assert.ok(fits, tag + ' stickers fit the panel');
      if (who === 'Aiko') await shot(page, `line-stickers-on-${tag}.png`);
      const n0 = sends().length;
      await tap(t, page.locator('.u-picker .u-sticker-grid .u-pick-tile').nth(1));
      for (let i = 0; i < 60 && sends().length < n0 + 1; i++) await new Promise(r => setTimeout(r, 100));
      const got = sends().slice(n0);
      assert.equal(got.length, 1, tag + ' ' + who + ' one send');
      assert.ok(decodeURIComponent(got[0].path).includes(room), tag + ' sent to ' + who);
      assert.match(got[0].path, /\/send\/m\.sticker\//, tag + ' ' + who + ' an m.sticker');
      assert.equal(got[0].body.url, 'mxc://messenger.internal/ln11537_1', tag + ' the picked LINE sticker');
      const ref = got[0].body.info['fi.mau.bridged_sticker'];
      if (who === 'Aiko') assert.deepEqual(ref, {network: 'line', id: '52000001', pack_url: 'https://store.line.me/stickershop/product/11537'}, tag + ' native LINE sticker reference');
      else assert.equal(ref, undefined, tag + ' ' + who + ': no LINE reference off LINE');
      await page.locator('.u-row.outgoing .u-media.sticker').last().waitFor({timeout: 5000});
    }
    assert.ok(await page.evaluate(() => { const b = document.querySelector('.u-thread-body'), c = document.querySelector('.u-composer'); return b.scrollWidth <= b.clientWidth + 1 && c.scrollWidth <= c.clientWidth + 1; }), tag + ' no sideways overflow');
    assert.deepEqual(errors, [], tag + ' page errors');
    await ctx.close();
    console.log('ok', tag);
  }
  await browser.close();
  console.log('PASS line_stickers_browser ' + MODE);
})().catch(e => { console.error('FAIL', e); process.exit(1); });
