// Issue 847: voice notes in a Wizard-to-Wizard (Marmot) chat, on the real page served by the real ViewServer
// (tests/wizard_voice_stage.py, synthetic chat 'Ana Wizard', stand-in engine). Wizard's shared recorder
// (WizardApp.capture) is stubbed with a synthetic 2 s Ogg Opus take; everything else is production code.
// Checks at phone 390x844, desktop 1440x900 and narrow desktop 900x800:
//  - the composer shows the mic in the Wizard chat;
//  - record + Send voice message goes out through the engine as voice-message.ogg (audio/ogg) and the sent row is a
//    voice note (m.audio, voice, with its length), drawn as the compact player, not a file card;
//  - Ana's incoming voice note (voice-message.ogg in imeta) is drawn as the voice player and plays (media 200 audio/ogg).
// AGENT_STAGE_DIR=<dir> python tests/wizard_voice_stage.py <port> &  then  node tests/wizard_voice_browser.cjs [outdir]
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR || process.exit(2);
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const out = path.resolve(process.argv[2] || dir); fs.mkdirSync(out, {recursive: true});
const take = fs.readFileSync(process.env.VOICE_TAKE || path.join(dir, 'incoming.ogg')).toString('base64');
const SIZES = {phone: {width: 390, height: 844}, wide: {width: 1440, height: 900}, narrow: {width: 900, height: 800}};
const mustFix = process.env.EXPECT !== 'old';
const WEB = process.env.WIZARD_WEB_DIR || process.exit(2);  // a wizard-ux checkout's web/ (serves /wizard-os-home/)
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};

async function run(browser, name, viewport) {
  const phone = viewport.width < 640;
  const ctx = await browser.newContext({viewport, deviceScaleFactor: 1, colorScheme: 'dark', ...(phone ? {isMobile: true, hasTouch: true} : {})});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const f = path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
    if (!fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
    return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
  });
  await ctx.addInitScript(b64 => {
    const bytes = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
    let active = null, kept = [];
    window.__voice = {start: 0, stop: 0};
    const session = id => ({id, onLevel: () => () => {}, getInfo: () => ({startedAt: Date.now() - 2000}),
      cancel: async () => { active = null; },
      stop: async () => { __voice.stop++; active = null; return {id, durationMs: 3000, blob: new Blob([bytes], {type: 'audio/ogg'})}; }});
    const capture = {current: () => active, attach: () => new Promise(() => {}), settle: async () => kept, pending: async () => kept,
      ack: async id => { kept = kept.filter(t => t.id !== id); },
      start: async opts => { __voice.start++; active = {id: 'take-847', appId: 'messenger', active: true, recording: true, phase: 'recording', meta: opts.meta}; return session(active.id); }};
    // The shell's frozen WizardApp (wizard-ux app-client.js) with only its recorder swapped for the synthetic take.
    let app;
    Object.defineProperty(window, 'WizardApp', {configurable: true, get: () => app,
      set: v => { app = Object.create(v); Object.defineProperty(app, 'capture', {value: capture}); }});
  }, take);
  const page = await ctx.newPage(), errors = [], media = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('response', r => { if (r.url().includes('/api/unified/media/')) media.push({url: r.url(), status: r.status(), type: r.headers()['content-type']}); });
  await page.goto(st.origin + '/');
  const row = page.locator('.u-person', {hasText: 'Ana Wizard'}).first(); await row.waitFor({timeout: 20000});
  if (phone) await row.tap(); else await row.click();
  await page.locator('.u-thread-body .u-row').first().waitFor();
  await page.waitForTimeout(800);
  const incoming = page.locator('.u-row.incoming .u-voice');
  const r = {name, mic: await page.locator('.u-mic').isVisible(), incomingVoice: await incoming.count(),
    fileCards: await page.locator('.u-thread-body .u-file').count()};
  await page.screenshot({path: path.join(out, name + '-open.png')});
  if (!mustFix) return {...r, errors};
  assert.ok(r.mic, name + ': mic shown in the Wizard chat');
  assert.equal(r.incomingVoice, 1, name + ': incoming voice note is the voice player');
  assert.equal(r.fileCards, 0, name + ': no file card');
  await incoming.locator('.u-vplay').click();
  await page.waitForFunction(() => document.querySelector('.u-voice.playing, .u-voice[data-state=playing], .u-vplay[aria-label^="Pause"]'), null, {timeout: 8000}).catch(() => {});
  const played = media.find(m => m.url.includes(encodeURIComponent(st.incoming)) || m.url.includes(st.incoming));
  assert.ok(played && played.status === 200 && /audio\/ogg/.test(played.type), name + ': incoming note served as audio/ogg ' + JSON.stringify(media));
  const before = await page.locator('.u-row.outgoing .u-voice').count();
  await page.locator('.u-mic').click();
  await page.getByRole('button', {name: 'Send voice message'}).click({timeout: 8000});
  await page.waitForFunction(n => document.querySelectorAll('.u-row.outgoing .u-voice').length > n && !document.querySelector('.u-message.outgoing.pending, .u-message.outgoing.failed'), before, {timeout: 20000});
  await page.waitForTimeout(1500);
  const failed = await page.locator('.u-message.outgoing.failed').count();
  assert.equal(failed, 0, name + ': sent without Retry');
  const thread = await page.evaluate(async id => (await (await fetch('api/unified/people/' + id + '?limit=60', {credentials: 'same-origin'})).json()), st.ana);
  const msgs = (thread.result || thread).messages || [];
  const mine = msgs.filter(m => m.outgoing && m.msgtype === 'm.audio');
  assert.ok(mine.length >= 1 && mine.every(m => m.media?.voice && m.media?.duration >= 2500), name + ': sent row is a voice note ' + JSON.stringify(mine.map(m => m.media)));
  const theirs = msgs.find(m => m.id === st.incoming);
  assert.ok(theirs && theirs.msgtype === 'm.audio' && theirs.media?.voice, name + ': incoming row is a voice note ' + JSON.stringify(theirs));
  await page.screenshot({path: path.join(out, name + '-sent.png')});
  assert.deepEqual(errors, [], name + ' page errors');
  return {...r, sentVoice: mine.length, incomingDuration: theirs.media.duration};
}

(async () => {
  const browser = await chromium.launch({headless: true});
  try {
    for (const [name, vp] of Object.entries(SIZES)) console.log(JSON.stringify(await run(browser, name, vp)));
    if (mustFix) {
      const sent = JSON.parse(fs.readFileSync(path.join(dir, 'sent.json')));
      assert.ok(sent.length >= 3 && sent.every(s => s.name === 'voice-message.ogg' && s.mime === 'audio/ogg'), 'engine got voice-message.ogg ' + JSON.stringify(sent));
      console.log('ALL PASS wizard_voice_browser');
    }
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
