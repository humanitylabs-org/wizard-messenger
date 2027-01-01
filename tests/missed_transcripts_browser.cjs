#!/usr/bin/env node
// Issue 986: voice notes a box could not transcribe yet, and what the hold menu's preview says about each.
// MISSED=1 STAGE_DIR=<dir> python tests/auto_transcripts_stage.py <port>   (a fresh stage for every run)
// PLAYWRIGHT_MODULE=... STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux web> node tests/missed_transcripts_browser.cjs [shots dir]
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.STAGE_DIR || process.exit(2), WEB = process.env.WIZARD_WEB_DIR || process.exit(2);
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const out = path.resolve(process.argv[2] || dir); fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};
const sleep = ms => new Promise(r => setTimeout(r, ms));
let asked = 0;
const ctl = async (what, q = {}) => {
  const f = path.join(dir, 'ctl', String(++asked).padStart(6, '0'));
  fs.writeFileSync(f + '.tmp', JSON.stringify({do: what, ...q})); fs.renameSync(f + '.tmp', f + '.json');
  while (!fs.existsSync(f + '.out')) await sleep(20);
  return JSON.parse(fs.readFileSync(f + '.out'));
};
const until = async (id, ok, ms) => {
  for (const t = Date.now(); Date.now() - t < ms; await sleep(150)) if (ok(await ctl('message', {id}))) return (Date.now() - t) / 1000;
  throw new Error(id + ' never got there: ' + JSON.stringify(await ctl('message', {id})));
};

(async () => {
  const browser = await chromium.launch({executablePath: process.env.CHROME_PATH || undefined});
  try {
    const errors = [];
    const open = async (width, height) => {
      const phone = width < 640;
      const ctx = await browser.newContext({viewport: {width, height}, colorScheme: 'dark', ...(phone ? {isMobile: true, hasTouch: true} : {})});
      await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
      await ctx.route('**/wizard-os-home/**', r => {
        const f = path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
        return fs.existsSync(f) ? r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)}) : r.fulfill({status: 404, body: ''});
      });
      await ctx.addInitScript(() => {
        const voice = {transcribe: async () => { await new Promise(r => setTimeout(r, 400)); return {text: 'the tapped retry worked'}; }};
        let app;
        Object.defineProperty(window, 'WizardApp', {configurable: true, get: () => app, set: v => { app = Object.create(v); Object.defineProperty(app, 'voice', {value: voice}); }});
      });
      const page = await ctx.newPage(); page.on('pageerror', e => errors.push(e.message));
      await page.goto(st.origin + '/'); await page.locator('.u-person', {hasText: 'Noa'}).first().waitFor({timeout: 20000}); await sleep(1500);
      return {ctx, page, phone};
    };
    const peek = async (page, who) => {
      const row = page.locator('.u-person', {hasText: who}).first(), box = await row.boundingBox();
      await row.evaluate((e, [x, y]) => e.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true, clientX: x, clientY: y})), [box.x + 60, box.y + 20]);
      await page.locator('.u-peek').waitFor(); await sleep(400);
    };
    const note = (page, id) => page.locator('.u-peek [data-id="$' + id + '"]');
    const words = (page, id) => note(page, id).locator('.u-transcript:not([hidden])');

    // Nobody answers at the Agent Service's address. Nothing is given up, and the preview still offers the button.
    await ctl('arrive', {chat: 'whatsapp', id: 'during'});
    await sleep(6000);
    for (const id of ['burned', 'missed', 'during']) assert.equal((await ctl('message', {id})).transcript_state, null, id + ' is not given up');
    const {ctx, page} = await open(412, 844);
    await peek(page, 'Noa');
    await note(page, 'missed').getByText('Transcribe', {exact: true}).waitFor();
    await page.screenshot({path: path.join(out, 'preview-unreachable.png')});

    // It answers again: every missed note fills in, here while the card is open.
    await ctl('reach', {off: 0});
    for (const id of ['during', 'missed', 'burned']) console.log(id, 'transcribed', await until(id, m => m.transcript, 40000), 's later');
    for (const id of ['during', 'missed', 'burned']) await words(page, id).waitFor({state: 'attached', timeout: 10000});
    await page.screenshot({path: path.join(out, 'preview-caught-up.png')});
    await page.keyboard.press('Escape'); await ctx.close();

    for (const [name, width, height] of [['phone', 412, 844], ['wide', 1440, 900], ['narrow', 900, 800]]) {
      const {ctx, page, phone} = await open(width, height);
      const press = async l => { const b = await l.boundingBox(); await (phone ? page.touchscreen.tap(b.x + 20, b.y + b.height / 2) : page.mouse.click(b.x + 20, b.y + b.height / 2)); };
      // Running, then failed for real, then a tap on Retry inside the card, which stays open.
      await ctl('speech', {down: 1, wait: 0}); await ctl('arrive', {chat: 'whatsapp', id: 'bad-' + name}); await sleep(600);
      await peek(page, 'Noa');
      const bad = note(page, 'bad-' + name);
      await bad.getByText('Transcribing…', {exact: true}).waitFor();
      await bad.getByText('Could not transcribe', {exact: true}).waitFor({timeout: 20000});
      const retry = bad.locator('.u-transcribe'); assert.equal(await retry.innerText(), 'Retry transcription');
      await sleep(300); await page.screenshot({path: path.join(out, name + '-preview-retry.png')});
      await press(retry); await bad.getByText('Transcribing…', {exact: true}).waitFor();
      await words(page, 'bad-' + name).waitFor(); await sleep(300);
      assert.equal(await words(page, 'bad-' + name).innerText(), 'the tapped retry worked');
      assert.ok(await bad.evaluate(e => e.getBoundingClientRect().bottom <= e.closest('.u-peek-msgs').getBoundingClientRect().bottom + 1), 'the words are in view');
      await page.screenshot({path: path.join(out, name + '-preview-retried.png')});
      // A tap anywhere else in the card still opens the chat.
      const at = await bad.boundingBox(); await (phone ? page.touchscreen.tap(at.x + 30, at.y + 12) : page.mouse.click(at.x + 30, at.y + 12));
      await page.locator('.u-peek').waitFor({state: 'detached'}); await page.locator('.u-thread-body [data-id="$bad-' + name + '"]').waitFor();
      await ctl('speech', {down: 0, wait: 1});
      if (phone) {
        // A note older than three days: the preview asks for it, as an open chat does; the song beside it keeps still.
        await page.getByRole('button', {name: 'Back'}).first().tap(); await sleep(500);
        assert.equal((await ctl('message', {id: 'o1'})).transcript, null);
        await peek(page, 'Ben'); await note(page, 'o1').getByText('Transcribing…', {exact: true}).waitFor();
        await words(page, 'o1').waitFor({timeout: 10000});
        assert.equal(await note(page, 'song').locator('.u-transcribe').count(), 0);
      }
      await ctx.close();
    }
    assert.deepEqual(errors, [], 'page errors');
    console.log('ALL PASS missed_transcripts_browser');
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
