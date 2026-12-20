// Issue 934: a photo with a caption, sent on a slow phone link, stays in the chat from the tap until it is sent: the
// sending bubble (the photo from this phone, the caption, the clock) is there on every frame in between and turns into
// the sent message in place. Also a text-only send, for comparison.
// Usage: AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web python3 tests/agent_drafts_stage.py <port> &
//        AGENT_STAGE_DIR=<dir> SHELL_DIR=<wizard-ux>/web node tests/photo_caption_pending_browser.cjs
// STATIC_DIR=<other>/static runs another unified.js (before). UP_KBPS (default 400) is the phone's upload speed.
// VIEWPORT=1440x900 (or 900x800) runs the desktop shell layout instead of the phone. PICK_WAIT_MS (default 0) waits that long between picking the photo and tapping Send. SHOTS=<dir> saves phone shots.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR || '/tmp/agentkeys';
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const staticDir = process.env.STATIC_DIR || path.join(__dirname, '../static');
const UP = Number(process.env.UP_KBPS || 400) * 1000 / 8, PICK_WAIT = Number(process.env.PICK_WAIT_MS || 0), SHOTS = process.env.SHOTS;

async function photo(browser) {
  const page = await browser.newPage();
  const b64 = await page.evaluate(async () => {
    const c = new OffscreenCanvas(3000, 2000), g = c.getContext('2d');
    for (let n = 0; n < 3000; n++) { g.fillStyle = `hsl(${(n * 37) % 360} 60% ${30 + (n % 50)}%)`; g.fillRect((n * 7919) % 3000, (n * 104729) % 2000, 60, 60); }
    const u = new Uint8Array(await (await c.convertToBlob({type: 'image/jpeg', quality: 0.92})).arrayBuffer());
    let s = ''; for (let k = 0; k < u.length; k += 0x8000) s += String.fromCharCode(...u.subarray(k, k + 0x8000)); return btoa(s);
  });
  await page.close();
  return {name: 'IMG_934.jpg', mimeType: 'image/jpeg', buffer: Buffer.from(b64, 'base64')};
}

