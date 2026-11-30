// Issue 521 (switch forward-to-chat): Forward a message (or a selection) to other people and chats.
// Usage: AGENT_STAGE_DIR=<dir> [FORWARD_ON=1] python tests/forward_stage.py <port> &   (venv python, PYTHONPATH=.:tests)
//        AGENT_STAGE_DIR=<dir> SHELL_DIR=<wizard-ux>/web [OFF=1] node tests/forward_to_chat_browser.cjs
// OFF=1 runs against a stage started without FORWARD_ON (switch off: the menus are exactly as before).
// SHOTS=<dir> saves phone shots (menu, picker, picked, label). WIDTH=1280 runs it on a desktop window.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const OFF = process.env.OFF === '1', width = +(process.env.WIDTH || 412), phone = width < 600;
const sleep = ms => new Promise(r => setTimeout(r, ms));
const sent = () => JSON.parse(fs.readFileSync(path.join(dir, 'sent.json'))).mx.filter(c => c[1] === 'PUT' && c[0].includes('/send/m.room.message/'));
const room = c => decodeURIComponent(c[0].split('/rooms/')[1].split('/')[0]);

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({viewport: {width, height: 860}, isMobile: phone, hasTouch: phone, colorScheme: 'dark'});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  if (process.env.STATIC_DIR) await ctx.route(/\/(unified\.js|unified\.css|app\.js)(\?|$)/, route => {
    const file = path.basename(new URL(route.request().url()).pathname);
    return route.fulfill({status: 200, contentType: file.endsWith('.js') ? 'text/javascript' : 'text/css', body: fs.readFileSync(path.join(process.env.STATIC_DIR, file))});
  });
  await ctx.route('**/wizard-os-home/**', r => {
    const file = path.join(process.env.SHELL_DIR || '', 'core', path.basename(new URL(r.request().url()).pathname));
    return r.fulfill({status: 200, contentType: file.endsWith('.css') ? 'text/css' : 'text/javascript', body: fs.existsSync(file) ? fs.readFileSync(file) : ''});
  });
  const api = async (p) => (await (await ctx.request.get(st.origin + '/api/unified/' + p)).json()).result;
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const shot = async name => { if (process.env.SHOTS) await page.screenshot({path: path.join(process.env.SHOTS, name + '-' + width + '.png')}); };
  await page.goto(st.origin + '/');
  const openChat = async name => {
    if (phone && await page.getByRole('button', {name: 'Back'}).first().isVisible().catch(() => false)) { await page.getByRole('button', {name: 'Back'}).first().click(); await sleep(400); }
    await page.locator('.u-person', {hasText: name}).first().click(); await sleep(900);
  };
  const menuOn = async text => { await page.locator('.u-row .u-message', {hasText: text}).last().click({button: 'right'}); await page.locator('.u-menu .u-act').first().waitFor(); };
  const menuOnAlbum = async () => { await page.locator('.u-row[data-album] .u-message').first().click({button: 'right', position: {x: 20, y: 20}}); await page.locator('.u-menu .u-act').first().waitFor(); };
  const menuOnVoice = async () => { await page.locator('.u-row .u-message:has(.u-voice), .u-row .u-message:has(audio), .u-row .u-message:has-text("Transcribe")').first().click({button: 'right', position: {x: 6, y: 6}}); await page.locator('.u-menu .u-act').first().waitFor(); };
  await openChat('Alice Example');
  await page.locator('.u-row', {hasText: 'See you at the trailhead'}).waitFor();
  await menuOn('See you at the trailhead');
  const items = await page.locator('.u-menu .u-act').allTextContents();
  console.log('menu:', items.join(' | '));
  await shot(OFF ? 'menu-off' : 'menu-on');
  if (OFF) {
    assert.deepEqual(items, ['Forward to Wizard', 'Reply', 'Copy', 'Select', 'Delete for me'], 'switch off: the menu is as before');
    await page.locator('.u-menu .u-act', {hasText: 'Select'}).click(); await sleep(400);
    const bar = (await page.locator('.u-selection button:visible').allTextContents());
    assert.deepEqual(bar, ['Cancel', 'Forward to Wizard'], 'switch off: the selection bar is as before');
    const csrf = (await (await ctx.request.get(st.origin + '/api/view/session')).json()).result.csrf_token;
    const off = await ctx.request.post(st.origin + '/api/unified/forward', {headers: {'Content-Type': 'application/json', Origin: st.origin, 'X-Messenger-CSRF': csrf}, data: {items: [{ids: ['$a4']}], targets: [st.carol], client_id: 'off-check-01'}});
    assert.equal(off.status(), 404, 'switch off: the box has no forward route');
    assert.deepEqual(errors, []);
    console.log('PASS issue 521 (switch off): menus unchanged, no forward route');
    return browser.close();
  }
  assert.deepEqual(items.slice(0, 2), ['Forward', 'Forward to Wizard'], 'Forward sits next to Forward to Wizard');

  // 1. Cancel sends nothing: ✕, a tap outside, and Back (Escape).
  const before = sent().length;
  for (const how of ['close', 'outside', 'back']) {
    if (!(await page.locator('.u-menu').count())) await menuOn('See you at the trailhead');
    await page.locator('.u-menu .u-act', {hasText: /^Forward$/}).click();
    const sheet = page.locator('.u-forward-sheet'); await sheet.waitFor();
    await sheet.locator('.u-fw-row').first().waitFor();
    await sheet.locator('.u-fw-row').first().click();
    if (how === 'close') await sheet.getByRole('button', {name: 'Close'}).click();
    else if (how === 'outside') await page.mouse.click(width / 2, 10);
    else await page.evaluate(() => window.__wizardCloseOverlay?.() ?? window.MessengerUnified.back());
    await sheet.waitFor({state: 'detached', timeout: 5000});
    await sleep(700);
  }
  assert.equal(sent().length, before, 'cancelling the picker sent nothing');

  // 2. One text to a 1:1 (Carol) and a group (Lunch crew), with a note. Recent chats first, search by name.
  await menuOn('See you at the trailhead');
  await page.locator('.u-menu .u-act', {hasText: /^Forward$/}).click();
  const sheet = page.locator('.u-forward-sheet'); await sheet.locator('.u-fw-row').first().waitFor();
  const order = await sheet.locator('.u-fw-row strong').allTextContents();
  console.log('picker order:', order.join(', '));
  assert.equal(order[0], 'Alice Example', 'the most recent chat is first');
  await shot('picker');
  await sheet.getByRole('searchbox').fill('lunch');
  assert.deepEqual(await sheet.locator('.u-fw-row strong').allTextContents(), ['Lunch crew'], 'search by name');
  await sheet.locator('.u-fw-row', {hasText: 'Lunch crew'}).click();
  await sheet.getByRole('searchbox').fill('');
  await sheet.locator('.u-fw-row', {hasText: 'Carol Lee'}).click();
  await sheet.getByLabel('Note').fill('FYI for Saturday');
  assert.equal(await sheet.locator('.u-fw-send').textContent(), 'Send to 2');
  await shot('picked');
  await sheet.locator('.u-fw-send').click();
  await sheet.waitFor({state: 'detached', timeout: 15000});
  const toast1 = await page.locator('.u-toast').last().textContent(); console.log('toast:', toast1);
  assert.equal(toast1, 'Forwarded to 2 chats');
  await sleep(800);
  let calls = sent().slice(before);
  assert.deepEqual(calls.map(c => [room(c), c[2].body]), [['!lunch', 'FYI for Saturday'], ['!lunch', 'See you at the trailhead at 9'], ['!carol', 'FYI for Saturday'], ['!carol', 'See you at the trailhead at 9']]);

  // 3. The photo album, alone, to Carol: one album, the box's own full files.
  let mark = sent().length;
  await menuOnAlbum();
  await page.locator('.u-menu .u-act', {hasText: /^Forward$/}).click();
  await sheet.locator('.u-fw-row', {hasText: 'Carol Lee'}).click(); await sheet.locator('.u-fw-send').click();
  await sheet.waitFor({state: 'detached', timeout: 15000}); await sleep(800);
  calls = sent().slice(mark);
  assert.equal(calls.length, 1, 'one album is one send');
  assert.deepEqual(calls[0][2]['org.wizard.gallery'].map(g => [g.url, g.info.w, g.info.size]), [['mxc://example.test/hike1', 4000, 2400000], ['mxc://example.test/hike2', 3000, 2600000]]);

  // 4. The voice note to the group: a voice note again, the same file.
  mark = sent().length;
  await menuOnVoice();
  await page.locator('.u-menu .u-act', {hasText: /^Forward$/}).click();
  await sheet.locator('.u-fw-row', {hasText: 'Lunch crew'}).click(); await sheet.locator('.u-fw-send').click();
  await sheet.waitFor({state: 'detached', timeout: 15000}); await sleep(800);
  calls = sent().slice(mark);
  assert.equal(calls.length, 1); assert.equal(calls[0][2].msgtype, 'm.audio'); assert.equal(calls[0][2].url, 'mxc://example.test/voice1');
  assert.ok('org.matrix.msc3245.voice' in calls[0][2], 'still a voice note');

  // 5. A 3-message selection (text, album, voice) from the bar, to Carol and the group: once each, in order.
  mark = sent().length;
  await menuOn('The trail map');
  await page.locator('.u-menu .u-act', {hasText: 'Select'}).click(); await sleep(400);
  await page.locator('.u-row[data-album] .u-message').first().click({position: {x: 20, y: 20}}); await sleep(250);
  await page.locator('.u-row', {hasText: 'Transcribe'}).first().click({position: {x: 4, y: 4}}); await sleep(250);
  assert.equal(await page.locator('.u-selection strong').textContent(), '3 selected');
  const bar = await page.locator('.u-selection button:visible').allTextContents();
  console.log('bar:', bar.join(' | '));
  assert.deepEqual(bar, ['Cancel', 'Forward', 'Forward to Wizard']);
  await shot('bar');
  await page.locator('.u-selection .u-forward-chat').click();
  assert.equal(await sheet.locator('.u-fw-what').textContent(), 'Forwarding 3 messages');
  await sheet.locator('.u-fw-row', {hasText: 'Carol Lee'}).click(); await sheet.locator('.u-fw-row', {hasText: 'Lunch crew'}).click();
  await sheet.locator('.u-fw-send').click();
  await sheet.waitFor({state: 'detached', timeout: 15000}); await sleep(800);
  calls = sent().slice(mark);
  const what = c => c[2].msgtype === 'm.text' ? c[2].body : c[2].msgtype === 'm.image' ? 'album of ' + (c[2]['org.wizard.gallery'] || []).length : c[2].body;
  assert.deepEqual(calls.map(c => [room(c), c[2].msgtype, what(c)]),
    [['!carol', 'm.text', 'The trail map is in the next photos'], ['!carol', 'm.image', 'album of 2'], ['!carol', 'm.audio', 'Voice message'],
     ['!lunch', 'm.text', 'The trail map is in the next photos'], ['!lunch', 'm.image', 'album of 2'], ['!lunch', 'm.audio', 'Voice message']]);
  assert.equal(await page.locator('.u-selection:visible').count(), 0, 'the selection ends after the forward');

  // 6. The copies carry the Forwarded label in the chats they went to.
  const carol = (await api('people/' + st.carol)).messages.filter(m => m.forwarded);
  assert.ok(carol.length >= 6 && carol.every(m => m.forwarded === 'Forwarded'), 'Carol\'s copies say Forwarded');
  const lunch = (await api('people/' + st.lunch)).messages;
  assert.equal(lunch.find(m => m.original === 'FYI for Saturday').forwarded, undefined, 'the note is not a forward');
  await openChat('Carol Lee');
  await page.locator('.u-forwarded').first().waitFor();
  assert.ok(await page.locator('.u-row', {hasText: 'See you at the trailhead at 9'}).locator('.u-forwarded', {hasText: 'Forwarded'}).count());
  await shot('label');
  // 7. The text-only Wizard (Marmot) tab: its menu has Forward too, and its words go to the picked chat.
  if (phone) {
    mark = sent().length;
    await page.evaluate(() => { document.querySelector('.conversation-row')?.click(); });
    await page.locator('#chat .message', {hasText: 'Gate B12'}).waitFor({timeout: 15000}); await sleep(600);
    await page.locator('#chat .message', {hasText: 'Gate B12'}).first().click({button: 'right'});
    const wizardMenu = await page.locator('.u-menu .u-act').allTextContents();
    console.log('wizard tab menu:', wizardMenu.join(' | '));
    assert.ok(wizardMenu.includes('Forward') && wizardMenu.includes('Forward to Wizard'));
    await page.locator('.u-menu .u-act', {hasText: /^Forward$/}).click();
    await sheet.locator('.u-fw-row', {hasText: 'Carol Lee'}).click(); await sheet.locator('.u-fw-send').click();
    await sheet.waitFor({state: 'detached', timeout: 15000}); await sleep(800);
    calls = sent().slice(mark);
    assert.deepEqual(calls.map(c => [room(c), c[2].body]), [['!carol', 'Gate B12, boarding at 7']]);
  }
  assert.deepEqual(errors, [], 'no page errors');
  await browser.close();
  console.log('PASS issue 521: Forward to people and chats (' + width + ' px)');
})().catch(e => { console.error(e); process.exit(1); });
