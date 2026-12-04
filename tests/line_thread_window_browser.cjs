// Issue 598 (reopened 4 Dec): the phone app's Messenger page was ended by Android at 400-600 MB with a LINE chat
// open. The open chat drew every message it had loaded (history scrolled back through, a reopened chat's whole cache)
// with all their photos and stickers. On a phone (412 px, touch, Android app user agent) this scrolls a 1500-message
// LINE group back and forth and checks: the chat draws at most THREAD_SHOWN.max (200) posts at a time, scrolling up
// still reaches older messages and down newer ones without the place jumping, Scroll to newest lands on the newest,
// a reopened chat draws only its newest page, and the page's memory (after the browser drops its caches, as a phone
// under pressure does) stays bounded.
// AGENT_STAGE_DIR=<dir> python3 tests/line_chat_stage.py <port> &  then
// SHELL_DIR=<wizard-ux>/web PLAYWRIGHT_MODULE=... node tests/line_thread_window_browser.cjs [outdir]
// BEFORE=<path to an older static/unified.js> runs the same steps on that copy (no checks, numbers only).
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path');
const dir = process.env.AGENT_STAGE_DIR;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const out = path.resolve(process.argv[2] || dir); fs.mkdirSync(out, {recursive: true});
const WEB = process.env.SHELL_DIR, BEFORE = process.env.BEFORE, PAGES = +(process.env.PAGES || 12);
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};
const UA = 'Mozilla/5.0 (Linux; Android 15; SM-S938B Build/AP3A; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/131.0.0.0 Mobile Safari/537.36 WizardOS-Android/0.10.109';

