// Issue 978 (switch list-checks): the Messages list shows my latest message's sent / read check right of its time.
// Usage: LIST_CHECKS=1 AGENT_STAGE_DIR=<dir> python tests/peer_read_stage.py <port>   (venv, PYTHONPATH=.:tests; background)
//        AGENT_STAGE_DIR=<dir> SHELL_DIR=<wizard-ux>/web [VIEW=desktop|narrow] node tests/list_checks_browser.cjs
// The stage is the real server and store; restart it for every run. SHOTS=<dir> saves before.png and after.png.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const st = JSON.parse(fs.readFileSync(path.join(process.env.AGENT_STAGE_DIR, 'state.json')));
const SIZES = {phone: [412, 860], narrow: [320, 640], desktop: [1280, 860]}, VIEW = process.env.VIEW || 'phone', phone = VIEW !== 'desktop';
const sleep = ms => new Promise(r => setTimeout(r, ms));
const control = (what, room, more = {}) => fetch(st.control + '/' + what + '?' + new URLSearchParams({room, ...more})).then(r => r.json());

(async () => {
  const browser = await chromium.launch(process.env.CHROME_PATH ? {executablePath: process.env.CHROME_PATH} : {});
  const [width, height] = SIZES[VIEW];
  const ctx = await browser.newContext({viewport: {width, height}, isMobile: phone, hasTouch: phone, colorScheme: process.env.SCHEME || 'dark'});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const file = path.join(process.env.SHELL_DIR || '', 'core', path.basename(new URL(r.request().url()).pathname));
    return r.fulfill({status: 200, contentType: file.endsWith('.css') ? 'text/css' : 'text/javascript', body: fs.existsSync(file) ? fs.readFileSync(file) : ''});
  });
  const page = await ctx.newPage(), errors = [], asked = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('request', r => asked.push(r.method() + ' ' + new URL(r.url()).pathname));
  const shot = async name => { if (process.env.SHOTS) await page.screenshot({path: path.join(process.env.SHOTS, name + '.png')}); };
  const setSwitch = (id, on) => page.evaluate(async ([id, on]) => (await fetch('api/view/switches', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json', 'X-Wizard-Switch': '1'}, body: JSON.stringify({id, on})})).status, [id, on]);
  const load = async () => { await page.goto(st.origin + '/'); await page.locator('.u-ml-row').nth(7).waitFor({timeout: 20000}); await sleep(1500); };
  // Per chat: its check, and the boxes of the row's parts.
  const rows = () => page.locator('.u-ml-row').evaluateAll(els => Object.fromEntries(els.map(e => {
    const box = x => { const r = x?.getBoundingClientRect(); return r && {l: r.left, r: r.right, t: r.top, b: r.bottom, w: r.width, h: r.height}; };
    const slot = e.querySelector('.u-list-check');
    return [e.querySelector('strong').textContent.split(' ')[0], {mark: slot ? (slot.getAttribute('aria-label') || '') : null, paths: slot ? slot.querySelectorAll('path').length : 0, colour: slot && getComputedStyle(slot).color,
      row: box(e), name: box(e.querySelector('strong')), time: box(e.querySelector('.u-when')), slot: box(slot), svg: box(slot?.querySelector('svg')), count: box(e.querySelector('.u-ml-count')), line: e.querySelector('.u-chat-bottom').textContent}];
  })));
  const marks = async () => Object.fromEntries(Object.entries(await rows()).map(([k, v]) => [k, v.mark]));
  const until = async (who, want, ms = 5000) => { const end = Date.now() + ms; let got; do { got = (await marks())[who]; if (got === want) return got; await sleep(150); } while (Date.now() < end); return got; };

  // 1. Switch off: no check, no room kept for one.
  await load();
  const off = await rows(); await shot('before');
  assert.ok(Object.values(off).every(r => r.mark === null), 'switch off: nothing in the rows');
  // 2. Switch on: mine ✓; nothing for incoming, sending, not delivered. Times in one column, checks right of them.
  assert.equal(await setSwitch('list-checks', true), 200); await load();
  const on = await rows();
  assert.deepEqual(await marks(), {Cleo: 'Sent', Dev: 'Sent', Mia: 'Sent', Sena: '', Hana: '', Leo: '', Alexandria: 'Sent', Climbing: 'Sent'});
  assert.equal(new Set(Object.values(on).map(r => Math.round(r.time.r))).size, 1, 'times end in one column');
  for (const [who, r] of Object.entries(on)) {
    assert.equal(r.row.h, off[who].row.h, who + ': row height'); assert.equal(r.line, off[who].line, who + ': preview');
    assert.ok(r.slot.l >= r.time.r && r.slot.r <= r.row.r && r.slot.r <= width, who + ': check right of the time, inside the row');
    assert.equal(r.time.w, off[who].time.w, who + ': the time is whole'); assert.ok(r.name.r <= r.time.l, who + ': the name gives way');
    assert.deepEqual(r.count, off[who].count, who + ': unread badge');
  }
  // 3. Read arrives with only the list open. A read of another account or an earlier message changes nothing.
  // (Messages already copies recent chats to the phone after opening, switch on or off: let that finish first.)
  const other = () => asked.filter(r => !/updates/.test(r));
  for (let n = -1; n !== other().length;) { n = other().length; await sleep(4000); }
  const from = asked.length;
  await control('read', '!wa-mia', {event: '$wa-mia-0'}); await control('read', '!wa-cleo', {event: '$wa-cleo-1'}); await sleep(2500);
  assert.equal((await marks()).Mia, 'Sent', 'the WhatsApp read says nothing about the Signal line');
  assert.equal((await marks()).Cleo, 'Sent', 'an earlier message was read, not this one');
  const t0 = Date.now(); await control('read', '!wa-cleo', {event: '$wa-cleo-2'}); assert.equal(await until('Cleo', 'Read'), 'Read'); const liveMs = Date.now() - t0;
  assert.equal((await marks()).Sena, '', 'still on its way'); await control('delivered', '!wa-sending', {event: '$wa-sending-0'}); assert.equal(await until('Sena', 'Sent'), 'Sent', 'the network took it');
  await control('read', '!sg-mia', {event: '$sg-mia-1'}); assert.equal(await until('Mia', 'Read'), 'Read');
  await control('read', '!wa-group', {event: '$wa-group-1'}); assert.equal(await until('Climbing', 'Read'), 'Read');
  const live = asked.slice(from).filter(r => !/updates/.test(r));
  assert.deepEqual(live.filter(r => r.includes('/api/unified/')), [], 'only the live feed: no chat asked for, no receipt sent');
  const two = await rows();
  assert.equal(two.Cleo.paths, 2); assert.equal(two.Dev.paths, 1); assert.notEqual(two.Cleo.colour, two.Dev.colour);
  // 4. Delivered: muted, and only with Delivered ticks on.
  await control('delivered', '!tg-dev', {event: '$tg-dev-2'}); await sleep(1200); assert.equal((await marks()).Dev, 'Sent');
  await setSwitch('delivered-ticks', true); await load();
  assert.equal((await marks()).Dev, 'Delivered'); assert.equal((await marks()).Alexandria, 'Sent', 'not confirmed'); assert.equal((await marks()).Cleo, 'Read', 'kept after a reload');
  await shot('delivered'); await setSwitch('delivered-ticks', false); await load(); assert.equal((await marks()).Dev, 'Sent');
  await shot('after');
  // 5. Typing and a draft take the check away; it comes back after.
  await control('typing', '!wa-cleo'); assert.equal(await until('Cleo', ''), '');
  await control('typing', '!wa-cleo', {on: '0'}); assert.equal(await until('Cleo', 'Read'), 'Read');
  await page.locator('.u-ml-row', {hasText: 'Dev'}).first().click(); await page.locator('.u-composer textarea').fill('Not sent yet'); await sleep(1500);
  if (phone) await page.getByRole('button', {name: 'Back'}).first().click(); else await page.locator('.u-ml-row', {hasText: 'Cleo'}).first().click();
  assert.equal(await until('Dev', ''), ''); assert.match((await rows()).Dev.line, /Draft: Not sent yet/);
  // The open chat says the same as the list.
  if (phone) await page.locator('.u-ml-row', {hasText: 'Cleo'}).first().click();
  await page.locator('.u-message.outgoing .u-status-ic').last().waitFor(); await sleep(800);
  assert.equal(await page.locator('.u-message.outgoing .u-status-ic').last().textContent(), '✓✓');
  // 6. Off again: as before.
  if (phone) await page.getByRole('button', {name: 'Back'}).first().click();
  await setSwitch('list-checks', false); await load();
  assert.ok(Object.values(await marks()).every(m => m === null));
  assert.deepEqual(errors, []);
  await browser.close();
  console.log('ok list_checks_browser', VIEW, 'live read after', liveMs, 'ms');
})().catch(e => { console.error(e); process.exit(1); });
