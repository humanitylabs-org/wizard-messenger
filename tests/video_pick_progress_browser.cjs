// Issue 931: picked videos and photos are in the message box at once, show their upload progress, a cut connection ends
// in Retry that finishes the upload, and a send made while files still go up shows that progress on its bubble.
// Usage: AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web python3 tests/agent_drafts_stage.py <port> &
//        AGENT_STAGE_DIR=<dir> SHELL_DIR=<wizard-ux>/web VIDEO_DIR=<dir> node tests/video_pick_progress_browser.cjs
// VIDEO_DIR holds VID_931a.webm and VID_931b.webm (~45 MB each, over the 25 MB draft limit) and VID_931c.webm (~14 MB),
// e.g. ffmpeg -f lavfi -i "testsrc2=size=1280x720:rate=30,noise=alls=60:allf=t" -t 20 -c:v libvpx -b:v 20M -an VID_931a.webm
// STATIC_DIR=<other>/static runs another unified.js (before). SHOTS=<dir> saves phone and desktop shots.
// CASES=1,4 runs only those cases. FIRST_MS (default 150) is the budget from the picker closing to every chip being in the box.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR || '/tmp/agentkeys', vids = process.env.VIDEO_DIR || '/tmp/videos931';
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const auth = {Authorization: 'Bearer ' + st.agents.Oscar, 'Content-Type': 'application/json'};
const FIRST = Number(process.env.FIRST_MS || 150), SHOTS = process.env.SHOTS;
const run = n => !process.env.CASES || process.env.CASES.split(',').includes(String(n)); // CASES=2,3 runs only those
const staticDir = process.env.STATIC_DIR || path.join(__dirname, '../static');
const drafts = async () => (await (await fetch(st.origin + '/api/drafts', {headers: auth})).json()).result.drafts.filter(d => d.person_id === st.alice);
const until = async (fn, what, ms = 60000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await fn()) return; await new Promise(r => setTimeout(r, 100)); } throw new Error('timed out: ' + what); };
const BIG = ['VID_931a.webm', 'VID_931b.webm'].map(f => path.join(vids, f)), SMALL = path.join(vids, 'VID_931c.webm');

async function photo(browser) {
  const page = await browser.newPage();
  const b64 = await page.evaluate(async () => {
    const c = new OffscreenCanvas(1600, 1200), g = c.getContext('2d'); g.fillStyle = '#3a7'; g.fillRect(0, 0, 1600, 1200); g.fillStyle = '#fd4'; g.fillRect(300, 200, 700, 500);
    const u = new Uint8Array(await (await c.convertToBlob({type: 'image/jpeg', quality: 0.9})).arrayBuffer()); let s = ''; for (const b of u) s += String.fromCharCode(b); return btoa(s);
  });
  await page.close();
  const file = path.join(vids, 'IMG_931.jpg'); fs.writeFileSync(file, Buffer.from(b64, 'base64'));
  return file; // Playwright takes paths or buffers in one pick, never both
}

