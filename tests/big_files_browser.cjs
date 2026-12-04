// Issue 524: files and videos as big as the networks carry, on a real Synapse run the way a box runs it.
// Staged by tests/big_files_stage.py (real ViewServer + UnifiedInbox upload/send/media path, a real Synapse with the
// generated homeserver.yaml and the compose TMPDIR; the stage plays the bridges with their own appservice tokens).
//  1. Received: a 180 MB MP4 on Telegram is a video bubble that starts playing within a few seconds and can be
//     scrubbed; a 1.5 GB file on Telegram and a 60 MB file on WhatsApp are file bubbles with their names and sizes that
//     download with the same SHA-256 as the original.
//  2. Sent: a 180 MB video and a 1 GB file from the Telegram chat go up in parts with "Sending N%" on the bubble and
//     reach Synapse byte for byte as one m.video and one m.file; Messenger's memory does not grow by the file size.
//  3. Over the network's own limit (Signal 100 MB): refused before any upload, naming the limit.
// AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web PLAYWRIGHT_MODULE=<playwright> node tests/big_files_browser.cjs [shots dir]
// SEND_FILE_MB (1024) sets the sent file's size; SKIP_SEND=1 / SKIP_RECEIVE=1 run one half.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), crypto = require('node:crypto'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR; assert.ok(dir, 'AGENT_STAGE_DIR is required');
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const out = path.resolve(process.argv[2] || path.join(dir, 'shots')); fs.mkdirSync(out, {recursive: true});
const WEB = process.env.WIZARD_WEB_DIR; assert.ok(WEB, 'WIZARD_WEB_DIR (wizard-ux/web) is required');
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};
const NAMES = {telegram: 'Zoe (Telegram)', whatsapp: 'Bram (WhatsApp)', signal: 'Sam (Signal)'};
const MB = 1048576, results = {};

const sha = file => new Promise((resolve, reject) => { const h = crypto.createHash('sha256'); fs.createReadStream(file).on('data', d => h.update(d)).on('end', () => resolve(h.digest('hex'))).on('error', reject); });
const rss = () => +(/VmRSS:\s+(\d+)/.exec(fs.readFileSync('/proc/' + st.pid + '/status', 'utf8')) || [0, 0])[1] * 1024;
function random(file, mb) {
  if (fs.existsSync(file) && fs.statSync(file).size === mb * MB) return file;
  const fd = fs.openSync(file, 'w'); for (let i = 0; i < mb; i++) fs.writeSync(fd, crypto.randomBytes(MB)); fs.closeSync(fd); return file;
}
async function synapse(p, opts = {}) {
  const r = await fetch(st.synapse + p, {...opts, headers: {Authorization: 'Bearer ' + st.owner_token, ...(opts.headers || {})}});
  assert.ok(r.ok, p + ' ' + r.status); return r;
}
async function synapseSha(mxc) {
  const [server, id] = mxc.slice(6).split('/');
  const r = await synapse('/_matrix/client/v1/media/download/' + server + '/' + id), h = crypto.createHash('sha256');
  for await (const chunk of r.body) h.update(chunk);
  return h.digest('hex');
}

