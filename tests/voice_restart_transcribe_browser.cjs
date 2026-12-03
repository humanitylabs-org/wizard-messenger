// Issue 567 (bug, no switch): Transcribe or Play on a voice note while Messenger restarts for an update. The note's
// fetch answers 502/503/504 (or the connection drops) only while the app is down, so the view waits the restart out
// (up to about a minute) and then transcribes; if Messenger stays away it says so in plain words, never "media 502".
// A real answer from the box (413 with its own sentence) is shown as the box wrote it, at once.
// Synthetic API only, no container and no shell:
//   PLAYWRIGHT_MODULE=... node tests/voice_restart_transcribe_browser.cjs [outdir]
//   BEFORE=1 STATIC_DIR=<main>/static ... shows the old behaviour (expected to fail).
//   QUICK=1 skips the minute-long "Messenger stays down" case. FFMPEG=<ffmpeg> (default ffmpeg) makes the note for Play.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'voice-restart-shots');
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const now = Date.now(), min = 60e3;
const PERSON = {id: 'amy', display_name: 'Amy', avatar: null, identities: [{id: 'amy-i', network: 'line', kind: 'person', label: 'Amy'}], labels: [], unread: 0, muted: false, low_priority: false, last: {text: 'Voice message', timestamp: now - min, outgoing: false}, language: '', peer_read_ts: 0};
const voice = (id, n) => ({id, identity_id: 'amy-i', network: 'line', sender: 'Amy', outgoing: false, original: '', msgtype: 'm.audio', media: {voice: true, duration: 9000, mime: 'audio/ogg'}, transcript: null, timestamp: now - (5 - n) * min, timeline_order: n, reactions: []});
const {execFileSync} = require('node:child_process'), os = require('node:os');
const PHONE_UA = 'Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36';
const noteFile = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'voice-restart-')), 'note.ogg');
execFileSync(process.env.FFMPEG || 'ffmpeg', ['-loglevel', 'error', '-y', '-f', 'lavfi', '-i', 'sine=frequency=300:d=4', '-c:a', 'libopus', '-b:a', '32k', noteFile]);
const NOTE = fs.readFileSync(noteFile);
const GATEWAY_502 = '<html><head><title>502 Bad Gateway</title></head><body><center><h1>502 Bad Gateway</h1></center></body></html>';

// down(p, t): how the box answers path p, t ms after the chat opened (the Transcribe tap follows at once): null = normally, else a route answer.
async function run(browser, label, {down, viewport = {width: 412, height: 860}, mobile = true, expect, play = false}) {
  const ctx = await browser.newContext({viewport, deviceScaleFactor: 1, isMobile: mobile, hasTouch: mobile, colorScheme: 'dark', userAgent: PHONE_UA});
  await ctx.addInitScript(() => {
    const noop = () => {};
    window.__transcribed = 0;
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop},
      voice: {transcribe: async blob => { window.__transcribed++; return {text: 'heard ' + blob.size + ' bytes'}; }}};
    window.__toasts = [];
    const mark = () => { const r = document.documentElement; if (!r) return false; r.dataset.wzHosted = ''; return true; };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
    new MutationObserver(list => { for (const m of list) for (const n of m.addedNodes) if (n.classList?.contains('u-toast')) window.__toasts.push(n.textContent); })
      .observe(document, {childList: true, subtree: true});
  });
  const page = await ctx.newPage(), errors = [], hits = {media: 0, save: 0};
  page.on('pageerror', e => errors.push(e.message));
  let tapped = 0;
  const ownKey = '11'.repeat(32), identity = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
  await page.route('https://messenger.test/**', async route => {
    const req = route.request(), url = new URL(req.url()), p = url.pathname.slice(1);
    const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
    if (tapped && (p.startsWith('api/unified/media/') || p.includes('/transcript'))) {
      if (p.startsWith('api/unified/media/')) hits.media++; else hits.save++;
      const answer = down(p, Date.now() - tapped);
      if (answer === 'abort') return route.abort('connectionreset');
      if (answer) return route.fulfill(answer);
    }
    if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
    if (p === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: []})});
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity});
    if (p === 'api/contacts') return ok({contacts: []});
    if (p === 'api/invites') return ok({invites: []});
    if (p === 'api/dms') return ok({dms: []});
    if (p === 'api/unified/people') return ok({people: [PERSON], seq: 5});
    if (p === 'api/unified/groups') return ok({groups: [], seq: 5});
    if (p === 'api/unified/people/amy') return ok({person: PERSON, messages: [voice('$v', 1)], has_more: false, next_cursor: null, seq: 5, typing: []});
    if (p.startsWith('api/unified/media/')) return route.fulfill({status: 200, contentType: 'audio/ogg', body: play ? NOTE : Buffer.alloc(64)});
    if (p === 'api/unified/messages/%24v/transcript') return ok({id: '$v', text: JSON.parse(req.postData()).text});
    if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
    if (p.startsWith('api/')) return ok({});
    const file = path.join(root, p || 'index.html');
    if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
  });
  await page.goto('https://messenger.test/');
  // The restart starts as the chat opens, so the bubble's own early fetch of the note meets it too.
  await page.locator('.u-person', {hasText: 'Amy'}).first().waitFor({timeout: 20000});
  tapped = Date.now();
  await page.locator('.u-person', {hasText: 'Amy'}).first().click();
  const row = page.locator('[data-id="$v"]').first();
  await row.locator('.u-transcribe').waitFor({timeout: 10000});
  if (play) {
    // Play during the restart (phone: Web Audio through the same note fetch): it starts once Messenger is back.
    await row.locator('.u-vplay').click();
    await row.locator('.u-voice.playing').waitFor({timeout: 90000});
    const res = {label, took: Date.now() - tapped, hits, errorLine: await page.locator('#u-error').first().textContent().catch(() => '')};
    await page.screenshot({path: path.join(out, label + '.png')});
    console.log(JSON.stringify(res));
    expect(res);
    assert.deepEqual(errors, [], label + ' page errors');
    await ctx.close();
    return res;
  }
  await row.locator('.u-transcribe').click();
  const done = row.locator('.u-transcript:not([hidden])'), retry = row.locator('.u-transcribe', {hasText: 'Retry transcription'});
  await Promise.race([done.waitFor({timeout: 90000}), retry.waitFor({timeout: 90000})]);
  const took = Date.now() - tapped;
  await page.waitForTimeout(150);
  const res = {label, took, hits, toasts: await page.evaluate(() => window.__toasts), transcribed: await page.evaluate(() => window.__transcribed),
    transcript: await done.count() ? await done.textContent() : null, button: await row.locator('.u-transcribe').count() ? await row.locator('.u-transcribe').textContent() : null};
  await row.scrollIntoViewIfNeeded();
  await page.screenshot({path: path.join(out, label + '.png')});
  console.log(JSON.stringify(res));
  for (const t of res.toasts) assert.doesNotMatch(t, /media \d|\b50[234]\b/, label + ': never a raw status on screen');
  expect(res);
  assert.deepEqual(errors, [], label + ' page errors');
  await ctx.close();
  return res;
}

