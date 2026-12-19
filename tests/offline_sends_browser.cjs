// Issue 913 (switch offline-sends): messages written with no connection are saved on the phone and sent by
// themselves when it returns, never twice (James, 20 Dec 2026, after a night with bad signal at a venue).
// Staged by tests/offline_sends_stage.py (real ViewServer + UnifiedInbox send path and send receipts; Matrix mocked
// like Synapse: a seen transaction id answers with its first event; every new Matrix send lands in sends.jsonl).
// With OFFLINE_SENDS=on (state.switch) at 390 (phone) and 1280 (desktop):
//  - airplane mode: a text and a voice note in a Telegram and a WhatsApp chat each show "Saved · sends when you’re
//    back online" at once, nothing reaches Matrix; back online they all arrive once, in order, and the labels go;
//  - a send written offline in a Messages that is then closed goes out once on the next open, in its chat;
//  - the connection cut right after the box accepted a send: delivered exactly once, one bubble;
//  - a send the network refuses stays with Retry and Discard, also after a reload; Back closes the Discard question
//    and keeps the chat; Discard removes it for good; Retry sends it once.
// With OFFLINE_SENDS=off: the same offline send shows no Saved line and nothing is kept on the phone.
// AGENT_STAGE_DIR=<dir> OFFLINE_SENDS=on python3 tests/offline_sends_stage.py <port> &  then
// AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web node tests/offline_sends_browser.cjs   (SHOTS=<dir> for screenshots)
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const WEB = process.env.WIZARD_WEB_DIR, SHOTS = process.env.SHOTS; if (SHOTS) fs.mkdirSync(SHOTS, {recursive: true});
const SAVED = 'Saved · sends when you’re back online';
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};
const sends = () => fs.readFileSync(st.sends, 'utf8').split('\n').filter(Boolean).map(l => JSON.parse(l));
const wait = ms => new Promise(r => setTimeout(r, ms));
let current = null;
async function until(what, fn, ms = 20000) {
  for (const end = Date.now() + ms; Date.now() < end; await wait(150)) if (await fn()) return;
  if (SHOTS && current && !current.isClosed()) { await current.screenshot({path: path.join(SHOTS, 'fail.png')}).catch(() => {}); fs.writeFileSync(path.join(SHOTS, 'fail.html'), await current.locator('.u-thread-body').innerHTML().catch(() => '')); }
  assert.fail(what);
}

async function context(browser, viewport) {
  const phone = viewport.width < 640;
  const ctx = await browser.newContext({viewport, deviceScaleFactor: 1, permissions: ['microphone'], ...(phone ? {isMobile: true, hasTouch: true} : {})});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const f = path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
    if (!fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
    return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
  });
  await ctx.addInitScript(() => { window.__panels = 0; window.confirm = () => { window.__panels++; return false; }; });
  ctx.phone = phone;
  return ctx;
}
async function page(ctx) {
  const p = await ctx.newPage(); p.errors = [];
  p.on('pageerror', e => p.errors.push(e.message));
  await p.goto(st.origin + '/');
  await p.locator('.u-person').first().waitFor({timeout: 20000});
  current = p;
  return p;
}
const tap = (ctx, loc) => ctx.phone ? loc.tap() : loc.click();
async function open(ctx, p, name) {
  if (ctx.phone && await p.locator('.u-thread-body').count()) { await tap(ctx, p.locator('.u-back').first()); await p.locator('.u-person').first().waitFor(); }
  await tap(ctx, p.locator('.u-person', {hasText: name}).first());
  await p.locator('.u-thread-body .u-row').first().waitFor();
  await p.locator('.u-composer textarea').first().waitFor();
  await p.waitForTimeout(400);
}
async function sendText(ctx, p, text) {
  const box = p.locator('.u-composer textarea').first();
  await box.fill(text);
  await tap(ctx, p.locator('.u-composer .u-send').first());
  await p.locator('.u-row.outgoing, .u-row:has(.u-message.outgoing)', {hasText: text}).first().waitFor({timeout: 3000});
}
async function sendVoice(ctx, p) {
  await tap(ctx, p.locator('.u-composer .u-mic').first());
  await p.locator('.u-recording .u-send').waitFor({timeout: 8000});
  await p.waitForTimeout(1600);
  await tap(ctx, p.locator('.u-recording .u-send'));
  await p.locator('.u-message.outgoing .u-voice, .u-message.outgoing [class*="voice"]').last().waitFor({timeout: 8000});
}
const row = (p, text) => p.locator('.u-thread-body .u-row', {hasText: text});
const savedCount = p => p.locator('.u-thread-body .u-saved-offline').count();
const shot = async (p, name) => { if (SHOTS) await p.screenshot({path: path.join(SHOTS, name)}); };
const roomOf = id => id === st.zoe ? '!zoe' : '!bram';