async function setup(browser) {
  const ctx = await browser.newContext({viewport: {width: 412, height: 860}, deviceScaleFactor: 2, isMobile: true, hasTouch: true, colorScheme: 'dark', acceptDownloads: true});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const f = path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
    if (!fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
    return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
  });
  await ctx.addInitScript(() => {
    const mark = () => { const r = document.documentElement; if (!r) return false; r.dataset.wzHosted = ''; r.dataset.colorScheme = 'dark'; return true; };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(st.origin + '/');
  await page.locator('.u-person').first().waitFor({timeout: 20000});
  return {ctx, page, errors};
}
async function openChat(page, network) {
  if (await page.locator('.u-thread-body').count()) { await page.locator('.u-back').first().tap(); await page.locator('.u-person').first().waitFor(); }
  await page.locator('.u-person', {hasText: NAMES[network]}).first().tap();
  await page.locator('.u-composer textarea').waitFor({timeout: 15000});
}
async function pick(page, item, files) {
  await page.locator('.u-composer .u-attach').tap();
  const menu = page.locator('.u-menu.u-attach-menu, .wos-context-menu'); await menu.waitFor({timeout: 5000});
  const [chooser] = await Promise.all([page.waitForEvent('filechooser', {timeout: 5000}), menu.getByRole('menuitem', {name: item, exact: true}).tap()]);
  await chooser.setFiles(files);
}
async function download(page, name, saveAs) {
  const link = page.locator('.u-file', {hasText: name}).last();
  await link.scrollIntoViewIfNeeded();
  const label = await link.locator('.u-file-size').textContent();
  const box = await link.boundingBox(), started = Date.now();
  const [dl] = await Promise.all([page.waitForEvent('download', {timeout: 600000}), page.mouse.click(box.x + box.width / 2, box.y + box.height / 2)]);
  const firstLabel = await link.locator('.u-file-size').textContent().catch(() => '');
  await dl.saveAs(saveAs);
  return {label, firstLabel, seconds: Math.round((Date.now() - started) / 100) / 10, size: fs.statSync(saveAs).size, sha256: await sha(saveAs), failure: await dl.failure()};
}

async function sendOne(page, item, file, msgtype) {
  const size = fs.statSync(file).size, room = encodeURIComponent(st.rooms.telegram);
  await pick(page, item, [file]);
  await page.locator('.u-attach-strip .ch-att').first().waitFor({timeout: 30000});
  const base = rss(); let peak = base; const seen = new Set(); const started = Date.now();
  await page.locator('.u-composer .u-send').first().tap();
  for (let i = 0; i < 6000; i++) {
    peak = Math.max(peak, rss());
    for (const t of await page.locator('.u-message.pending .u-send-progress').allInnerTexts().catch(() => [])) if (t) seen.add(t);
    if (i > 10 && !(await page.locator('.u-message.pending').count())) break;
    await page.waitForTimeout(100);
  }
  const seconds = Math.round((Date.now() - started) / 100) / 10;
  const failed = await page.locator('.u-message.failed').count();
  const events = (await (await synapse('/_matrix/client/v3/rooms/' + room + '/messages?dir=b&limit=10')).json()).chunk
    .filter(e => e.sender === '@owner:messenger.internal' && e.content?.msgtype === msgtype && e.content?.info?.size === size);
  const ev = events[0];
  const steps = [...seen];
  return {size, seconds, failed, progress: steps.length > 4 ? [steps[0], steps[1], '…' + steps.length + ' steps…', steps[steps.length - 1]] : steps, rssGrowthMB: Math.round((peak - base) / MB), event: ev && {msgtype: ev.content.msgtype, body: ev.content.body, size: ev.content.info.size, mimetype: ev.content.info.mimetype},
    sameBytes: ev ? (await synapseSha(ev.content.url)) === await sha(file) : false};
}

(async () => {
  const browser = await chromium.launch();
  if (!process.env.SKIP_RECEIVE) {
    const t = await setup(browser); await openChat(t.page, 'telegram');
    // 1a. the 180 MB video: a video bubble that plays from the start within seconds, then scrubs.
    const vid = Object.entries(st.files).find(([, f]) => f.network === 'telegram' && f.size < 1024 * MB);
    const row = t.page.locator('.u-row:has(.u-media video)').last();
    await row.waitFor({timeout: 20000}); await row.scrollIntoViewIfNeeded();
    await t.page.screenshot({path: path.join(out, 'received-telegram.png')});
    const tapped = Date.now(); await row.locator('.u-media').tap();
    await t.page.waitForFunction(() => { const x = document.querySelector('.u-video-view video') || [...document.querySelectorAll('.u-media video')].pop(); return x && !x.paused && x.currentTime > 0.3; }, null, {timeout: 60000});
    const firstPlay = (Date.now() - tapped) / 1000;
    await t.page.screenshot({path: path.join(out, 'playing.png')});
    const scrub = await (await t.page.evaluateHandle(() => document.querySelector('.u-video-view video') || [...document.querySelectorAll('.u-media video')].pop())).evaluate(async x => { const at = Date.now(); x.currentTime = 40; await new Promise(r => x.addEventListener('seeked', r, {once: true})); await new Promise(r => setTimeout(r, 1500)); return {seekedMs: Date.now() - at, now: x.currentTime, playing: !x.paused, duration: x.duration}; });
    await t.page.keyboard.press('Escape'); await t.page.waitForTimeout(500);
    results.video = {name: vid[0], sizeMB: Math.round(vid[1].size / MB), firstPlaySeconds: Math.round(firstPlay * 10) / 10, scrub};
    console.log('video', JSON.stringify(results.video));
    // 1b. the 1.5 GB file: right name and size, downloads, same bytes.
    const [fname, f] = Object.entries(st.files).find(([, x]) => x.network === 'telegram' && x.size >= 1024 * MB);
    results.bigFile = {name: fname, ...(await download(t.page, fname, path.join(dir, 'got-' + fname)))}; results.bigFile.want = f.sha256;
    console.log('bigFile', JSON.stringify(results.bigFile));
    fs.rmSync(path.join(dir, 'got-' + fname), {force: true});
    // 1c. WhatsApp 60 MB.
    await openChat(t.page, 'whatsapp');
    const [wname, w] = Object.entries(st.files).find(([, x]) => x.network === 'whatsapp');
    await t.page.screenshot({path: path.join(out, 'received-whatsapp.png')});
    results.waFile = {name: wname, ...(await download(t.page, wname, path.join(dir, 'got-' + wname)))}; results.waFile.want = w.sha256;
    console.log('waFile', JSON.stringify(results.waFile));
    results.receiveErrors = t.errors; await t.ctx.close();
  }
  if (!process.env.SKIP_SEND) {
    const t = await setup(browser); await openChat(t.page, 'telegram');
    results.sendVideo = await sendOne(t.page, 'Photo or video', path.join(dir, 'big-video.mp4'), 'm.video');
    console.log('sendVideo', JSON.stringify(results.sendVideo));
    await t.page.screenshot({path: path.join(out, 'sent-video.png')});
    results.sendFile = await sendOne(t.page, 'File', random(path.join(dir, 'send-file.bin'), +(process.env.SEND_FILE_MB || 1024)), 'm.file');
    console.log('sendFile', JSON.stringify(results.sendFile));
    await t.page.screenshot({path: path.join(out, 'sent-file.png')});
    // 3. Signal takes 100 MB: refused before upload, in plain words.
    await openChat(t.page, 'signal');
    let uploads = 0; t.page.on('request', r => { if (/\/upload\?/.test(r.url())) uploads++; });
    await pick(t.page, 'File', [random(path.join(dir, 'report-150MB.pdf'), 150)]);
    await t.page.locator('.u-toast').first().waitFor({timeout: 10000});
    results.signal = {toast: await t.page.locator('.u-toast').allInnerTexts(), tray: await t.page.locator('.u-attach-strip .ch-att').count(), uploads};
    await t.page.screenshot({path: path.join(out, 'signal-limit.png')});
    console.log('signal', JSON.stringify(results.signal));
    results.sendErrors = t.errors; await t.ctx.close();
  }
  await browser.close();
  fs.writeFileSync(path.join(out, 'results.json'), JSON.stringify(results, null, 2));
  if (process.env.NO_ASSERT) return;
  if (results.video) {
    assert.ok(results.video.firstPlaySeconds < 5, 'the 180 MB video plays within a few seconds');
    assert.ok(results.video.scrub.playing && results.video.scrub.now >= 40, 'it scrubs and keeps playing');
    for (const k of ['bigFile', 'waFile']) {
      assert.equal(results[k].sha256, results[k].want, k + ': the downloaded bytes are the original');
      assert.equal(results[k].failure, null);
    }
    assert.match(results.bigFile.label, /1\.5 GB/); assert.match(results.waFile.label, /60(\.0)? MB/);
    assert.deepEqual(results.receiveErrors, []);
  }
  if (results.sendVideo) {
    for (const k of ['sendVideo', 'sendFile']) {
      const r = results[k];
      assert.equal(r.failed, 0, k + ': sent'); assert.ok(r.event, k + ': one event with the full size reached the room');
      assert.ok(r.sameBytes, k + ': the homeserver holds the same bytes');
      assert.ok(r.progress.some(p => /^Sending \d+%$/.test(p)), k + ': the bubble showed upload progress');
      assert.ok(r.rssGrowthMB < 150, k + ': Messenger did not hold the file in memory (' + r.rssGrowthMB + ' MB)');
    }
    assert.equal(results.sendVideo.event.msgtype, 'm.video');
    assert.ok(results.signal.toast.some(s => /^Signal takes files up to 100 MB\. report-150MB\.pdf is 150 MB\.$/.test(s)), 'Signal names its limit');
    assert.equal(results.signal.tray, 0); assert.equal(results.signal.uploads, 0);
    assert.deepEqual(results.sendErrors, []);
  }
  console.log('PASS big files');
})().catch(e => { console.error(e); process.exit(1); });