const html = status => ({status, contentType: 'text/html', body: GATEWAY_502});
const cases = [
  ['restart-502', {down: (p, t) => t < 8000 ? html(502) : null, expect: r => {
    assert.equal(r.transcript, 'heard 64 bytes', 'transcribes once Messenger is back');
    assert.deepEqual(r.toasts, [], 'nothing to read while it waits');
    assert.ok(r.hits.media >= 2, 'it asked again');
  }}],
  ['restart-dropped', {down: (p, t) => t < 5000 ? 'abort' : t < 9000 ? html(503) : null, expect: r => {
    assert.equal(r.transcript, 'heard 64 bytes', 'a dropped connection and then a 503 are waited out too');
    assert.deepEqual(r.toasts, []);
  }}],
  ['save-during-restart', {down: (p, t) => p.includes('/transcript') && t < 6000 ? html(504) : null, expect: r => {
    assert.equal(r.transcript, 'heard 64 bytes', 'saving the transcript waits out a restart');
    assert.equal(r.transcribed, 1, 'never transcribed (billed) twice');
    assert.deepEqual(r.toasts, []);
  }}],
  ['too-large', {down: p => p.startsWith('api/unified/media/') ? {status: 413, contentType: 'application/json', body: JSON.stringify({ok: false, error: {code: 'too_large', message: 'That file is too large to open here'}})} : null, expect: r => {
    assert.deepEqual(r.toasts, ['That file is too large to open here · Tap Retry transcription'], 'the box sentence, as written');
    assert.ok(r.took < 5000, 'a real answer is not retried: ' + r.took);
    assert.ok(r.hits.media <= 2, 'one ask from the bubble, one from the tap: ' + r.hits.media);
  }}],
  ['play-during-restart', {play: true, down: (p, t) => t < 8000 ? html(502) : null, expect: r => {
    assert.ok(r.took >= 7000, 'it waited for Messenger: ' + r.took);
    assert.doesNotMatch(r.errorLine || '', /Could not|media|50\d/, 'no error line');
  }}],
];
if (!process.env.QUICK) cases.push(['stays-down', {down: () => html(502), expect: r => {
  assert.deepEqual(r.toasts, ['Messenger is updating. Try again in a moment. · Tap Retry transcription'], 'plain words');
  assert.ok(r.took >= 50000 && r.took <= 75000, 'waits about a minute: ' + r.took);
  assert.equal(r.button, 'Retry transcription');
}}]);

(async () => {
  const browser = await chromium.launch({headless: true, args: ['--no-sandbox']});
  let failed = 0;
  try {
    for (const [label, o] of cases) {
      try { await run(browser, label, o); console.log('PASS', label); } catch (e) { failed++; console.log('FAIL', label, e.message); }
    }
  } finally { await browser.close(); }
  if (failed) { console.error(failed + ' case(s) failed'); process.exit(1); }
  console.log('all passed');
})().catch(e => { console.error(e); process.exit(1); });
