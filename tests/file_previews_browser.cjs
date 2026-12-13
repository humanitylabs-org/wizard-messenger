// Issue 769 (switch file-previews): a file bubble shows a small picture of what it is, the first page of a PDF or the
// picture itself for an image sent as a file, above its name and size. Real box: tests/file_previews_stage.py (real
// ViewServer + UnifiedInbox, real ingest, pdftoppm in the image). At phone size (412 px):
//  - switch off: every file bubble is the paperclip card and no thumbnail is asked for;
//  - switch flipped on through api/view/switches (as the Tracker's Try it does): the PDF bubble shows its first page
//    (a JPEG drawn by the box), the image file shows its picture, a zip stays the paperclip; name and size stay;
//  - tapping the PDF still opens it (the file itself is fetched, as before).
// AGENT_STAGE_DIR=<dir> python3 tests/file_previews_stage.py <port>   then
// AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web node tests/file_previews_browser.cjs [outdir]
// SHOTS_ONLY=off|on: just the shot for that state (Before/After pictures).
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR || 'file-previews-stage';
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const out = path.resolve(process.argv[2] || 'file-previews-shots'); fs.mkdirSync(out, {recursive: true});
const WEB = process.env.WIZARD_WEB_DIR;
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({viewport: {width: 412, height: 860}, deviceScaleFactor: 2, isMobile: true, hasTouch: true, colorScheme: 'dark'});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const u = new URL(r.request().url());
    const f = WEB && path.join(WEB, u.pathname.replace(/^\/wizard-os-home\//, ''));
    if (!f || !fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
    return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
  });
  const page = await ctx.newPage(), errors = [], media = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('response', r => { if (r.url().includes('/api/unified/media/')) media.push({url: r.url(), status: r.status(), type: r.headers()['content-type']}); });
  const shot = name => page.screenshot({path: path.join(out, name + '.png')});
  const switchTo = on => page.evaluate(async on => {
    const s = await (await fetch('api/view/session', {credentials: 'same-origin'})).json();
    const r = await fetch('api/view/switches', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json', 'X-Wizard-Switch': '1', 'X-Messenger-CSRF': s.result?.csrf_token || ''}, body: JSON.stringify({id: 'file-previews', on})});
    return r.status;
  }, on);
  const openChat = async () => {
    await page.goto(st.origin + '/');
    // A reload can come back in the chat that was open; otherwise open it from the list.
    const row = page.locator('.u-person', {hasText: 'Ana Souza'}).first(), file = page.locator('.u-file').first();
    await row.or(file).first().waitFor({timeout: 20000});
    if (!(await file.isVisible())) await row.tap();
    await page.locator('.u-file', {hasText: 'Invoice-769.pdf'}).waitFor({timeout: 10000});
    await page.waitForTimeout(600);
  };
  const files = () => page.$$eval('.u-file', els => els.map(a => {
    const img = a.querySelector('img.u-file-preview'), r = a.getBoundingClientRect();
    return {name: a.querySelector('.u-file-name')?.textContent, size: a.querySelector('.u-file-size')?.textContent, clip: !!a.querySelector('.u-file-icon'),
      preview: img ? {w: img.naturalWidth, h: img.naturalHeight, shown: Math.round(img.getBoundingClientRect().width) + 'x' + Math.round(img.getBoundingClientRect().height)} : null, width: Math.round(r.width)};
  }));
  const only = process.env.SHOTS_ONLY;

  // Switch off: nothing changes.
  if (!only || only === 'off') {
    assert.equal(await (async () => { await page.goto(st.origin + '/'); return switchTo(false); })(), 200);
    await openChat();
    const off = await files();
    await shot('before-switch-off');
    if (!only) {
      assert.equal(off.length, 3);
      assert.ok(off.every(f => f.clip && !f.preview), 'switch off: paperclip cards only ' + JSON.stringify(off));
      assert.equal(media.filter(m => m.url.includes('kind=thumb')).length, 0, 'switch off: no thumbnail asked for');
      console.log('off', JSON.stringify(off));
    }
  }
  if (only === 'off') { await browser.close(); return; }

  // Switch on (as the Tracker's Try it does): the box draws previews.
  assert.equal(await switchTo(true), 200);
  media.length = 0;
  const t0 = Date.now();
  await openChat();
  await page.waitForFunction(() => [...document.querySelectorAll('img.u-file-preview')].every(i => i.complete), null, {timeout: 30000});
  const ms = Date.now() - t0;
  await page.waitForTimeout(300);
  const on = await files();
  await shot('after-switch-on');
  if (only === 'on') { await browser.close(); return; }
  console.log('on', JSON.stringify(on), 'previews ready in', ms, 'ms');
  const pdf = on.find(f => f.name === 'Invoice-769.pdf'), png = on.find(f => f.name === 'floor-plan.png'), zip = on.find(f => f.name === 'photos.zip');
  assert.ok(pdf.preview && pdf.preview.w > 100 && pdf.preview.h > pdf.preview.w, 'PDF shows its first page (portrait) ' + JSON.stringify(pdf));
  assert.ok(png.preview && png.preview.w > 100, 'image file shows its picture ' + JSON.stringify(png));
  assert.ok(!zip.preview && zip.clip, 'a zip keeps the paperclip ' + JSON.stringify(zip));
  assert.ok(pdf.size && pdf.name && png.size, 'name and size stay');
  assert.ok(on.every(f => f.width <= 412 - 40), 'fits the phone bubble');
  const thumbs = media.filter(m => m.url.includes('kind=thumb'));
  assert.ok(thumbs.some(m => m.status === 200 && m.type === 'image/jpeg'), 'box drew the PDF as a JPEG ' + JSON.stringify(thumbs));
  // The first page is the invoice's (blue header band at the top), not page 2 (all red).
  const top = await page.locator('.u-file', {hasText: 'Invoice-769.pdf'}).locator('img').evaluate(img => {
    const c = document.createElement('canvas'); c.width = img.naturalWidth; c.height = img.naturalHeight;
    const g = c.getContext('2d'); g.drawImage(img, 0, 0); return [...g.getImageData(Math.round(img.naturalWidth / 2), Math.round(img.naturalHeight * 0.12), 1, 1).data];
  });
  assert.ok(top[2] > 150 && top[0] < 100, 'page 1 header colour ' + top);
  // Tap still opens the file (the full PDF is fetched as before).
  media.length = 0;
  await page.locator('.u-file', {hasText: 'Invoice-769.pdf'}).tap();
  await page.waitForTimeout(1500);
  assert.ok(media.some(m => !m.url.includes('kind=') && m.status === 200), 'tap opens the file ' + JSON.stringify(media));
  // Off again: back to the paperclip at once.
  assert.equal(await switchTo(false), 200);
  await openChat();
  assert.ok((await files()).every(f => !f.preview), 'switched off again: paperclips');
  assert.deepEqual(errors, []);
  console.log('PASS file previews');
  await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
