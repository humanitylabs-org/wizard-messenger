// Wizard-os issue 1769: 8 photos sent to a WhatsApp chat all reach WhatsApp, and the album never shows as sent while
// photos of it were refused: "Not delivered · 2 of 8 photos" with Retry, which sends only those photos again.
// Usage: AGENT_STAGE_DIR=<dir> python tests/album_delivery_stage.py <port> &   (venv python, PYTHONPATH=.:tests)
//        AGENT_STAGE_DIR=<dir> SHELL_DIR=<wizard-ux>/web node tests/album_delivery_browser.cjs
// WIDTH=1440 (or 900) for the desktop window; SHOTS=<dir> saves shots. BEFORE=1 only reports what it saw (for the
// code before the fix: an old checkout's stage and STATIC_DIR=<old static>).
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const BEFORE = process.env.BEFORE === '1', width = +(process.env.WIDTH || 412), phone = width < 600;
const sleep = ms => new Promise(r => setTimeout(r, ms));
const answer = a => fs.writeFileSync(path.join(dir, 'answer.txt'), a);
const sends = () => JSON.parse(fs.readFileSync(path.join(dir, 'sent.json'))).mx.filter(c => c[1] === 'PUT' && c[0].includes('/send/'));
const reached = () => JSON.parse(fs.readFileSync(path.join(dir, 'whatsapp.json')));

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({viewport: {width, height: phone ? 860 : 900}, isMobile: phone, hasTouch: phone, colorScheme: 'dark'});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  if (process.env.STATIC_DIR) await ctx.route(/\/(unified\.js|unified\.css|app\.js)(\?|$)/, route => {
    const file = path.basename(new URL(route.request().url()).pathname);
    return route.fulfill({status: 200, contentType: file.endsWith('.js') ? 'text/javascript' : 'text/css', body: fs.readFileSync(path.join(process.env.STATIC_DIR, file))});
  });
  await ctx.route('**/wizard-os-home/**', r => {
    const file = path.join(process.env.SHELL_DIR || '', 'core', path.basename(new URL(r.request().url()).pathname));
    return r.fulfill({status: 200, contentType: file.endsWith('.css') ? 'text/css' : 'text/javascript', body: fs.existsSync(file) ? fs.readFileSync(file) : ''});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const shot = async name => { if (process.env.SHOTS) await page.screenshot({path: path.join(process.env.SHOTS, name + '-' + width + '.png')}); };
  const album = () => page.locator('.u-row', {has: page.locator('.u-message.outgoing .u-album')}).last();
  await page.goto(st.origin + '/');
  await page.locator('.u-person', {hasText: 'Ana Costa'}).first().click(); await sleep(900);

  async function sendPhotos(caption) {
    const shots = await page.evaluate(async () => Promise.all(['#c33', '#3c3', '#33c', '#cc3', '#3cc', '#c3c', '#888', '#f80'].map(async c => {
      const cv = document.createElement('canvas'); cv.width = 64; cv.height = 48; const x = cv.getContext('2d'); x.fillStyle = c; x.fillRect(0, 0, 64, 48);
      const b = await new Promise(r => cv.toBlob(r, 'image/png')); return Array.from(new Uint8Array(await b.arrayBuffer()));
    })));
    await page.locator('.u-compose-row input[type=file]').setInputFiles(shots.map((bytes, i) => ({name: 'trip' + i + '.png', mimeType: 'image/png', buffer: Buffer.from(bytes)})));
    await page.locator('.u-attach-strip .ch-att').nth(7).waitFor({timeout: 15000});
    await page.getByRole('textbox', {name: 'Message'}).fill(caption);
    await page.getByRole('button', {name: 'Send', exact: true}).last().click();
  }
  const state = async () => ({icon: (await album().locator('.u-status-ic').textContent()).trim(), retry: await album().locator('.u-retry').allTextContents(),
    tiles: await album().locator('.u-album .u-media').count()});

  // 1. Eight photos, WhatsApp takes them all: every photo reaches WhatsApp, the album shows sent once.
  answer('ok');
  await sendPhotos('Our trip');
  for (let i = 0; i < 40 && reached().length < (BEFORE ? 1 : 8); i++) await sleep(250);
  await sleep(2500);
  const first = {matrix: sends().length, whatsapp: reached().length, ...(await state())};
  console.log('8 photos, WhatsApp takes each one:', JSON.stringify(first));
  await shot(BEFORE ? 'before-sent' : 'after-sent');
  if (BEFORE) { await browser.close(); return; }
  assert.equal(first.whatsapp, 8, 'all 8 photos reached WhatsApp');
  assert.equal(first.tiles, 8, 'still one album of 8 in Messages');
  assert.equal(first.icon, '✓');
  assert.deepEqual(first.retry, []);

  // 2. WhatsApp refuses photos 3 and 6: the album says so, never plain sent.
  answer('fail:3,6');
  const before = reached().length;
  await sendPhotos('Second batch');
  for (let i = 0; i < 40 && reached().length < before + 8; i++) await sleep(250);
  await sleep(2500);
  const refused = await state();
  console.log('WhatsApp refuses photos 3 and 6:', JSON.stringify(refused));
  await shot('after-refused');
  assert.equal(refused.icon, '!');
  assert.deepEqual(refused.retry, ['Not delivered · 2 of 8 photos · WhatsApp did not accept it · Retry']);

  // 3. Retry sends only the two refused photos again; WhatsApp takes them now.
  answer('ok');
  const n = sends().length;
  await album().locator('.u-retry').click();
  await sleep(3500);
  assert.equal(sends().length, n + 2, 'Retry sent the two refused photos, nothing else');
  assert.equal(await page.locator('.u-retry').count(), 0, 'nothing left Not delivered');
  await shot('after-retry');
  assert.deepEqual(errors, []);
  console.log('ok: 8 of 8 reach WhatsApp, one album; refused photos show Not delivered with Retry; Retry sends only those');
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
