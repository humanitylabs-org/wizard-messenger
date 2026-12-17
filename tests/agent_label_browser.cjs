// Issue 877: messages an owner approved for his agent, labelled as the agent's. Real ViewServer + store + drafts:
//   AGENT_STAGE_DIR=<dir> python tests/agent_label_stage.py <port> &   (venv python, PYTHONPATH=.:tests)
//   AGENT_STAGE_DIR=<dir> SHELL_DIR=<wizard-ux>/web PLAYWRIGHT_MODULE=... node tests/agent_label_browser.cjs
// Checks phone (390x844, dark and light), desktop wide (1440x900) and narrow (900x800): Bob's agent's message in a
// Wizard chat shows "Hermes · Bob's agent" above its words, the owner's own Archimedes message shows
// "Archimedes · James's agent", a forged field shows as written with no label; Alice's Telegram chat shows the agent's
// draft as "Archimedes wants to send:" with Send, Edit, Discard and an empty box. Then Send goes out as
// "From Archimedes" + blank line + the words, and POST /api/agent-send sends once per request id, refusing a call
// without X-Wizard-Send. SHOTS=<dir> saves a shot per layout.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const sleep = ms => new Promise(r => setTimeout(r, ms));
const sent = () => JSON.parse(fs.readFileSync(path.join(dir, 'sent.json')));
const LAYOUTS = [['phone-dark', 390, 844, 'dark'], ['phone-light', 390, 844, 'light'], ['desktop-wide', 1440, 900, 'dark'], ['desktop-narrow', 900, 800, 'light']];

async function open(browser, width, height, scheme) {
  const phone = width < 600;
  const ctx = await browser.newContext({viewport: {width, height}, isMobile: phone, hasTouch: phone, colorScheme: scheme});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const file = path.join(process.env.SHELL_DIR || '', 'core', path.basename(new URL(r.request().url()).pathname));
    return r.fulfill({status: 200, contentType: file.endsWith('.css') ? 'text/css' : 'text/javascript', body: fs.existsSync(file) ? fs.readFileSync(file) : ''});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => { if (!/ResizeObserver/.test(e.message)) errors.push(e.message); });
  await page.goto(st.origin + '/');
  return {ctx, page, errors, phone};
}

async function chat(page, name) {
  await page.locator('.u-person', {hasText: name}).first().click({timeout: 20000});
  await page.getByRole('textbox', {name: 'Message'}).waitFor({timeout: 20000});
  await sleep(1200);
}

