// Issue 977: voice notes transcribe themselves, on the real page served by the real ViewServer (tests/auto_transcripts_stage.py).
// Phone 390x844, wide desktop 1440x900 and narrow desktop 900x800. The shell's own Transcribe (the Retry button) is a stub.
// STAGE_DIR=<dir> python tests/auto_transcripts_stage.py <port> &  then
// STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web PLAYWRIGHT_MODULE=... node tests/auto_transcripts_browser.cjs [outdir]
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.STAGE_DIR || process.exit(2), WEB = process.env.WIZARD_WEB_DIR || process.exit(2);
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const out = path.resolve(process.argv[2] || dir); fs.mkdirSync(out, {recursive: true});
const SIZES = {phone: {width: 390, height: 844}, wide: {width: 1440, height: 900}, narrow: {width: 900, height: 800}};
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};
const sleep = ms => new Promise(r => setTimeout(r, ms));
let asked = 0;
const ctl = async (what, q = {}) => {
  const f = path.join(dir, 'ctl', String(++asked).padStart(6, '0'));
  fs.writeFileSync(f + '.tmp', JSON.stringify({do: what, ...q})); fs.renameSync(f + '.tmp', f + '.json');
  while (!fs.existsSync(f + '.out')) await sleep(20);
  return JSON.parse(fs.readFileSync(f + '.out'));
};
const until = async (id, ok, ms = 30000) => {
  for (const t = Date.now(); Date.now() - t < ms; await sleep(150)) { const m = await ctl('message', {id}); if (ok(m)) return {...m, took: (Date.now() - t) / 1000}; }
  throw new Error(id + ' never got there: ' + JSON.stringify(await ctl('message', {id})));
};

