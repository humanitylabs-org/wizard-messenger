// Issue 525 (switch telegram-originals): an old Telegram "Too large file" line opens as the real file.
// Usage: AGENT_STAGE_DIR=<dir> [ORIGINALS_ON=1] python tests/telegram_originals_stage.py <port> &   (venv python, PYTHONPATH=.:tests)
//        AGENT_STAGE_DIR=<dir> SHELL_DIR=<wizard-ux>/web [OFF=1] [ANDROID=1] node tests/telegram_originals_browser.cjs
// OFF=1 runs against a stage started without ORIGINALS_ON (switch off: the line stays text, nothing reaches the bridge).
// SHOTS=<dir> saves phone shots. ANDROID=1 uses the Wizard Android app's user agent (real URL to the download manager).
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), crypto = require('node:crypto'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const OFF = process.env.OFF === '1', ANDROID = process.env.ANDROID === '1', width = +(process.env.WIDTH || 412), phone = width < 600;
const sleep = ms => new Promise(r => setTimeout(r, ms));
const bridge = () => JSON.parse(fs.readFileSync(path.join(dir, 'bridge.json')));
const NAME = 'Bitcoin Bold Case — X long cut (noir gold).mp4';

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({viewport: {width, height: 860}, isMobile: phone, hasTouch: phone, colorScheme: 'dark', acceptDownloads: true,
    ...(ANDROID ? {userAgent: 'Mozilla/5.0 (Linux; Android 14) WizardOS-Android/0.9.2'} : {})});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const file = path.join(process.env.SHELL_DIR || '', 'core', path.basename(new URL(r.request().url()).pathname));
    return r.fulfill({status: 200, contentType: file.endsWith('.css') ? 'text/css' : 'text/javascript', body: fs.existsSync(file) ? fs.readFileSync(file) : ''});
  });
  const page = await ctx.newPage(), errors = [], downloads = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('download', d => downloads.push(d));
  const tag = ANDROID ? '-android' : '';
  const shot = async name => { if (process.env.SHOTS) await page.screenshot({path: path.join(process.env.SHOTS, name + '-' + width + tag + '.png')}); };
  await page.goto(st.origin + '/');
  await page.locator('.u-person', {hasText: 'Alice Example'}).first().click();
  await page.locator('.u-row', {hasText: 'Did it come through?'}).waitFor({timeout: 15000});
  await page.locator('.u-row', {hasText: 'Did it come through?'}).scrollIntoViewIfNeeded();
  await sleep(500);
  if (OFF) {
    await page.locator('.u-row', {hasText: 'Too large file Bitcoin Bold Case'}).waitFor();
    assert.equal(await page.locator('.u-file').count(), 0, 'switch off: no file bubble');
    await shot('originals-off');
    const r = await ctx.request.get(st.origin + '/api/unified/media/%24big');
    assert.equal(r.status(), 404, 'switch off: the line has no media');
    assert.deepEqual(bridge(), [], 'switch off: nothing asks the bridge');
    assert.deepEqual(errors, []);
    console.log('PASS issue 525 (switch off): the line stays text, nothing reaches Telegram');
    return browser.close();
  }
  assert.equal(await page.locator('.u-row', {hasText: 'Too large file'}).count(), 0, 'no "Too large file" text left in the chat');
  const file = page.locator('.u-file', {hasText: NAME});
  await file.waitFor();
  const label = await file.locator('.u-file-size').innerText();
  console.log('bubble:', await file.locator('.u-file-name').innerText(), '·', label);
  await shot('originals-on');
  // 1. Tap: it downloads with progress and the bytes are the file Telegram holds.
  const started = Date.now();
  await file.click();
  let progress = '';
  for (let i = 0; i < 100 && !/%/.test(progress); i++) { await sleep(50); progress = await file.locator('.u-file-size').innerText(); }
  console.log('while downloading:', progress, 'after', Date.now() - started, 'ms');
  if (!ANDROID) assert.match(progress, /^Downloading \d+% · .+ of .+$/, 'download shows its progress');
  await shot('originals-downloading');
  const done = ANDROID ? /^Saving to Downloads$/ : /^Downloaded$/;
  await page.waitForFunction(re => [...document.querySelectorAll('.u-file .u-file-size')].some(e => new RegExp(re).test(e.textContent)), done.source, {timeout: 120000});
  console.log('downloaded in', Date.now() - started, 'ms');
  await shot('originals-done');
  for (let i = 0; i < 100 && !downloads.length; i++) await sleep(100);
  assert.equal(downloads.length, 1, 'saved once');
  if (ANDROID) {
    assert.match(downloads[0].url(), /\/api\/unified\/media\/%24big$/, 'Android hands the real address to its download manager');
  } else {
    assert.match(downloads[0].url(), /^blob:/);
  }
  assert.equal(downloads[0].suggestedFilename(), NAME, 'saved under its own name');
  const saved = await downloads[0].path();
  const hash = crypto.createHash('sha256').update(fs.readFileSync(saved)).digest('hex');
  assert.equal(fs.statSync(saved).size, st.size, 'whole file');
  assert.equal(hash, st.sha256, 'SHA-256 matches the original');
  console.log('saved', fs.statSync(saved).size, 'bytes, sha256', hash.slice(0, 16) + '…');
  const asked = bridge().filter(c => c.query.event_id?.[0] === '$big');
  assert.ok(asked.length >= 1 && asked.every(c => c.query.room_id[0] === '!alice:messenger.internal' && c.auth === 'Bearer stage-provisioning-token'));
  // 2. A file Telegram no longer has says so.
  const gone = page.locator('.u-file', {hasText: 'old-trip.zip'});
  await gone.click();
  await page.locator('.u-toast', {hasText: 'Telegram no longer has this file'}).waitFor({timeout: 10000});
  await shot('originals-gone');
  // 3. Nothing kept on the box.
  const cache = path.join(st.data, 'media-cache');
  assert.ok(!fs.existsSync(cache) || fs.readdirSync(cache).length === 0, 'no copy in the media cache');
  assert.deepEqual(errors, []);
  console.log('PASS issue 525 (switch on' + (ANDROID ? ', Android app' : '') + '): file bubble, progress, SHA-256 match, plain "no longer has" answer, nothing kept');
  await browser.close();
})().catch(e => { console.error('FAIL', e); process.exit(1); });