// stale: the chat opens from this phone's saved copy and the box answers its fresh copy only after STALE_MS (a slow
// link), so the send is made while that copy is on its way and the thread is replaced under it.
const STALE_MS = Number(process.env.STALE_MS || 4000);
async function open(browser, stale = false) {
  const [w, h] = (process.env.VIEWPORT || '412x860').split('x').map(Number), phone = w < 900;
  const ctx = await browser.newContext({viewport: {width: w, height: h}, isMobile: phone, hasTouch: phone});
  let slow = false;
  await ctx.route(/\/api\/unified\/people\/[^/?]+\?limit=/, async r => { if (slow) { slow = false; await new Promise(x => setTimeout(x, STALE_MS)); } return r.continue(); });
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route(/\/(unified\.js|unified\.css)(\?|$)/, r => { const f = path.basename(new URL(r.request().url()).pathname); return r.fulfill({status: 200, contentType: f.endsWith('.js') ? 'text/javascript' : 'text/css', body: fs.readFileSync(path.join(staticDir, f))}); });
  await ctx.route('**/wizard-os-home/**', r => {
    if (!process.env.SHELL_DIR) return r.continue();
    const f = path.join(process.env.SHELL_DIR, 'core', path.basename(new URL(r.request().url()).pathname));
    return r.fulfill({status: 200, contentType: f.endsWith('.css') ? 'text/css' : 'text/javascript', body: fs.existsSync(f) ? fs.readFileSync(f) : ''});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(st.origin + '/'); await page.locator('.u-person', {hasText: 'Alice Example'}).first().click();
  if (stale) { // the saved copy is kept; open Messenger again and the chat from it
    await page.locator('textarea[aria-label="Message"]').waitFor(); await page.waitForTimeout(1500);
    slow = true; await page.goto(st.origin + '/');
    const row = page.locator('.u-person', {hasText: 'Alice Example'}).first(), box = page.locator('textarea[aria-label="Message"]');
    await row.or(box).first().waitFor(); if (!await box.isVisible()) await row.click(); // Messenger may reopen the chat itself
  }
  const field = page.locator('textarea[aria-label="Message"]'); await field.waitFor(); if (!stale) await page.waitForTimeout(1200);
  const cdp = await ctx.newCDPSession(page); await cdp.send('Network.enable');
  await cdp.send('Network.emulateNetworkConditions', {offline: false, latency: 80, uploadThroughput: UP, downloadThroughput: 20e6 / 8});
  return {ctx, page, field, errors};
}

// From the tap: on every frame, is a bubble with these words in the thread, and is it sending or sent?
async function watch(page, words) {
  await page.evaluate(words => {
    window.__frames = []; const t0 = performance.now();
    const look = () => {
      const b = [...document.querySelectorAll('.u-row')].filter(x => (x.textContent || '').includes(words)).pop();
      const state = !b ? 'none' : b.querySelector('.u-status-ic.clock') ? 'sending' : b.querySelector('.u-status-ic.fail') ? 'failed' : 'sent';
      const img = b ? !!b.querySelector('img') : false;
      const last = window.__frames[window.__frames.length - 1];
      if (!last || last.state !== state || last.img !== img) window.__frames.push({ms: Math.round(performance.now() - t0), state, img});
      if (state !== 'sent' && performance.now() - t0 < 120000) requestAnimationFrame(look); else window.__done = true;
    };
    window.__done = false; queueMicrotask(look);
  }, words);
}

(async () => {
  const browser = await chromium.launch();
  const file = await photo(browser);
  console.log('photo: ' + (file.buffer.length / 1048576).toFixed(1) + ' MB, upload ' + (UP * 8 / 1000) + ' kbit/s');
  const fails = [];
  for (const kind of (process.env.KINDS || 'photo,text,photo-stale,text-stale').split(',')) {
    const {ctx, page, field, errors} = await open(browser, kind.endsWith('-stale'));
    const words = (kind.startsWith('photo') ? 'Caption 934 ' : 'Text 934 ') + Date.now();
    if (kind.startsWith('photo')) { await page.locator('input[type=file]').setInputFiles([file]); await page.locator('.u-attach-strip .ch-att').first().waitFor(); }
    if (PICK_WAIT) await page.waitForTimeout(PICK_WAIT);
    await field.fill(words);
    await watch(page, words);
    await page.getByRole('button', {name: 'Send', exact: true}).last().click();
    // The shot is taken after the box's fresh copy of the chat has landed (stale kinds), when the bubble used to be gone.
    if (SHOTS) { await page.waitForTimeout(kind.endsWith('-stale') ? STALE_MS + 800 : 400); await page.screenshot({path: path.join(SHOTS, kind + '-' + (process.env.VIEWPORT || '412x860') + '.png')}); }
    await page.waitForFunction(() => window.__done, null, {timeout: 130000});
    const frames = await page.evaluate(() => window.__frames);
    console.log(kind + ': ' + frames.map(f => f.ms + 'ms ' + f.state + (f.img ? '+img' : '')).join(' -> '));
    const first = frames.find(f => f.state !== 'none'), gone = frames.findIndex((f, i) => i > 0 && f.state === 'none' && frames.slice(0, i).some(x => x.state !== 'none'));
    if (!first || first.ms > 300) fails.push(kind + ': no sending bubble within 300 ms of the tap');
    if (gone >= 0) fails.push(kind + ': the bubble left the chat at ' + frames[gone].ms + ' ms');
    if (kind.startsWith('photo') && frames.some(f => f.state !== 'none' && !f.img)) fails.push('photo: a bubble without the photo');
    if (frames[frames.length - 1].state !== 'sent') fails.push(kind + ': never sent');
    if (errors.length) fails.push(kind + ': page errors ' + errors.join('; '));
    await ctx.close();
  }
  await browser.close();
  if (fails.length) { console.log('FAIL\n' + fails.join('\n')); process.exit(1); }
  console.log('PASS issue 934: the photo with its caption stays in the chat from the tap until it is sent');
})().catch(e => { console.error(e); process.exit(1); });