async function run(browser, name, viewport) {
  const phone = viewport.width < 640, id = x => x + '-' + name;
  const ctx = await browser.newContext({viewport, deviceScaleFactor: 1, colorScheme: 'dark', ...(phone ? {isMobile: true, hasTouch: true} : {})});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const f = path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
    return fs.existsSync(f) ? r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)}) : r.fulfill({status: 404, body: ''});
  });
  await ctx.addInitScript(() => {
    const voice = {transcribe: async () => ({text: 'the tapped retry worked'})};
    let app;
    Object.defineProperty(window, 'WizardApp', {configurable: true, get: () => app, set: v => { app = Object.create(v); Object.defineProperty(app, 'voice', {value: voice}); }});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const row = who => page.locator('.u-person', {hasText: who}).first();
  const shot = n => page.screenshot({path: path.join(out, name + '-' + n + '.png')});
  const press = l => phone ? l.tap() : l.click();
  const list = async () => { await page.goto(st.origin + '/'); await row('Noa').waitFor({timeout: 20000}); await sleep(500); };
  const peek = async who => {
    const box = await row(who).boundingBox();
    await row(who).evaluate((e, [x, y]) => e.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true, clientX: x, clientY: y})), [box.x + 60, box.y + 20]);
    await page.locator('.u-peek').waitFor();
  };
  await list();

  // Arrives with only the list open; the words are stored before any chat is.
  await ctl('speech', {down: 0, wait: 1});
  await ctl('arrive', {chat: 'whatsapp', id: id('a')});
  const arrived = await until(id('a'), m => m.transcript);
  assert.equal(await page.locator('.u-thread-body').count() && await page.locator('.u-thread-body .u-voice-note').count(), 0, 'no chat was open');
  await peek('Noa');
  const peeked = page.locator('.u-peek [data-id="$' + id('a') + '"]');
  await peeked.locator('.u-transcript:not([hidden])').waitFor();
  assert.match(await peeked.innerText(), /hey its me so about saturday/);
  await sleep(400); await shot('peek');
  await page.keyboard.press('Escape');

  // A group's note is still running when its card opens: a quiet line, then the words, with the menu under it still.
  await ctl('speech', {down: 0, wait: 4});
  await ctl('arrive', {chat: 'signal', id: id('g')}); await sleep(900);
  await peek('Family');
  const group = page.locator('.u-peek [data-id="$' + id('g') + '"]');
  await group.getByText('Transcribing…', {exact: true}).waitFor(); await sleep(400);
  assert.equal(await page.locator('.u-peek button.u-transcribe').count(), 0, 'no button in the card');
  const menuTop = () => page.locator('.u-menu .u-act').first().evaluate(e => e.getBoundingClientRect().top);
  const before = await menuTop(); await shot('peek-running');
  await group.locator('.u-transcript:not([hidden])').waitFor({timeout: 10000}); await sleep(300);
  assert.ok(Math.abs(await menuTop() - before) < 1, 'the menu under the card stays put');
  assert.ok(await group.evaluate(e => { const c = e.closest('.u-peek-msgs').getBoundingClientRect(), r = e.getBoundingClientRect(); return r.bottom <= c.bottom + 1 && r.bottom > c.top; }), 'the note is still in view');
  await shot('peek-filled');
  await page.keyboard.press('Escape');

  // The open chat: words, never a button; a note the owner sent, and one that comes in while he looks.
  await press(row('Noa')); await page.locator('.u-thread-body [data-id="$' + id('a') + '"] .u-transcript:not([hidden])').waitFor();
  await ctl('arrive', {chat: 'whatsapp', id: id('mine'), mine: 1});
  const mine = page.locator('.u-thread-body [data-id="$' + id('mine') + '"]');
  await mine.getByText('Transcribing…', {exact: true}).waitFor(); await shot('chat-running');
  await mine.locator('.u-transcript:not([hidden])').waitFor({timeout: 10000});
  assert.equal(await page.locator('.u-thread-body [data-id="$' + id('a') + '"] .u-transcribe, .u-thread-body [data-id="$' + id('mine') + '"] .u-transcribe').count(), 0, 'no Transcribe link');
  await sleep(300); await shot('chat');

  // The speech service is down: two tries, then the button; a tap works.
  await ctl('speech', {down: 1});
  const tries = (await ctl('speech', {down: 1})).heard.length;
  await ctl('arrive', {chat: 'whatsapp', id: id('down')});
  await until(id('down'), m => m.transcript_state === 'failed'); await sleep(3000);
  assert.equal((await ctl('speech', {down: 0, wait: 1})).heard.length - tries, 2, 'one try and one retry');
  const down = page.locator('.u-thread-body [data-id="$' + id('down') + '"]'), retry = down.getByRole('button', {name: 'Retry transcription'});
  await retry.waitFor(); await down.getByText('Could not transcribe', {exact: true}).waitFor(); await shot('failed');
  await press(retry); await down.getByText('the tapped retry worked').waitFor();
  assert.equal((await ctl('message', {id: id('down')})).transcript_state, null);

  // An old note is transcribed once its chat is opened, and only then; a song keeps today's button.
  if (phone) assert.deepEqual(await ctl('message', {id: 'o1'}), {transcript: null, transcript_state: null, transcript_error: null});
  if (phone) await page.getByRole('button', {name: 'Back'}).first().tap();
  await press(row('Ben'));
  await page.locator('.u-thread-body [data-id="$o1"] .u-transcript:not([hidden])').waitFor({timeout: 10000});
  await page.locator('.u-thread-body [data-id="$song"]').getByRole('button', {name: 'Transcribe'}).waitFor();
  await shot('old');

  // Nine minutes of audio never hold up the next note.
  await ctl('arrive', {chat: 'whatsapp', id: id('long'), ms: 540000}); await sleep(1500);
  await ctl('arrive', {chat: 'signal', id: id('quick')});
  const quick = await until(id('quick'), m => m.transcript);
  assert.equal((await ctl('message', {id: id('long')})).transcript, null, 'the short one came first');
  await until(id('long'), m => m.transcript);
  assert.deepEqual(errors, [], name + ' page errors');
  await ctx.close();
  return {name, arrived: arrived.took, quick: quick.took};
}

(async () => {
  const browser = await chromium.launch({executablePath: process.env.CHROME_PATH || undefined});
  try { for (const [name, vp] of Object.entries(SIZES)) console.log(JSON.stringify(await run(browser, name, vp))); console.log('ALL PASS auto_transcripts_browser'); }
  finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