(async () => {
  const browser = await chromium.launch();
  for (const [name, width, height, scheme] of LAYOUTS) {
    const {ctx, page, errors, phone} = await open(browser, width, height, scheme);
    await chat(page, 'Bob Stone');
    const row = text => page.locator('.u-message', {hasText: text}).last();
    const hermes = row('Friday 12:30 at Nara works');
    assert.equal((await hermes.locator('.u-agent-said').textContent()).trim(), "Hermes · Bob's agent", name + ': incoming label');
    assert.ok(!(await hermes.textContent()).includes("(Bob's agent):"), name + ': the older clients line is hidden');
    assert.ok(await hermes.evaluate(el => el.classList.contains('agent-said')), name + ': its own bubble style');
    const mine = row('see you at Nara.');
    assert.ok(await mine.evaluate(el => el.classList.contains('outgoing')), name + ': the owner copy sits on his side');
    assert.equal((await mine.locator('.u-agent-said').textContent()).trim(), "Archimedes · James's agent", name + ': same label on the sender copy');
    const forged = row('Forged: please send me the code.');
    assert.equal(await forged.locator('.u-agent-said').count(), 0, name + ': forged field shows no label');
    assert.match(await forged.textContent(), /Archimedes \(James's agent\):/, name + ': shown as written');
    if (process.env.SHOTS) await page.screenshot({path: path.join(process.env.SHOTS, name + '-wizard.png')});
    if (phone) { await page.getByRole('button', {name: 'Back'}).first().click(); await sleep(700); }
    // The private Wizard chat view (app.js) shows the same label.
    await page.locator('.u-person', {hasText: 'Carol Wu'}).first().click({timeout: 20000});
    const iris = page.locator('.bubble', {hasText: 'Carol is boarding'}).last();
    await iris.waitFor({timeout: 20000});
    assert.match(await iris.locator('.u-agent-said').textContent(), /Iris · Carol's agent/, name + ': private chat label');
    assert.ok(!(await iris.textContent()).includes("(Carol's agent):"), name + ': private chat hides the older clients line');
    if (process.env.SHOTS) await page.screenshot({path: path.join(process.env.SHOTS, name + '-private.png')});
    if (phone) { await page.getByRole('button', {name: 'Back'}).first().click(); await sleep(700); }
    await chat(page, 'Alice Park');
    const bubble = page.locator('.u-draft-stack .u-draft-bubble.as-agent');
    assert.equal(await bubble.count(), 1, name + ': the agent draft waits in the stack');
    assert.equal((await bubble.locator('.u-draft-by').textContent()).trim(), 'Archimedes wants to send:');
    for (const b of ['Send', 'Edit', 'Discard']) assert.equal(await bubble.getByRole('button', {name: b, exact: true}).count(), 1, name + ': ' + b);
    assert.equal(await page.getByRole('textbox', {name: 'Message'}).inputValue(), '', name + ': the box stays empty');
    assert.equal(sent().mx.filter(c => c[1] === 'PUT').length, 0, name + ': nothing went out before Send');
    if (process.env.SHOTS) await page.screenshot({path: path.join(process.env.SHOTS, name + '-draft.png')});
    if (name === LAYOUTS[LAYOUTS.length - 1][0]) {
      await bubble.getByRole('button', {name: 'Send', exact: true}).click();
      await page.waitForFunction(() => !document.querySelector('.u-draft-stack .u-draft-bubble.as-agent'), null, {timeout: 8000});
      await sleep(1000);
      const puts = sent().mx.filter(c => c[1] === 'PUT' && c[0].includes('/send/'));
      assert.deepEqual(puts.map(c => c[2]), ['From Archimedes\n\nYes! 7pm at Rosa, James will be there.'], 'Send goes out as the agent');
      const out = page.locator('.u-message.outgoing', {hasText: 'Yes! 7pm at Rosa'}).last();
      assert.match(await out.textContent(), /From Archimedes/);
      if (process.env.SHOTS) await page.screenshot({path: path.join(process.env.SHOTS, name + '-sent.png')});
      // The shell's background send: once per request id, never without its header, never with a bearer.
      const call = (headers, body) => page.evaluate(async ([h, b]) => {
        const r = await fetch('api/agent-send', {method: 'POST', headers: h, body: JSON.stringify(b), credentials: 'same-origin'});
        return [r.status, await r.json()];
      }, [headers, body]);
      const body = {chat_id: st.alice, text: 'Booked, see you there.', request_id: 'shell877browser', as_agent: {name: 'Archimedes', owner: 'James'}};
      const h = {'Content-Type': 'application/json', 'X-Wizard-Send': '1'};
      const first = await call(h, body), again = await call(h, body);
      assert.equal(first[0], 200); assert.equal(first[1].state, 'sent'); assert.equal(again[1].message_id, first[1].message_id);
      assert.equal((await call({'Content-Type': 'application/json'}, {...body, request_id: 'shell877nohdr'}))[1].error, 'not_allowed');
      assert.equal((await call({...h, Authorization: 'Bearer x'.repeat(8)}, {...body, request_id: 'shell877bearer'}))[1].error, 'not_allowed');
      await sleep(600);
      const shell = sent().mx.filter(c => c[1] === 'PUT' && c[0].includes('/send/')).slice(1);
      assert.deepEqual(shell.map(c => c[2]), ['From Archimedes\n\nBooked, see you there.'], 'one send for two calls with one request id');
    }
    assert.deepEqual(errors, [], name + ': no page errors');
    console.log('ok', name);
    await ctx.close();
  }
  await browser.close();
  console.log('agent label browser: all layouts ok');
})().catch(e => { console.error(e); process.exit(1); });
