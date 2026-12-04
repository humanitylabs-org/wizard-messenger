// Issue 620: Forward to Wizard from a message on the Android phone app showed the Send to Wizard sheet, then the whole
// app restarted. The phone app's own "page ignored taps" check (wizard-ux android TapWatch + ReachPolicy.deafPage) runs
// in the shell page and, after each tap, asks it about the taps of the last 15 s. Taps made in Messenger (an app frame)
// counted as received only while their point was still on the frame; the shell's Send to Wizard sheet then covered the
// whole screen, so the long-press, the menu tap and Forward to Wizard all read as taps the page never got, and three of
// them rebuilt the page: the restart.
// This runs Forward to Wizard the way the phone does it, container-free: Messenger's static files framed in a stand-in
// shell page built from the real wizard-ux core files (app-services, share-wizard sheet; SHELL_DIR=<wizard-ux>/web), at
// phone size with the Android app's user agent and finger taps (CDP touch), and the app's own tap check (the Java text
// block of SHELL_DIR/../android TapWatch.java) asked 1 s after every lift, like MainActivity does. For each network
// (Telegram, WhatsApp, LINE, Signal) and each kind (text, photo, album, voice, sticker, a reply) it opens the chat, taps
// the message, picks Forward to Wizard in its menu, sends from the sheet and checks: the shell got the message (words
// or files), Messenger said "Sent to Wizard", no page error, and the tap check never asked for a rebuild. It also holds a
// message (hold selects words) and sends the words with Ask Wizard, and per network tries the other Messenger actions on
// the same page: Forward to a chat, Reply, and opening a photo in Wizard's own viewer (a shell layer too).
// SHELL_DIR=<wizard-ux>/web PLAYWRIGHT_MODULE=... node tests/forward_to_wizard_phone_browser.cjs [outdir]
//   ONLY=telegram:text (or telegram:hold, telegram:more) runs one case; SHOTS=1 keeps screenshots; DEBUG=1 prints sends.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(path.join(__dirname, '../static'));
const WEB = process.env.SHELL_DIR; assert.ok(WEB, 'SHELL_DIR (wizard-ux web/) is required');
const JAVA = path.join(WEB, '..', 'android', 'app', 'src', 'main', 'java', 'ai', 'wizards', 'os');
assert.ok(fs.existsSync(path.join(JAVA, 'TapWatch.java')), 'SHELL_DIR/../android with TapWatch.java is required');
const out = path.resolve(process.argv[2] || 'forward-to-wizard-phone'); fs.mkdirSync(out, {recursive: true});
const SCRIPT = fs.readFileSync(path.join(JAVA, 'TapWatch.java'), 'utf8').split('static final String SCRIPT = """')[1].split('""";')[0].replace(/\\\\/g, '\\');
const policy = fs.readFileSync(path.join(JAVA, 'ReachPolicy.java'), 'utf8');
const num = name => Number(policy.match(new RegExp(name + ' = ([\\d_]+)L?;'))[1].replace(/_/g, ''));
const deaf = a => (a.missed >= num('DEAF_TAPS') && a.span >= num('DEAF_SPAN_MS')) || a.streak >= num('DEAD_TAPS');
const TYPES = {'.js': 'application/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.html': 'text/html; charset=utf-8', '.svg': 'image/svg+xml', '.png': 'image/png'};
const UA = 'Mozilla/5.0 (Linux; Android 15; SM-S938B Build/AP3A; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/131.0.0.0 Mobile Safari/537.36 WizardOS-Android/0.10.107';
const W = 412, H = 915, DPR = 2.625;
const PNG = fs.readFileSync(path.join(__dirname, '..', 'icon-192.png'));
const now = Date.now(), min = 60e3;
const NETS = ['telegram', 'whatsapp', 'line', 'signal'];
const NAMES = {telegram: 'Tess Telegram', whatsapp: 'Walt WhatsApp', line: 'Lena Line', signal: 'Sid Signal'};
const KINDS = ['text', 'photo', 'album', 'voice', 'sticker', 'reply'];
const person = net => ({id: net, display_name: NAMES[net], identities: [{id: net + '-i', network: net, kind: 'person', label: NAMES[net]}], labels: [], unread: 0, muted: false, low_priority: false, last: {text: 'hello', timestamp: now - min, outgoing: false}, language: '', peer_read_ts: 0});
const PEOPLE = NETS.map(person);
function thread(net) {
  const base = (id, n, extra) => ({id: `$${net}-${id}`, identity_id: net + '-i', network: net, sender: NAMES[net], outgoing: false, original: '', timestamp: now - (40 - n) * min, timeline_order: n, reactions: [], ...extra});
  return [
    base('text', 1, {msgtype: 'm.text', original: `Plain words from ${net}`}),
    base('photo', 2, {msgtype: 'm.image', media: {w: 192, h: 192, mime: 'image/png', thumb: true}}),
    base('album-1', 3, {msgtype: 'm.image', album: net + '-al', media: {w: 192, h: 192, mime: 'image/png', thumb: true, album_index: 0}}),
    base('album-2', 4, {msgtype: 'm.image', album: net + '-al', media: {w: 192, h: 192, mime: 'image/png', thumb: true, album_index: 1}}),
    base('album-3', 5, {msgtype: 'm.image', album: net + '-al', media: {w: 192, h: 192, mime: 'image/png', thumb: true, album_index: 2}}),
    base('voice', 6, {msgtype: 'm.audio', media: {mime: 'audio/ogg', duration: 3000, voice: true}}),
    base('sticker', 7, {msgtype: 'm.sticker', media: {w: 128, h: 128, mime: 'image/png', thumb: true}}),
    base('reply', 8, {msgtype: 'm.text', original: `A reply on ${net}`, reply: {id: `$${net}-text`, text: `Plain words from ${net}`, sender: NAMES[net], outgoing: false, msgtype: 'm.text'}}),
  ];
}
// What each kind must hand to the shell's sheet: words and/or this many files.
const EXPECT = {text: {words: 'Plain words from', files: 0}, photo: {files: 1}, album: {files: 3}, voice: {files: 1}, sticker: {files: 1}, reply: {words: 'A reply on', files: 0}};
const SHELL = `<!doctype html><html data-shell="phone"><head><meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="stylesheet" href="/wizard-os-home/core/share-wizard.css"><link rel="stylesheet" href="/wizard-os-home/core/chats.css"><style>html,body{margin:0;height:100%;background:#111;color:#eee}#bar{height:44px}#frame{display:block;border:0;width:100%;height:calc(100% - 44px)}
.wz-share{--wz-base:#1d1d24;--wz-panel:#1d1d24;--wz-text:#eee;--wz-text-secondary:#aaa;--wz-border:#333;--wz-accent:#8b7cf6;--wz-on-accent:#111}</style></head>
<body><div id="bar"></div><iframe id="frame" src="/"></iframe>
<script>
window.WizCore = {apps: () => ({APPS: [{id: 'messenger', name: 'Messenger', url: '/', kind: 'web'}]})};
window.__sent = [];
// The phone shell's host as share-wizard.js uses it: a Chats window opened for the forward, the upload and the send.
window.__wos = {wins: {}, toast() {}, closeWin(id) { delete window.__wos.wins[id]; },
  openWizardThread(t) { window.__wos.wins.w1 = {app: 'chats', thread: t}; },
  chats: {uploadFile: async f => ({name: f.name, size: f.size, type: f.type}),
    sendChat: async (wid, note, why, _x, o) => { window.__sent.push({note, files: (o.files || []).map(f => f.type), why}); return {id: 'r' + window.__sent.length}; }}};
window.WosAgents = {load: async () => [{id: 'hermes', label: 'Wizard', is_default: true, status: 'running'}], error: null};
</script>
<script src="/wizard-os-home/core/sheetback.js"></script><script src="/wizard-os-home/core/share-wizard.js"></script>
<script src="/wizard-os-home/core/app-services-windows.js"></script><script src="/wizard-os-home/core/app-services-boundary.js"></script><script src="/wizard-os-home/core/app-services.js"></script><script src="/wizard-os-home/core/chat-kit.js"></script>
<script>WizAppServices.attach(document.getElementById('frame'), {appId: 'messenger', path: '/', isVisible: () => true});</script></body></html>`;