(async () => {
  const browser = await chromium.launch(), bcdp = await browser.newBrowserCDPSession();
  const ctx = await browser.newContext({viewport: {width: 412, height: 915}, deviceScaleFactor: 2.6, isMobile: true, hasTouch: true, userAgent: UA});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const f = WEB && path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
    if (!f || !fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
    return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
  });
  if (BEFORE) await ctx.route(/\/unified\.js(\?|$)/, r => r.fulfill({status: 200, contentType: 'application/javascript', body: fs.readFileSync(BEFORE)}));
  const page = await ctx.newPage(), cdp = await ctx.newCDPSession(page), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('crash', () => errors.push('PAGE CRASHED'));
  // The renderer's resident memory, read from /proc for this browser's renderer processes.
  const rss = async () => {
    const {processInfo} = await bcdp.send('SystemInfo.getProcessInfo'); let kb = 0;
    for (const p of processInfo) if (p.type === 'renderer') { try { kb = Math.max(kb, +/VmRSS:\s+(\d+)/.exec(fs.readFileSync('/proc/' + p.id + '/status', 'utf8'))[1]); } catch { /* gone */ } }
    return Math.round(kb / 1024);
  };
  const kept = async () => { // what stays after the browser drops every cache it can (a phone under memory pressure)
    await cdp.send('Memory.simulatePressureNotification', {level: 'critical'}); await cdp.send('HeapProfiler.collectGarbage');
    await page.waitForTimeout(2500); return rss();
  };
  let failed = 0;
  const check = (ok, what) => { if (BEFORE) { console.log('     ' + what); return; } console.log((ok ? 'ok   ' : 'FAIL ') + what); if (!ok) failed++; };
  const drawn = () => page.evaluate(() => {
    const ids = [...document.querySelectorAll('.u-thread-body .u-row[data-id^="$g"]')].map(r => +r.dataset.id.slice(2));
    return {rows: document.querySelectorAll('.u-thread-body .u-row').length, first: Math.min(...ids), last: Math.max(...ids), imgs: document.querySelectorAll('.u-thread-body img').length};
  });
  const topRow = () => page.evaluate(() => {
    const sc = document.querySelector('.u-timeline'), top = sc.getBoundingClientRect().top;
    const r = [...sc.querySelectorAll('.u-row')].find(x => x.getBoundingClientRect().bottom > top + 1);
    return r && {id: r.dataset.id, y: Math.round(r.getBoundingClientRect().top - top)};
  });
  const where = id => page.evaluate(id => { const sc = document.querySelector('.u-timeline'), r = sc.querySelector(`.u-row[data-id="${id}"]`); return r ? Math.round(r.getBoundingClientRect().top - sc.getBoundingClientRect().top) : null; }, id);
  await page.goto(st.origin + '/');
  await page.locator('.u-person').first().waitFor({timeout: 30000});
  const base = await kept();
  await page.locator('.u-person', {hasText: 'Kyoto trip'}).first().tap();
  await page.locator('.u-thread-body .u-row').first().waitFor({timeout: 30000});
  await page.waitForTimeout(1500);
  let d = await drawn();
  console.log(`open: ${d.rows} rows, messages ${d.first}-${d.last}, renderer ${await rss()} MB`);
  check(d.last === st.long - 1, 'the newest message is drawn on open');
  // Scroll back through the history like a thumb, a screen at a time.
  let most = 0, oldest = d.first, jumps = 0;
  for (let i = 1; i <= PAGES; i++) {
    for (let k = 0; k < 10; k++) {
      const before = await topRow(), step = await page.evaluate(() => Math.min(600, document.querySelector('.u-timeline').scrollTop));
      await page.evaluate(() => document.querySelector('.u-timeline').scrollBy(0, -600));
      await page.waitForTimeout(150);
      const moved = before && await where(before.id);
      if (before && moved != null && Math.abs(moved - before.y - step) > 30) { jumps++; console.log(`  jump: ${before.id} at ${before.y} -> ${moved} (scrolled ${step})`); }
    }
    await page.waitForTimeout(800);
    d = await drawn(); most = Math.max(most, d.rows); oldest = Math.min(oldest, d.first);
    console.log(`  back ${i}: ${d.rows} rows (${d.imgs} pictures), messages ${d.first}-${d.last}, renderer ${await rss()} MB`);
  }
  const deep = await rss(), deepKept = await kept();
  console.log(`after ${PAGES} screens back: renderer ${deep} MB, ${deepKept} MB once caches are dropped (list alone ${base} MB)`);
  check(most <= 200, `at most 200 messages drawn at a time while scrolling back (most ${most})`);
  check(oldest < st.long - 400, `scrolling up still reaches older messages (oldest drawn ${oldest})`);
  check(jumps === 0, `the place never jumps while older messages are drawn and newer ones let go (${jumps} jumps)`);
  check(deepKept - base < 120, `the page keeps under 120 MB more than the chat list after scrolling back (${deepKept - base} MB)`);
  // Scroll down again: newer messages are drawn again.
  const turn = d.last;
  let downJumps = 0;
  for (let k = 0; k < 80 && (await drawn()).last <= turn + 30; k++) {
    const before = await topRow(), step = await page.evaluate(() => { const sc = document.querySelector('.u-timeline'); return Math.min(600, sc.scrollHeight - sc.clientHeight - sc.scrollTop); });
    await page.evaluate(() => document.querySelector('.u-timeline').scrollBy(0, 600)); await page.waitForTimeout(150);
    const moved = before && await where(before.id);
    if (before && moved != null && Math.abs(before.y - step - moved) > 30) { downJumps++; console.log(`  jump down: ${before.id} at ${before.y} -> ${moved} (scrolled ${step})`); }
  }
  await page.waitForTimeout(800);
  d = await drawn();
  console.log(`  down again: ${d.rows} rows, messages ${d.first}-${d.last}`);
  check(d.last > turn && d.rows <= 200, `scrolling down draws newer messages again (${turn} -> ${d.last})`);
  check(downJumps === 0, `the place never jumps while newer messages are drawn and older ones let go (${downJumps} jumps)`);
  const pill = page.getByRole('button', {name: 'Scroll to newest'});
  check(await pill.isVisible(), 'Scroll to newest shows while newer messages are below the window');
  await page.screenshot({path: path.join(out, 'thread-window-scrolled.png')});
  await pill.tap(); await page.waitForTimeout(1200);
  d = await drawn();
  const newest = await page.evaluate(id => { const sc = document.querySelector('.u-timeline'), r = sc.querySelector(`.u-row[data-id="${id}"]`); return !!r && r.getBoundingClientRect().bottom <= sc.getBoundingClientRect().bottom + 2 && sc.scrollHeight - sc.scrollTop - sc.clientHeight < 80; }, '$g' + (st.long - 1));
  console.log(`  Scroll to newest: ${d.rows} rows, messages ${d.first}-${d.last}`);
  check(newest && d.last === st.long - 1, 'Scroll to newest lands on the newest message');
  await page.screenshot({path: path.join(out, 'thread-window-newest.png')});
  // Reopen: the chat keeps every loaded message in memory, but draws only its newest page.
  await page.locator('.u-back').first().tap();
  await page.locator('.u-person', {hasText: 'Kyoto trip'}).first().waitFor();
  const t0 = Date.now();
  await page.locator('.u-person', {hasText: 'Kyoto trip'}).first().tap();
  await page.locator('.u-thread-body .u-row').first().waitFor({timeout: 30000});
  const reopened = Date.now() - t0;
  await page.waitForTimeout(1000);
  d = await drawn();
  console.log(`reopen: ${d.rows} rows in ${reopened} ms, messages ${d.first}-${d.last}`);
  check(d.rows <= 80 && d.last === st.long - 1, `a reopened chat draws only its newest messages (${d.rows} rows)`);
  // A search result far back in the chat (outside the drawn window) still opens on that message.
  await page.locator('.u-back').first().tap();
  await page.getByRole('button', {name: 'Search', exact: true}).first().tap();
  await page.getByRole('searchbox', {name: 'Search chats and messages'}).fill('message 700 about the trip');
  const hit = page.locator('.u-person', {hasText: 'message 700 about the trip'}).first();
  await hit.waitFor({timeout: 15000});
  await hit.tap();
  await page.locator('.u-row[data-id="$g700"]').waitFor({timeout: 30000});
  await page.waitForTimeout(1500);
  d = await drawn();
  const seen = await page.evaluate(() => { const sc = document.querySelector('.u-timeline'), r = sc.querySelector('.u-row[data-id="$g700"]').getBoundingClientRect(), b = sc.getBoundingClientRect(); return r.bottom > b.top && r.top < b.bottom; });
  console.log(`search jump: ${d.rows} rows, messages ${d.first}-${d.last}`);
  check(seen && d.rows <= 200, `a search result outside the window opens on that message (${d.rows} rows)`);
  check(!errors.length, `no page error ${JSON.stringify(errors)}`);
  await browser.close();
  if (failed) { console.log(`FAILED ${failed}`); process.exit(1); }
  console.log(BEFORE ? 'BEFORE RUN DONE' : 'ALL OK');
})().catch(e => { console.error(e); process.exit(1); });