// A real line between the browser and the box: Chrome goes through this HTTP proxy, which sends request bodies on at
// `rate` bytes a second and can cut the line (every open connection dropped, new ones refused) and bring it back.
// DevTools' offline switch is no real cut: an upload already handed over still finishes.
function line(rate) {
  const http = require('node:http'), open = new Set(); let down = false;
  const server = http.createServer((req, res) => {
    if (down) return req.socket.destroy();
    const u = new URL(req.url), up = http.request({host: u.hostname, port: u.port, path: u.pathname + u.search, method: req.method, headers: req.headers}, r => { res.writeHead(r.statusCode, r.headers); r.pipe(res); });
    if (!open.has(req.socket)) { open.add(req.socket); req.socket.once('close', () => open.delete(req.socket)); } // keep-alive: one socket, many requests
    up.on('error', () => req.socket.destroy());
    let sent = 0; const t0 = Date.now();
    req.on('data', chunk => { sent += chunk.length; up.write(chunk); const ahead = sent / line.rate * 1000 - (Date.now() - t0); if (ahead > 0) { req.pause(); setTimeout(() => req.resume(), ahead); } });
    req.on('end', () => up.end());
  });
  line.rate = rate;
  return new Promise(r => server.listen(0, '127.0.0.1', () => r({port: server.address().port, cut() { down = true; for (const sock of open) sock.destroy(); }, restore(newRate) { down = false; if (newRate) line.rate = newRate; }, close: () => server.close()})));
}
async function open(browser, viewport, mobile = true) {
  const ctx = await browser.newContext({viewport, isMobile: mobile, hasTouch: mobile});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route(/\/(unified\.js|unified\.css)(\?|$)/, r => { const f = path.basename(new URL(r.request().url()).pathname); return r.fulfill({status: 200, contentType: f.endsWith('.js') ? 'text/javascript' : 'text/css', body: fs.readFileSync(path.join(staticDir, f))}); });
  await ctx.route('**/wizard-os-home/**', r => {
    if (!process.env.SHELL_DIR) return r.continue();
    const f = path.join(process.env.SHELL_DIR, 'core', path.basename(new URL(r.request().url()).pathname));
    return r.fulfill({status: 200, contentType: f.endsWith('.css') ? 'text/css' : 'text/javascript', body: fs.existsSync(f) ? fs.readFileSync(f) : ''});
  });
  // Time from the picker closing (the file input's change event) to every picked item being a chip in the box.
  await ctx.addInitScript(() => {
    document.addEventListener('change', e => {
      if (e.target?.type !== 'file') return;
      const t0 = performance.now(), want = e.target.files.length + document.querySelectorAll('.u-attach-strip .ch-att').length;
      window.__chips = null;
      const look = () => { if (window.__chips == null && document.querySelectorAll('.u-attach-strip .ch-att').length >= want) window.__chips = performance.now() - t0; };
      const mo = new MutationObserver(look); mo.observe(document, {childList: true, subtree: true});
      setTimeout(() => mo.disconnect(), 60000);
    }, true);
  });
  const t = {sends: [], sendUploads: 0, puts: 0};
  await ctx.route(/\/api\/drafts\/[0-9a-f]+\/attachments\?/, r => { if (r.request().method() === 'PUT') t.puts++; return r.continue(); });
  await ctx.route(/\/api\/unified\/people\/[^/]+\/upload\?/, r => { t.sendUploads++; return r.continue(); });
  await ctx.route(/\/api\/unified\/people\/[^/]+\/send(\?|$)/, r => { t.sends.push(JSON.parse(r.request().postData() || '{}')); return r.continue(); });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(st.origin + '/'); await page.locator('.u-person', {hasText: 'Alice Example'}).first().click();
  const field = page.locator('textarea[aria-label="Message"]'); await field.waitFor(); await page.waitForTimeout(1200);
  const cdp = await ctx.newCDPSession(page); await cdp.send('Network.enable');
  const net = (up, offline = false) => cdp.send('Network.emulateNetworkConditions', {offline, latency: offline ? 0 : 40, uploadThroughput: up, downloadThroughput: 20e6 / 8});
  return {ctx, page, field, cdp, net, t, errors};
}
const chipTexts = page => page.evaluate(() => [...document.querySelectorAll('.u-attach-strip .ch-att')].map(c => ({text: c.textContent.replace(/\s+/g, ' ').trim(), cls: c.className, spin: !!c.querySelector('.ch-attspin')})));
// Every distinct text an element matching sel shows over ms, polled each frame inside the page.
const watchTexts = (page, sel, ms) => page.evaluate(([sel, ms]) => new Promise(done => { const seen = []; const end = performance.now() + ms;
  const look = () => { for (const el of document.querySelectorAll(sel)) { const t = el.textContent.replace(/\s+/g, ' ').trim(); if (t && !seen.includes(t)) seen.push(t); } if (performance.now() < end) requestAnimationFrame(look); else done(seen); }; look(); }), [sel, ms]);
const pcts = texts => [...new Set(texts.map(t => (t.match(/(\d+)%/) || [])[1]).filter(Boolean).map(Number))];

