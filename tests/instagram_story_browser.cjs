// Issue 731: a shared or replied-to Instagram story showed a still photo, never the story video.
// Real ViewServer + real unified store with the events mautrix-meta v0.2611.0 sends (tests/instagram_story_stage.py).
// On a phone (412 px) it opens the Kay chat and checks: the video stories render as a playable video under the story tag
// ("You shared a story" / "Replied to your story" · Open on Instagram), never a file link or raw Markdown; the photo story
// stays a photo; the chat-list preview reads as a story. BEFORE=1 stages (the old bridge's still image) only take shots.
// AGENT_STAGE_DIR=<dir> python3 tests/instagram_story_stage.py <port> &  then
// SHELL_DIR=<wizard-ux>/web PLAYWRIGHT_MODULE=... node tests/instagram_story_browser.cjs [outdir]
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const out = path.resolve(process.argv[2] || dir); fs.mkdirSync(out, {recursive: true});
const WEB = process.env.SHELL_DIR;
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({viewport: {width: 412, height: 915}, deviceScaleFactor: 2, isMobile: true, hasTouch: true});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const f = WEB && path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
    if (!f || !fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
    return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(st.origin + '/');
  const kay = page.locator('.u-person', {hasText: 'Kay'}).first();
  await kay.waitFor({timeout: 30000});
  const preview = (await kay.textContent()).replace(/\s+/g, ' ');
  await page.screenshot({path: path.join(out, (st.before ? 'before' : 'after') + '-list.png')});
  await kay.click();
  await page.locator('.u-row').filter({has: page.locator('.u-story-tag')}).first().waitFor({timeout: 15000});
  await page.waitForTimeout(800);
  const rows = await page.evaluate(() => [...document.querySelectorAll('.u-row')].map(r => ({
    tag: r.querySelector('.u-story-tag')?.textContent || '', video: !!r.querySelector('.u-media video'),
    img: !!r.querySelector('.u-media img'), file: !!r.querySelector('.u-file'), text: r.textContent,
    play: r.querySelector('.u-media')?.getAttribute('aria-label') || ''})));
  const shareRow = page.locator('.u-row').filter({has: page.locator('.u-story-tag')}).first();
  await shareRow.scrollIntoViewIfNeeded();
  await page.screenshot({path: path.join(out, (st.before ? 'before' : 'after') + '-chat.png')});
  const summary = {before: st.before, preview, rows: rows.filter(r => r.tag).map(({text, ...r}) => r), errors};
  console.log(JSON.stringify(summary, null, 1));
  assert.deepEqual(errors, []);
  for (const r of rows) assert.ok(!/\]\(https?:/.test(r.text), 'no raw Markdown: ' + r.text);
  assert.match(preview, /📖 (You s|S)hared a story/);
  if (!st.before) {
    const tagged = rows.filter(r => r.tag);
    assert.equal(tagged.length, 4, 'four story messages keep their tag');
    const videos = tagged.filter(r => r.video);
    assert.equal(videos.length, 3, 'both shares and the reply are videos');
    for (const r of videos) { assert.equal(r.play, 'Play video'); assert.ok(!r.file, 'a video, not a file link'); assert.match(r.tag, /Open on Instagram/); }
    assert.ok(tagged.some(r => /You shared a story/.test(r.tag) && r.video));
    assert.ok(tagged.some(r => /Replied to your story/.test(r.tag) && r.video));
    assert.ok(tagged.some(r => /Shared a story/.test(r.tag) && r.img && !r.video), 'the photo story stays a photo');
    // The video really plays: tap it and wait for frames.
    const v = page.locator('.u-row', {hasText: 'Replied to your story'}).locator('.u-media').first();
    await v.scrollIntoViewIfNeeded(); await v.click();
    await page.waitForTimeout(1500);
    const viewer = await page.evaluate(() => [...document.querySelectorAll('video')].map(x => ({t: x.currentTime, ready: x.readyState, src: (x.currentSrc || '').slice(-40)})));
    console.log('videos after tap', JSON.stringify(viewer));
    assert.ok(viewer.some(x => x.ready >= 2), 'video data loaded');
    await page.screenshot({path: path.join(out, 'after-play.png')});
  }
  await browser.close();
  console.log('PASS');
})().catch(e => { console.error(e); process.exit(1); });