const forwards = [];
(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({viewport: {width: W, height: H}, deviceScaleFactor: DPR, isMobile: true, hasTouch: true, userAgent: UA});
  const ok = (route, result) => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
  await ctx.route('https://messenger.test/**', async route => {
    const url = new URL(route.request().url()), p = url.pathname.slice(1);
    if (p === '__shell/') return route.fulfill({status: 200, contentType: 'text/html; charset=utf-8', body: SHELL});
    const core = /^wizard-os-home\/core\/([a-z-]+\.(js|css))$/.exec(p);
    if (core) { const f = path.join(WEB, 'core', core[1]); return fs.existsSync(f) ? route.fulfill({status: 200, contentType: TYPES[path.extname(f)], body: fs.readFileSync(f)}) : route.fulfill({status: 404, body: ''}); }
    if (p.startsWith('wizard/hermes/api/sessions')) return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({data: []})});
    if (p === 'api/view/session') return ok(route, {authenticated: true, csrf_token: 'fixture'});
    // Forward to a person or chat (switch forward-to-chat) is on here, so its menu item and sheet are tried too.
    if (p === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({switches: [{id: 'forward-to-chat', name: 'Forward', on: true}]})});
    if (p === 'api/unified/directory') return ok(route, {people: PEOPLE, groups: []});
    if (p === 'api/unified/forward') { const b = route.request().postDataJSON() || {}; forwards.push(b); return ok(route, {results: (b.targets || []).map(t => ({person_id: t, state: 'sent'}))}); }
    if (p === 'api/status') return ok(route, {state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok(route, {identity: {account_id: '11'.repeat(32), npub: 'npub1fixture', display_name: 'Owner'}});
    if (p === 'api/contacts') return ok(route, {contacts: []});
    if (p === 'api/invites') return ok(route, {invites: []});
    if (p === 'api/dms') return ok(route, {dms: []});
    if (p === 'api/unified/people') return ok(route, {people: PEOPLE, seq: 5});
    if (p === 'api/unified/groups') return ok(route, {groups: [], seq: 5});
    const th = /^api\/unified\/people\/([^/]+)$/.exec(p);
    if (th) { const id = decodeURIComponent(th[1]); return ok(route, {person: PEOPLE.find(x => x.id === id), messages: NETS.includes(id) ? thread(id) : [], has_more: false, next_cursor: null, seq: 5, typing: []}); }
    if (p.startsWith('api/unified/media/')) { const voice = p.includes('voice'); return route.fulfill({status: 200, contentType: voice ? 'audio/ogg' : 'image/png', body: voice ? Buffer.from('OggS fixture voice bytes') : PNG}); }
    if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok(route, {seq: 5}); }
    if (p.startsWith('api/')) return ok(route, {});
    const file = path.join(root, p || 'index.html');
    if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('crash', () => errors.push('PAGE CRASHED'));
  const cdp = await ctx.newCDPSession(page);
  await page.goto('https://messenger.test/__shell/');
  const app = page.frameLocator('#frame');
  await app.locator('.u-person').first().waitFor({timeout: 30000});
  // The app puts its watcher into the main page once it painted (MainActivity, evaluateJavascript).
  assert.equal(await page.evaluate(SCRIPT.trim()), 1);
  let failed = 0, rebuilds = 0;
  const check = (good, what) => { console.log((good ? 'ok   ' : 'FAIL ') + what); if (!good) failed++; };
  const taps = [], t0 = Date.now();
  const ask = async label => {
    const n = Date.now() - t0, pts = taps.filter(t => n - t.at >= num('DEAF_SETTLE_MS') && n - t.at <= num('DEAF_WINDOW_MS')).map(t => [Math.round(t.x * DPR), Math.round(t.y * DPR), n - t.at]);
    const a = JSON.parse(await page.evaluate(p => window.__wosTapWatch.state(p), pts));
    if (deaf(a)) { rebuilds++; console.log(`  REBUILD after ${label}: ${pts.length} taps, missed ${a.missed} over ${a.span} ms, frames ${a.frames}, at ${JSON.stringify(a.at)}`); taps.length = 0; }
    return a;
  };
  // A finger: down, (hold), up, then the app's check 1 s after the lift (ReachPolicy.TOUCH_PROBE_AFTER_MS).
  const finger = async (box, label, hold = 0) => {
    const x = Math.round(box.x + Math.min(box.width / 2, 24)), y = Math.round(box.y + box.height / 2);
    taps.push({x, y, at: Date.now() - t0});
    await cdp.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: [{x, y}]});
    if (hold) await page.waitForTimeout(hold);
    await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []});
    await page.waitForTimeout(num('TOUCH_PROBE_AFTER_MS'));
    return ask(label);
  };
  const frameBox = async loc => { const b = await loc.boundingBox(); return b; }; // page coordinates (the frame sits under the bar)
  const sheet = page.locator('.wz-share [role=dialog]');
  const only = process.env.ONLY, runs = c => !only || only === c || only === c.split(':')[0];
  for (const net of NETS) {
    if (only && !only.startsWith(net)) continue;
    const rowOf = app.locator(`.u-thread-body .u-row[data-id="$${net}-reply"]`);
    for (let n = 0; n < 3 && !await rowOf.isVisible(); n++) {
      await finger(await frameBox(app.locator('.u-person', {hasText: NAMES[net]}).first()), `open ${net}`);
      await rowOf.waitFor({timeout: 5000}).catch(() => {});
    }
    await page.screenshot({path: path.join(out, `chat-${net}.png`)});
    await rowOf.waitFor({timeout: 15000});
    await page.waitForTimeout(500);
    for (const kind of KINDS) {
      if (!runs(`${net}:${kind}`)) continue;
      const before = rebuilds, sentBefore = await page.evaluate(() => window.__sent.length);
      const id = kind === 'album' ? `$${net}-album-1` : `$${net}-${kind}`;
      const row = app.locator(`.u-thread-body .u-row[data-id="${id}"]`);
      await row.scrollIntoViewIfNeeded(); await page.waitForTimeout(200);
      const bubble = row.locator('.u-message').first(), bb = await frameBox(bubble);
      // How the message menu opens on a phone: a tap on words, a hold on a photo or sticker (a tap there opens the
      // viewer), a tap on the row beside an album or a voice note.
      if (kind === 'text' || kind === 'reply') await finger(await frameBox(row.locator('.u-text').first()), `${net} ${kind}: tap the message`);
      else if (kind === 'photo' || kind === 'sticker') await finger(bb, `${net} ${kind}: hold the message`, 700);
      else await finger({x: Math.min(bb.x + bb.width + 16, W - 30), y: bb.y + bb.height / 2 - 1, width: 2, height: 2}, `${net} ${kind}: tap beside the message`);
      const item = app.locator('.u-menu [role=menuitem]', {hasText: /^Forward to Wizard$/});
      if (!await item.waitFor({timeout: 5000}).then(() => true, () => false)) { check(false, `${net} ${kind}: the message menu offers Forward to Wizard`); await page.keyboard.press('Escape'); continue; }
      await finger(await frameBox(item), `${net} ${kind}: Forward to Wizard`);
      const opened = await sheet.waitFor({timeout: 8000}).then(() => true, () => false);
      if (process.env.SHOTS) await page.screenshot({path: path.join(out, `sheet-${net}-${kind}.png`)});
      if (!opened) { check(false, `${net} ${kind}: the Send to Wizard sheet opens`); continue; }
      await page.locator('.wz-share [data-sharesend]:not([disabled])').waitFor({timeout: 8000});
      await page.waitForTimeout(400); // the sheet slides up
      await finger(await frameBox(page.locator('.wz-share [data-sharesend]')), `${net} ${kind}: Send in the sheet`);
      if (process.env.SHOTS) await page.screenshot({path: path.join(out, `sent-${net}-${kind}.png`)});
      await page.waitForFunction(n => window.__sent.length > n, sentBefore, {timeout: 8000}).catch(() => {});
      const sent = (await page.evaluate(() => window.__sent)).slice(sentBefore);
      const toast = await app.locator('.u-toast, [role=status]', {hasText: 'Sent to Wizard'}).count().catch(() => 0);
      if (!sent.length) console.log('  toasts: ' + JSON.stringify(await app.locator('.u-toast').allTextContents().catch(() => [])) + ' sheet open ' + await sheet.count());
      const want = EXPECT[kind], got = sent[0] || {note: '', files: []};
      if (process.env.DEBUG) console.log('  sent ' + JSON.stringify(sent));
      const delivered = sent.length === 1 && got.files.length === want.files && (!want.words || got.note.includes(want.words));
      check(delivered && rebuilds === before, `${net} ${kind}: Forward to Wizard reaches Wizard (${got.files.length} file(s)${want.words ? ', words ' + got.note.includes(want.words) : ''}${toast ? ', "Sent to Wizard"' : ''}) with no rebuild (${rebuilds - before})`);
      await page.waitForTimeout(400);
    }
    // Hold a message: its words are selected; Ask Wizard in the selection menu sends them through the same sheet.
    if (runs(`${net}:hold`)) {
      const before = rebuilds, sentBefore = await page.evaluate(() => window.__sent.length);
      const text = app.locator(`.u-thread-body .u-row[data-id="$${net}-text"] .u-message`).first();
      await text.scrollIntoViewIfNeeded(); await page.waitForTimeout(200);
      await finger(await frameBox(text), `${net}: hold a message`, 700);
      const ask = app.locator('button', {hasText: /^Ask Wizard$/}).first();
      if (await ask.waitFor({timeout: 3000}).then(() => true, () => false)) {
        await finger(await frameBox(ask), `${net}: Ask Wizard`);
        const opened = await sheet.waitFor({timeout: 8000}).then(() => true, () => false);
        if (opened) { await page.locator('.wz-share [data-sharesend]:not([disabled])').waitFor({timeout: 8000}); await finger(await frameBox(page.locator('.wz-share [data-sharesend]')), `${net}: Send the words`); }
        await page.waitForFunction(n => window.__sent.length > n, sentBefore, {timeout: 8000}).catch(() => {});
        const sent = (await page.evaluate(() => window.__sent)).slice(sentBefore);
        check(opened && sent.length === 1 && rebuilds === before, `${net}: hold, Ask Wizard sends the words with no rebuild (${rebuilds - before})`);
      } else console.log(`  (${net}: hold shows no Ask Wizard here: skipped)`);
      await page.frames().find(f => f !== page.mainFrame()).evaluate(() => window.getSelection()?.removeAllRanges());
    }
    const frame = page.frames().find(f => f !== page.mainFrame());
    await frame.evaluate(() => window.getSelection()?.removeAllRanges());
    // The other Messenger actions on the same page: Forward to a chat, Reply, opening a photo in Wizard's viewer.
    if (runs(`${net}:more`)) {
      const before = rebuilds, n0 = forwards.length;
      if (process.env.SHOTS) await page.screenshot({path: path.join(out, `more-${net}.png`)});
      const text = app.locator(`.u-thread-body .u-row[data-id="$${net}-text"] .u-text`).first();
      await text.scrollIntoViewIfNeeded(); await page.waitForTimeout(200);
      const fw = app.locator('.u-menu [role=menuitem]', {hasText: /^Forward$/});
      let menuOpen = false;
      // Right after a hold's word selection the first tap only puts the selection away, as for a person: tap again.
      for (let n = 0; n < 2 && !menuOpen; n++) {
        await finger(await frameBox(text), `${net}: tap the message`);
        menuOpen = await fw.waitFor({timeout: 3000}).then(() => true, () => false);
      }
      if (!menuOpen) console.log(`  ${net}: no Forward item; menu items ${JSON.stringify(await app.locator('.u-menu [role=menuitem]').allTextContents())}`);
      if (menuOpen) {
        await finger(await frameBox(fw), `${net}: Forward`);
        const target = app.locator('.u-fw-list [role=option]').nth(1); await target.waitFor({timeout: 8000});
        await finger(await frameBox(target), `${net}: pick a chat`);
        await finger(await frameBox(app.locator('.u-fw-send')), `${net}: Send the forward`);
        await page.waitForTimeout(500);
      }
      check(forwards.length === n0 + 1 && rebuilds === before, `${net}: Forward to a chat sends it with no rebuild (${rebuilds - before})`);
      const b2 = rebuilds;
      await finger(await frameBox(text), `${net}: tap the message`);
      const rp = app.locator('.u-menu [role=menuitem]', {hasText: /^Reply$/});
      let replying = false;
      if (await rp.waitFor({timeout: 5000}).then(() => true, () => false)) {
        await finger(await frameBox(rp), `${net}: Reply`);
        replying = await app.locator('.u-composer .u-quote.in-bar').waitFor({timeout: 5000}).then(() => true, () => false);
        const cancel = app.locator('.u-composer .u-bar').getByRole('button', {name: 'Cancel'});
        if (await cancel.count()) await finger(await frameBox(cancel), `${net}: cancel the reply`);
      }
      check(replying && rebuilds === b2, `${net}: Reply opens the reply bar with no rebuild (${rebuilds - b2})`);
      const b3 = rebuilds;
      const photo = app.locator(`.u-thread-body .u-row[data-id="$${net}-photo"] .u-media`).first();
      await photo.scrollIntoViewIfNeeded(); await page.waitForTimeout(300);
      await finger(await frameBox(photo), `${net}: open a photo`);
      const viewer = await page.waitForFunction(() => window.WosChat?.viewer?.state?.open === true, null, {timeout: 5000}).then(() => true, () => false)
        || await app.locator('.u-photo-view').count() > 0;
      const close = page.locator('.mviewer.open [aria-label="Close"], .mviewer.open .mv-close').first();
      if (await close.count()) await finger(await frameBox(close), `${net}: close the photo`);
      else await page.evaluate(() => window.WosChat?.viewer?.close?.());
      await page.waitForTimeout(400);
      check(viewer && rebuilds === b3, `${net}: a photo opens in Wizard's viewer with no rebuild (${rebuilds - b3})`);
    }
    await frame.evaluate(() => window.getSelection()?.removeAllRanges());
    for (let n = 0; n < 3 && !await app.locator('.u-person').first().isVisible(); n++) {
      const back = app.locator('.u-back, [aria-label="Back"]').first();
      if (await back.count()) await finger(await frameBox(back), `${net}: back to the list`);
      await page.waitForTimeout(300);
    }
    await app.locator('.u-person').first().waitFor({timeout: 10000});
  }
  check(rebuilds === 0, `the phone's tap check never rebuilt the page (${rebuilds} rebuilds)`);
  check(!errors.length, `no page error ${JSON.stringify(errors)}`);
  await browser.close();
  if (failed) { console.log(`FAILED ${failed}`); process.exit(1); }
  console.log('ALL OK');
})().catch(e => { console.error(e); process.exit(1); });