(async () => {
  for (const f of [...BIG, SMALL]) assert.ok(fs.existsSync(f), 'test video ' + f);
  assert.ok(!(await drafts()).some(d => d.attachments?.length), 'start from a fresh stage (no files in a draft for Alice)');
  const browser = await chromium.launch(), img = await photo(browser);

  // 1. Two ~45 MB phone videos, phone size, a 4x slower CPU: both in the box at once, saying they go up on Send; Send
  //    shows each one's progress on its bubble and delivers both.
  if (run(1)) {
    const s = await open(browser, {width: 412, height: 860});
    await s.cdp.send('Emulation.setCPUThrottlingRate', {rate: 4});
    await s.page.locator('input[type=file]').setInputFiles(BIG);
    await s.page.waitForFunction(() => window.__chips != null, null, {timeout: 30000});
    const ms = await s.page.evaluate(() => window.__chips), first = await chipTexts(s.page);
    console.log(`two big videos: in the box after ${ms.toFixed(0)} ms: ${JSON.stringify(first.map(c => c.text))}`);
    if (SHOTS) await s.page.screenshot({path: path.join(SHOTS, 'phone-big-videos-picked.png')});
    assert.ok(ms <= FIRST, `both videos in the box within ${FIRST} ms (took ${ms.toFixed(0)} ms)`);
    assert.equal(first.length, 2);
    assert.ok(first.every(c => /VID_931[ab]\.webm/.test(c.text) && c.spin), 'each video shows by name with a spinner while its picture is drawn');
    assert.ok(first.every(c => /Uploads when you send/.test(c.text)), 'a video over 25 MB says it uploads when sent');
    await s.page.locator('.u-attach-strip .ch-attimg').nth(1).waitFor({timeout: 30000});
    const drawn = await chipTexts(s.page);
    assert.ok(drawn.every(c => !c.spin && /0:(19|20)/.test(c.text) && /Uploads when you send/.test(c.text)), 'first frame and length fill in; the note stays: ' + JSON.stringify(drawn));
    if (SHOTS) await s.page.screenshot({path: path.join(SHOTS, 'phone-big-videos-ready.png')});
    await s.cdp.send('Emulation.setCPUThrottlingRate', {rate: 1});
    await s.net(60e6 / 8);
    await s.field.fill('Two videos 931');
    await s.page.getByRole('button', {name: 'Send', exact: true}).last().click();
    const seen = await watchTexts(s.page, '.u-send-progress', 6000);
    if (SHOTS) await s.page.screenshot({path: path.join(SHOTS, 'phone-big-videos-sending.png')});
    console.log('sending bubbles: ' + seen.join(', '));
    assert.ok(pcts(seen).length >= 3, 'the sending progress visibly advances: ' + seen.join(', '));
    await until(() => s.t.sends.length === 2, 'both videos delivered', 240000);
    assert.deepEqual(s.errors, [], 'no page errors');
    await s.ctx.close();
  }

  // 2. One photo + one 14 MB video on a slow upload: both at once; the video's chip shows its draft upload advancing;
  //    the connection cut mid-upload ends in Retry; Retry finishes it; Send uses the box's copies.
  if (run(2)) {
    const wire = await line(1e6), viaLine = await chromium.launch({args: ['--proxy-server=http://127.0.0.1:' + wire.port, '--proxy-bypass-list=<-loopback>']});
    const s = await open(viaLine, {width: 412, height: 860});
    await until(async () => (await drafts()).length === 0, 'the last send ended its draft', 30000);
    await s.page.locator('input[type=file]').setInputFiles([img, SMALL]);
    await s.page.waitForFunction(() => window.__chips != null, null, {timeout: 30000});
    const ms = await s.page.evaluate(() => window.__chips);
    console.log(`photo + video: in the box after ${ms.toFixed(0)} ms`);
    assert.ok(ms <= FIRST, `photo and video in the box within ${FIRST} ms (took ${ms.toFixed(0)} ms)`);
    const seen = await watchTexts(s.page, '.u-attach-strip .ch-att.up', 4000);
    if (SHOTS) await s.page.screenshot({path: path.join(SHOTS, 'phone-video-uploading.png')});
    console.log('video chip while uploading: ' + seen.join(' | '));
    assert.ok(pcts(seen).length >= 3, 'the upload percent visibly advances on the chip: ' + seen.join(' | '));
    wire.cut(); // the connection drops mid-upload
    await s.page.locator('.u-attach-strip .ch-att.wait').first().waitFor({timeout: 10000});
    const waiting = await chipTexts(s.page);
    if (SHOTS) await s.page.screenshot({path: path.join(SHOTS, 'phone-video-reconnecting.png')});
    console.log('cut: ' + JSON.stringify(waiting.map(c => c.text)));
    await s.page.locator('.u-attach-strip .u-attach-retry').first().waitFor({timeout: 60000});
    if (SHOTS) await s.page.screenshot({path: path.join(SHOTS, 'phone-video-retry.png')});
    const failed = await chipTexts(s.page);
    console.log('after the retries: ' + JSON.stringify(failed.map(c => c.text)));
    assert.ok(failed.some(c => /Retry/.test(c.text) && /u-attach-failed/.test(c.cls)), 'the cut upload offers Retry');
    assert.ok(failed.some(c => /×/.test(c.text)), 'and Remove');
    wire.restore(20e6);
    await s.page.locator('.u-attach-strip .u-attach-retry').first().click();
    await until(async () => (await s.page.locator('.u-attach-strip .ch-att.up, .u-attach-strip .u-attach-retry').count()) === 0
      && (await drafts())[0]?.attachments?.length === 2, 'Retry finishes the upload', 120000);
    await s.field.fill('Photo and video 931');
    await s.page.getByRole('button', {name: 'Send', exact: true}).last().click();
    await until(() => s.t.sends.length === 2, 'photo and video delivered', 120000);
    const refs = s.t.sends.flatMap(x => [x.upload_id, ...(x.upload_ids || [])]).filter(Boolean);
    console.log('sent: ' + refs.join(', ') + `, ${s.t.sendUploads} uploads at send (the video's thumbnail)`);
    assert.ok(refs.length === 2 && refs.every(x => /^draft:(image|video):/.test(x)), 'both sent from the draft copies');
    assert.deepEqual(s.errors, [], 'no page errors');
    await s.ctx.close();
    await viaLine.close(); wire.close();
  }

  // 3. Send right after picking, while the video still goes up to the draft: its bubble shows that progress; sent once.
  if (run(3)) {
    const s = await open(browser, {width: 412, height: 860});
    await until(async () => (await drafts()).length === 0, 'the last send ended its draft', 30000);
    await s.net(8e6 / 8);
    await s.page.locator('input[type=file]').setInputFiles([SMALL]);
    await s.page.locator('.u-attach-strip .ch-att').first().waitFor();
    await s.page.waitForTimeout(300);
    await s.page.getByRole('button', {name: 'Send', exact: true}).last().click();
    const seen = await watchTexts(s.page, '.u-send-progress', 5000);
    if (SHOTS) await s.page.screenshot({path: path.join(SHOTS, 'phone-sent-while-uploading.png')});
    console.log('bubble while its draft upload runs: ' + seen.join(', '));
    assert.ok(pcts(seen).length >= 3, 'the bubble shows the upload advancing: ' + seen.join(', '));
    await s.net(40e6 / 8);
    await until(() => s.t.sends.length === 1, 'the video sent while uploading is delivered', 120000);
    await s.page.waitForTimeout(1500);
    assert.equal(s.t.sends.length, 1, 'sent once'); assert.match(s.t.sends[0].upload_id, /^draft:video:/, 'from its draft copy');
    assert.equal(s.t.puts, 1, 'uploaded once');
    assert.deepEqual(s.errors, [], 'no page errors');
    await s.ctx.close();
  }

  // 4. Desktop, wide and narrow window: the same chips at once, the same progress.
  for (const [w, h] of run(4) ? [[1440, 900], [900, 800]] : []) {
    const s = await open(browser, {width: w, height: h}, false);
    await until(async () => !(await drafts()).some(d => d.attachments?.length), 'no files left in a draft', 30000); // an emptied draft is cleared later
    await s.net(8e6 / 8);
    await s.page.locator('input[type=file]').setInputFiles([img, SMALL]);
    await s.page.waitForFunction(() => window.__chips != null, null, {timeout: 30000});
    const ms = await s.page.evaluate(() => window.__chips);
    const seen = await watchTexts(s.page, '.u-attach-strip .ch-att.up', 3000);
    if (SHOTS) await s.page.screenshot({path: path.join(SHOTS, `desktop-${w}-uploading.png`)});
    console.log(`desktop ${w}x${h}: in the box after ${ms.toFixed(0)} ms; ${seen.join(' | ')}`);
    assert.ok(ms <= FIRST, `desktop ${w}: chips within ${FIRST} ms`);
    assert.ok(pcts(seen).length >= 2, `desktop ${w}: the upload percent advances`);
    // Remove both: the box empties and nothing is sent.
    for (let n = 2; n > 0; n--) await s.page.locator('.u-attach-strip .ch-attrm').first().click();
    await until(async () => (await s.page.locator('.u-attach-strip .ch-att').count()) === 0, 'removed', 10000);
    await s.net(40e6 / 8);
    await until(async () => !(await drafts()).some(d => d.attachments?.length), 'removed items leave the draft', 60000);
    assert.equal(s.t.sends.length, 0, 'nothing sent'); assert.deepEqual(s.errors, [], 'no page errors');
    await s.ctx.close();
  }
  await browser.close();
  console.log('PASS issue 931: picked videos and photos show at once with upload progress, Retry after a cut, progress on the sending bubble');
})().catch(e => { console.error(e); process.exit(1); });