async function switchedOn(browser, viewport) {
  const tag = viewport.width + '-' + Date.now().toString(36); // a reused stage keeps earlier runs' messages
  const ctx = await context(browser, viewport);
  let p = await page(ctx);
  const n0 = sends().length;
  // 1. Airplane mode: text and voice in a Telegram and a WhatsApp chat (both read once before, as on a phone).
  for (const name of ['Zoe', 'Bram']) await open(ctx, p, name);
  await ctx.setOffline(true);
  for (const name of ['Zoe', 'Bram']) {
    await open(ctx, p, name);
    await sendText(ctx, p, `${tag} ${name} words with no signal`);
    await until(`${tag} ${name}: text shows Saved at once`, async () => (await row(p, `${tag} ${name} words`).locator('.u-saved-offline').count()) === 1, 3000);
    assert.equal(await row(p, `${tag} ${name} words`).locator('.u-saved-offline').innerText(), SAVED);
    await sendVoice(ctx, p);
    await until(`${tag} ${name}: voice note shows Saved`, async () => await savedCount(p) === 2, 6000);
    assert.equal(await p.locator('.u-thread-body .u-retry').count(), 0, 'no Not sent / Retry while offline');
    if (name === 'Bram') await shot(p, `offline-saved-${tag}.png`);
  }
  await wait(1500);
  assert.equal(sends().length, n0, 'nothing reached Matrix while offline');
  await ctx.setOffline(false);
  await until(`${tag}: all four arrive after reconnect`, () => sends().length >= n0 + 4, 30000);
  await wait(2500);
  const got = sends().slice(n0);
  assert.equal(got.length, 4, `${tag}: each message arrives once (${JSON.stringify(got.map(s => s.body?.msgtype))})`);
  for (const id of [st.zoe, st.bram]) {
    const mine = got.filter(s => s.room === roomOf(id)).map(s => s.body.msgtype);
    assert.deepEqual(mine, ['m.text', 'm.audio'], `${tag}: in order in ${roomOf(id)}`);
  }
  await until(`${tag}: Saved lines go once sent`, async () => await savedCount(p) === 0, 8000);
  await shot(p, `back-online-${tag}.png`);

  // 2. Written offline, Messages closed, sent on the next open.
  await open(ctx, p, 'Zoe');
  await ctx.setOffline(true);
  await sendText(ctx, p, `${tag} kept while closed`);
  await until(`${tag}: kept send shows Saved`, async () => (await row(p, `${tag} kept while closed`).locator('.u-saved-offline').count()) === 1, 3000);
  await p.close();
  await ctx.setOffline(false);
  const n1 = sends().length;
  p = await page(ctx);
  await until(`${tag}: sent on the next open`, () => sends().length === n1 + 1, 20000);
  assert.equal(sends().at(-1).body.body, `${tag} kept while closed`);
  await open(ctx, p, 'Zoe');
  await until(`${tag}: one bubble in its chat`, async () => await row(p, `${tag} kept while closed`).count() === 1, 8000);
  await wait(1500);
  assert.equal(sends().length, n1 + 1, `${tag}: sent once`);

  // 3. The connection cut right after the box accepted a send: delivered once.
  let cut = true;
  await p.route('**/api/unified/people/*/send', async r => {
    if (!cut) return r.continue();
    cut = false; await r.fetch(); return r.abort('connectionfailed');
  });
  const n2 = sends().length;
  await sendText(ctx, p, `${tag} answer lost`);
  await until(`${tag}: delivered after the cut`, async () => sends().length === n2 + 1 && !(await savedCount(p)) && !(await p.locator('.u-message.pending').count()), 20000);
  await wait(6000);
  assert.equal(sends().length, n2 + 1, `${tag}: exactly once after the lost answer`);
  assert.equal(await row(p, `${tag} answer lost`).count(), 1, `${tag}: one bubble`);
  await p.unroute('**/api/unified/people/*/send');

  // 4. Refused by the network: Retry and Discard, also after a reload; Back keeps the chat; Discard and Retry work.
  let refuse = 2;
  const refusal = r => refuse-- > 0 ? r.fulfill({status: 409, contentType: 'application/json', body: JSON.stringify({ok: false, error: {code: 'send_refused', message: 'Telegram refused this message'}})}) : r.continue();
  await p.route('**/api/unified/people/*/send', refusal);
  for (const text of [`${tag} refused to discard`, `${tag} refused to retry`]) {
    await sendText(ctx, p, text);
    await until(`${tag}: ${text} shows Retry and Discard`, async () => (await row(p, text).locator('button', {hasText: 'Discard'}).count()) === 1 && (await row(p, text).locator('button', {hasText: 'Retry'}).count()) === 1, 6000);
  }
  assert.equal(await p.locator('.u-composer textarea').first().inputValue(), '', 'the refused words stay in the chat, not back in the box');
  await shot(p, `refused-${tag}.png`);
  await p.unroute('**/api/unified/people/*/send');
  await p.reload(); await p.locator('.u-person, .u-thread-body .u-row').first().waitFor({timeout: 20000});
  await open(ctx, p, 'Zoe');
  for (const text of [`${tag} refused to discard`, `${tag} refused to retry`]) {
    await until(`${tag}: ${text} still there after a reload`, async () => (await row(p, text).locator('button', {hasText: 'Discard'}).count()) === 1, 8000);
  }
  const n3 = sends().length;
  await tap(ctx, row(p, `${tag} refused to discard`).locator('button', {hasText: 'Discard'}));
  await p.locator('.u-pair').waitFor();
  assert.equal(await p.evaluate(() => window.MessengerUnified.back()), true, 'Back closes the question');
  await p.waitForTimeout(400);
  assert.equal(await p.locator('.u-pair').count(), 0);
  assert.equal(await p.locator('.u-composer textarea').count(), 1, `${tag}: Back kept the chat open`);
  assert.equal(await row(p, `${tag} refused to discard`).count(), 1, 'Back is not Discard');
  await tap(ctx, row(p, `${tag} refused to discard`).locator('button', {hasText: 'Discard'}));
  await tap(ctx, p.locator('.u-pair button', {hasText: 'Discard'}));
  await until(`${tag}: discarded`, async () => await row(p, `${tag} refused to discard`).count() === 0, 4000);
  await tap(ctx, row(p, `${tag} refused to retry`).locator('button', {hasText: 'Retry'}));
  await until(`${tag}: Retry sends it`, () => sends().length === n3 + 1, 10000);
  assert.equal(sends().at(-1).body.body, `${tag} refused to retry`);
  await p.reload(); await p.locator('.u-person, .u-thread-body .u-row').first().waitFor({timeout: 20000});
  await open(ctx, p, 'Zoe');
  await wait(2500);
  assert.equal(await row(p, `${tag} refused to discard`).count(), 0, 'a discarded send never comes back');
  assert.equal(await p.locator('.u-thread-body .u-retry').count(), 0);
  assert.equal(sends().length, n3 + 1, 'nothing else was sent');
  assert.deepEqual(p.errors, []);
  await ctx.close();
  return {viewport: tag, airplane: got.map(s => [s.room, s.body.msgtype]), next_open: 'once', lost_answer: 'once', refused: 'Retry+Discard, kept over reload'};
}

async function switchedOff(browser, viewport) {
  const ctx = await context(browser, viewport);
  const p = await page(ctx);
  await open(ctx, p, 'Zoe');
  await ctx.setOffline(true);
  await sendText(ctx, p, 'switch off with no signal');
  await wait(2500);
  assert.equal(await savedCount(p), 0, 'switch off: no Saved line');
  assert.equal(await p.evaluate(() => localStorage.getItem('messenger.outbox')), null, 'switch off: nothing kept on the phone');
  await shot(p, `switch-off-offline-${viewport.width}.png`);
  await ctx.setOffline(false);
  await ctx.close();
  return {viewport: viewport.width, saved_line: false, kept: false};
}

(async () => {
  const browser = await chromium.launch({args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream']});
  const out = [];
  try {
    for (const viewport of [{width: 390, height: 844}, {width: 1280, height: 860}]) out.push(st.switch ? await switchedOn(browser, viewport) : await switchedOff(browser, viewport));
  } finally { await browser.close(); }
  console.log(JSON.stringify({pass: true, switch: st.switch, results: out}));
})().catch(e => { console.error(e); process.exit(1); });
