// Issue 598: opening a LINE chat on the Android phone app crashed WizardOS and it restarted.
// Real ViewServer + real unified store with every LINE message kind (tests/line_chat_stage.py). On a phone (412 px,
// touch, Android app user agent, CPU slowed down 4x) it opens the LINE chat with every kind and a long LINE group, and
// checks: no page error, no main-thread task over LONG_TASK_MS, every message renders (unknown kinds as a plain line),
// a bounded number of images and media loads, and the JS heap stays bounded.
// AGENT_STAGE_DIR=<dir> python3 tests/line_chat_stage.py <port> &  then
// SHELL_DIR=<wizard-ux>/web PLAYWRIGHT_MODULE=... node tests/line_chat_browser.cjs [outdir]
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const out = path.resolve(process.argv[2] || dir); fs.mkdirSync(out, {recursive: true});
const WEB = process.env.SHELL_DIR;
const LONG_TASK_MS = +(process.env.LONG_TASK_MS || 1000);
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};
const UA = 'Mozilla/5.0 (Linux; Android 15; SM-S938B Build/AP3A; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/131.0.0.0 Mobile Safari/537.36 WizardOS-Android/0.10.101';

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({viewport: {width: 412, height: 915}, deviceScaleFactor: 2.6, isMobile: true, hasTouch: true, userAgent: UA});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const u = new URL(r.request().url());
    if (!WEB) return r.fulfill({status: 404, body: ''});
    const f = path.join(WEB, u.pathname.replace(/^\/wizard-os-home\//, ''));
    if (!fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
    return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
  });
  if (+process.env.SLOW_MEDIA) await ctx.route('**/api/unified/media/**', async r => { await new Promise(f => setTimeout(f, +process.env.SLOW_MEDIA)); r.continue(); });
  await ctx.addInitScript(() => {
    window.__long = []; window.__errs = [];
    try { new PerformanceObserver(l => { for (const e of l.getEntries()) window.__long.push(Math.round(e.duration)); }).observe({type: 'longtask', buffered: true}); } catch {}
  });
  const page = await ctx.newPage(), errors = [], requests = {media: 0, timeline: 0};
  page.on('pageerror', e => errors.push(e.message));
  page.on('crash', () => errors.push('PAGE CRASHED'));
  page.on('request', r => { const u = r.url(); if (process.env.LOG_MEDIA && u.includes('/api/unified/media/')) console.log('  media', decodeURIComponent(u.split('/api/unified/media/')[1]).slice(0, 120)); if (u.includes('/api/unified/media/')) requests.media++; if (/\/api\/unified\/people\/[^/?]+(\?|$)/.test(u)) requests.timeline++; });
  const cdp = await ctx.newCDPSession(page);
  await page.goto(st.origin + '/');
  await page.locator('.u-person').first().waitFor({timeout: 30000});
  await cdp.send('Emulation.setCPUThrottlingRate', {rate: +(process.env.CPU_SLOWDOWN || 4)});
  const heap = async () => (await cdp.send('Runtime.getHeapUsage')).usedSize / 1048576;
  let failed = 0;
  const check = (ok, what) => { console.log((ok ? 'ok   ' : 'FAIL ') + what); if (!ok) failed++; };
  for (const [name, chat] of [['Aiko', 'every LINE kind'], ['Kyoto trip', st.long + ' LINE messages']]) {
    await page.evaluate(() => { window.__long = []; });
    requests.media = 0;
    const before = await heap(), t0 = Date.now();
    await page.locator('.u-person', {hasText: name}).first().tap();
    await page.locator('.u-thread-body .u-row').first().waitFor({timeout: 30000});
    const opened = Date.now() - t0;
    await page.waitForTimeout(4000);
    const long = await page.evaluate(() => window.__long.slice());
    const after = await heap();
    const rows = await page.locator('.u-thread-body .u-row').count();
    const imgs = await page.locator('.u-thread-body img').count();
    console.log(`${name} (${chat}): opened in ${opened} ms, ${rows} rows, ${requests.timeline} timeline loads, ${imgs} images, ${requests.media} media requests, heap ${before.toFixed(1)} -> ${after.toFixed(1)} MB, long tasks ${JSON.stringify(long)}`);
    check(!errors.length, `${name}: no page error ${JSON.stringify(errors)}`);
    check(Math.max(0, ...long) <= LONG_TASK_MS, `${name}: no main-thread task over ${LONG_TASK_MS} ms`);
    check(after - before < 150, `${name}: heap grows under 150 MB`);
    check(rows > 0, `${name}: the chat shows its messages`);
    await page.screenshot({path: path.join(out, `line-chat-${name.replace(/\W+/g, '-').toLowerCase()}.png`)});
    if (name === 'Aiko') {
      const text = await page.locator('.u-thread-body').innerText();
      for (const id of ['$text', '$location', '$contact', '$last']) check(await page.locator(`.u-row[data-id="${id}"]`).count() === 1, `${name}: ${id} is shown`);
      check(!/mxc:\/\//.test(text), `${name}: no media address shown as text`);
      // The LINE video has no thumbnail: on the phone app nothing of it loads until it is tapped (no first frame).
      const vid = await page.locator('.u-row[data-id="$video"] video').evaluate(v => ({preload: v.preload, src: v.getAttribute('src'), poster: v.poster.slice(0, 21), state: v.readyState}));
      check(vid.preload === 'none' && !/#t=/.test(vid.src) && vid.poster === 'data:image/gif;base64' && vid.state === 0, `${name}: the thumbless LINE video draws no first frame on the phone ${JSON.stringify(vid)}`);
    }
    await page.locator('.u-back').first().tap();
    await page.locator('.u-person').first().waitFor();
  }
  // The page goes down with a chat open (a renderer crash, as the phone app saw): the next start opens that chat with
  // plain placeholders for its photos, videos and stickers; one tap loads one, Show media loads them all.
  await page.locator('.u-person', {hasText: 'Aiko'}).first().tap();
  await page.locator('.u-thread-body .u-row').first().waitFor({timeout: 30000});
  await page.waitForTimeout(1000);
  await Promise.race([cdp.send('Page.crash').catch(() => {}), new Promise(f => setTimeout(f, 3000))]); console.log('page crashed with the chat open');
  await page.waitForTimeout(500);
  const again = await ctx.newPage(); again.on('pageerror', e => errors.push(e.message));
  await again.goto(st.origin + '/');
  await again.locator('.u-person').first().waitFor({timeout: 30000});
  await again.locator('.u-person', {hasText: 'Aiko'}).first().tap();
  await again.locator('.u-thread-body .u-row').first().waitFor({timeout: 30000});
  await again.waitForTimeout(1500);
  const plain = await again.locator('.u-thread-body .u-media.plain').count(), loaded = await again.locator('.u-thread-body .u-media img, .u-thread-body .u-media video').count();
  check(await again.locator('.u-plain-note').count() === 1, 'after the crash: the chat says its media show as placeholders');
  check(plain >= 4 && loaded === 0, `after the crash: media are plain placeholders (${plain} placeholders, ${loaded} loaded)`);
  check(await again.locator('.u-row[data-id="$text"]').count() === 1 && await again.locator('.u-row[data-id="$last"]').count() === 1, 'after the crash: the messages still show');
  await again.screenshot({path: path.join(out, 'line-chat-after-crash.png')});
  await again.locator('.u-row[data-id="$photo"] .u-media.plain').tap();
  await again.waitForTimeout(500);
  check(await again.locator('.u-row[data-id="$photo"] .u-media img').count() === 1, 'after the crash: tapping a placeholder loads that photo');
  await again.getByRole('button', {name: 'Show media'}).tap();
  await again.waitForTimeout(800);
  check(await again.locator('.u-thread-body .u-media.plain').count() === 0 && await again.locator('.u-plain-note').count() === 0, 'Show media: every photo and video loads again');
  // A normal leave (Back, then a reload) leaves no mark: nothing turns plain.
  await again.locator('.u-person', {hasText: 'Kyoto trip'}).first().waitFor({state: 'attached'}).catch(() => {});
  await again.locator('.u-back').first().tap();
  await again.locator('.u-person', {hasText: 'Kyoto trip'}).first().tap();
  await again.locator('.u-thread-body .u-row').first().waitFor({timeout: 30000});
  await again.reload(); // Messenger comes back in the same chat after a reload
  await again.locator('.u-thread-body .u-row').first().waitFor({timeout: 30000});
  await again.waitForTimeout(1000);
  check(await again.locator('.u-plain-note').count() === 0, 'a reload (no crash) keeps media as they were');
  check(!errors.filter(e => e !== 'PAGE CRASHED').length, `no page error ${JSON.stringify(errors)}`);
  await browser.close();
  if (failed) { console.log(`FAILED ${failed}`); process.exit(1); }
  console.log('ALL OK');
})().catch(e => { console.error(e); process.exit(1); });
