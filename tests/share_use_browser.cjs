// Issue 990: share suggestions follow who the owner forwards and shares to, and an agent reply goes out as the agent.
//   AGENT_STAGE_DIR=<dir> python tests/share_use_stage.py <port> &   (venv python, PYTHONPATH=.:tests), fresh per run
//   AGENT_STAGE_DIR=<dir> SHELL_DIR=<wizard-ux>/web [VIEW=390x844] [BROWSER=webkit] [SHOTS=<dir>] node tests/share_use_browser.cjs
// LOOK=1 only prints what this Messenger does today (the targets, the picker, where a pick puts an agent reply).
const playwright = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR, st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const origin = 'http://127.0.0.1:' + st.port, [width, height] = (process.env.VIEW || '390x844').split('x').map(Number), phone = width < 600;
const sleep = ms => new Promise(r => setTimeout(r, ms));
const sent = async () => { await sleep(700); return JSON.parse(fs.readFileSync(path.join(dir, 'sent.json'))); };
const USED = ['Ana Lima', 'Ben Okoro', 'Bob Stone'], REPLY = 'From Archimedes:\n\nhello';

(async () => {
  const browser = await playwright[process.env.BROWSER || 'chromium'].launch(process.env.CHROME_PATH ? {executablePath: process.env.CHROME_PATH} : {});
  async function device() {
    const ctx = await browser.newContext({viewport: {width, height}, isMobile: phone, hasTouch: phone, colorScheme: 'dark', serviceWorkers: 'block'});
    await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: origin}]);
    await ctx.route('**/wizard-os-home/**', r => {
      const file = path.join(process.env.SHELL_DIR || '', 'core', path.basename(new URL(r.request().url()).pathname));
      return r.fulfill({status: 200, contentType: file.endsWith('.css') ? 'text/css' : 'text/javascript', body: fs.existsSync(file) ? fs.readFileSync(file) : ''});
    });
    const page = await ctx.newPage(); page.errors = [];
    page.on('pageerror', e => { if (!/ResizeObserver/.test(e.message)) page.errors.push(e.message); });
    await page.goto(origin + '/'); await page.locator('.u-person', {hasText: 'Busy group 10'}).first().waitFor({timeout: 30000});
    await page.waitForFunction(() => window.MessengerUnified.shareTargetRows().length > 11);
    return page;
  }
  const page = await device();
  const shot = async name => { if (process.env.SHOTS) await page.screenshot({path: path.join(process.env.SHOTS, name + '-' + width + '.png')}); };
  const targets = p => p.evaluate(() => window.MessengerUnified.shareTargetRows());
  const share = item => page.evaluate(i => { window.settled = null; Promise.resolve(window.MessengerUnified.receiveShare(i)).then(v => { window.settled = v; }); }, item);
  const pick = async name => { await page.locator('.u-directory-row', {hasText: name}).first().click(); await sleep(500); };
  const rows = () => page.locator('.u-directory-row strong').allTextContents();
  const draft = () => page.locator('.u-composer textarea').inputValue();

  const first = await targets(page);
  await share({id: 'a', text: REPLY}); await page.locator('.u-directory-row').first().waitFor();
  const listed = await rows(); await sleep(400); await shot('picker');
  if (process.env.LOOK) {
    console.log('published:', first.map(t => t.name).join(', ')); console.log('picker:', listed.slice(0, 12).join(', '));
    await pick('Bob Stone'); await sleep(800); await shot('picked');
    console.log('composer:', JSON.stringify(await draft()), 'sent:', JSON.stringify(await sent()));
    await browser.close(); return;
  }
  // 1. The three people he forwards to come first, in what Wizard gets and in Send to…, before the busy groups.
  assert.deepEqual(first.slice(0, 3).map(t => t.name).sort(), USED);
  assert.ok(first.slice(0, 3).every(t => t.used.length === 3 && t.used.every(Number.isFinite)), JSON.stringify(first.slice(0, 3)));
  assert.match(first[3].name, /^Busy group/); assert.ok(!('used' in first[3])); assert.equal(first.length, 24);
  assert.deepEqual(listed.slice(0, 3).sort(), USED); assert.match(listed[3], /^Busy group 10/);

  // 2. An agent's reply asks first, with the exact words, and goes into a Wizard chat as the agent's.
  const sheet = page.locator('.u-share-agent'), send = sheet.getByRole('button', {name: 'Send', exact: true});
  await pick('Bob Stone'); await sheet.waitFor(); await page.waitForFunction(() => !document.querySelector('.u-share-agent .primary').disabled);
  assert.equal(await sheet.locator('.u-share-words').textContent(), 'hello');
  assert.match(await sheet.locator('.u-share-as').textContent(), /^Sends as Archimedes/);
  await shot('confirm-wizard');
  assert.deepEqual(await sent(), {matrix: [], wizard: []}, 'nothing goes out before Send');
  const fits = await sheet.evaluate(el => el.scrollWidth <= el.clientWidth && el.getBoundingClientRect().bottom <= innerHeight); assert.ok(fits, 'the sheet fits');
  await send.click(); await page.waitForFunction(() => window.settled === true); await sleep(900);
  const out = await sent();
  assert.equal(out.wizard.length, 1); assert.equal(out.matrix.length, 0);
  const [plain, hidden] = out.wizard[0].text.split('\u{E0001}');
  assert.equal(plain, "Archimedes (James's agent):\nhello");
  const field = JSON.parse([...hidden].slice(0, -1).map(c => String.fromCharCode(c.codePointAt(0) - 0xE0000)).join(''));
  assert.equal(field.agent, 'Archimedes'); assert.equal(field.owner_name, 'James');
  await shot('sent-wizard');
  const bubble = page.locator('.u-message', {hasText: 'hello'}).last(); await bubble.waitFor();
  assert.match(await bubble.locator('.u-agent-said').textContent(), /Archimedes · James's agent/); assert.equal(await draft(), '');
  await shot('sent-wizard');

  // A bridged chat shows and gets Messenger's From line.
  await share({id: 'b', text: REPLY}); await pick('Ana Lima'); await sheet.waitFor();
  await page.waitForFunction(() => document.querySelector('.u-share-words')?.textContent === 'From Archimedes\n\nhello');
  await shot('confirm-bridged'); await send.click(); await page.waitForFunction(() => window.settled === true);
  assert.deepEqual((await sent()).matrix.map(m => m.text), ['From Archimedes\n\nhello']);

  // A send that fails keeps the sheet and the words; the next tap sends once.
  await share({id: 'c', text: REPLY}); await pick('Ben Okoro'); await sheet.waitFor(); await page.waitForFunction(() => !document.querySelector('.u-share-agent .primary').disabled);
  await page.route('**/agent-send', r => r.abort(), {times: 1}); await send.click();
  await page.waitForFunction(() => document.querySelector('.u-share-agent #u-error')?.textContent && !document.querySelector('.u-share-agent .primary').disabled);
  assert.equal(await page.evaluate(() => window.settled), null); await send.click(); await page.waitForFunction(() => window.settled === true);
  assert.equal((await sent()).matrix.length, 2);

  // Closing sends nothing. Put in message box is the way to change the words first.
  await share({id: 'd', text: REPLY}); await pick('Ben Okoro'); await sheet.waitFor(); await sheet.getByRole('button', {name: 'Close'}).click();
  await page.waitForFunction(() => window.settled === true);
  await share({id: 'e', text: REPLY, target: st.people['Ben Okoro']}); await sheet.waitFor();
  await sheet.getByRole('button', {name: 'Put in message box'}).click(); await page.waitForFunction(() => window.settled === true); await sleep(800);
  assert.equal(await draft(), REPLY); assert.equal((await sent()).matrix.length, 2, 'nothing more was sent');

  // 3. The owner's own text still lands in the message box, unsent, and that share counts on every device.
  const second = await device();
  await share({id: 'f', text: 'Look at this', url: 'https://example.com/x'}); await pick('Other Person 7'); await sleep(900);
  assert.equal(await draft(), 'Look at this\nhttps://example.com/x'); assert.equal((await sent()).matrix.length, 2); await shot('plain');
  await second.waitForFunction(() => window.MessengerUnified.shareTargetRows()[3]?.name === 'Other Person 7', null, {timeout: 20000});
  const there = await targets(second);
  assert.deepEqual(there.slice(0, 3).map(t => t.name).sort(), USED);
  const count = name => there.find(t => t.name === name).used.length;
  assert.deepEqual([count('Bob Stone'), count('Ana Lima'), count('Ben Okoro'), count('Other Person 7')], [4, 4, 5, 1]);
  assert.deepEqual([...page.errors, ...second.errors], []);
  console.log('ok', width + 'x' + height, process.env.BROWSER || 'chromium'); await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
