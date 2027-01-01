// Issue 979: search inside a chat, the list search's filters, and shared media, on the real server and store.
// Usage: AGENT_STAGE_DIR=<dir> python tests/search_stage.py <port>   (venv, PYTHONPATH=.:tests; background)
//        AGENT_STAGE_DIR=<dir> SHELL_DIR=<wizard-ux>/web [VIEW=desktop|narrow] [SCHEME=light] node tests/search_chat_browser.cjs
// SHOTS=<dir> saves pictures. NO_HIGHLIGHT=1 runs as a browser without CSS highlights, BROWSER=webkit as Safari.
const engine = require(process.env.PLAYWRIGHT_MODULE || 'playwright')[process.env.BROWSER || 'chromium'];
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const st = JSON.parse(fs.readFileSync(path.join(process.env.AGENT_STAGE_DIR, 'state.json')));
const SIZES = {phone: [390, 844], narrow: [900, 800], desktop: [1440, 900]}, VIEW = process.env.VIEW || 'phone', phone = VIEW === 'phone';
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', 'base64');
const sleep = ms => new Promise(r => setTimeout(r, ms));

(async () => {
  const browser = await engine.launch(process.env.CHROME_PATH ? {executablePath: process.env.CHROME_PATH} : {});
  const [width, height] = SIZES[VIEW];
  const ctx = await browser.newContext({viewport: {width, height}, isMobile: phone, hasTouch: phone, colorScheme: process.env.SCHEME || 'dark', serviceWorkers: 'block'});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  const outside = [];
  await ctx.route('**/*', r => {
    const url = new URL(r.request().url());
    if (url.origin !== st.origin) { outside.push(url.href); return r.abort(); }
    if (url.pathname.startsWith('/wizard-os-home/')) {
      const file = path.join(process.env.SHELL_DIR || '', 'core', path.basename(url.pathname));
      return r.fulfill({status: 200, contentType: file.endsWith('.css') ? 'text/css' : 'text/javascript', body: fs.existsSync(file) ? fs.readFileSync(file) : ''});
    }
    if (url.pathname.startsWith('/api/unified/media/')) return r.fulfill({status: 200, contentType: 'image/png', body: PNG});
    return r.fallback();
  });
  if (process.env.NO_HIGHLIGHT) await ctx.addInitScript(() => { Object.defineProperty(CSS, 'highlights', {value: undefined}); });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const shot = async name => { if (process.env.SHOTS) { await sleep(300); await page.screenshot({path: path.join(process.env.SHOTS, name + '-' + VIEW + '.png')}); } };
  const openChat = async name => { await page.locator('.u-ml-row', {hasText: name}).first().click(); await page.locator('.u-thread-head', {hasText: name}).waitFor(); await page.locator('.u-row').first().waitFor(); await sleep(400); };
  const count = () => page.locator('.u-find-count').textContent();
  const until = async (get, want, what = 'timed out') => { let got; for (let i = 0; i < 60; i++) { got = await get(); if (want instanceof RegExp ? want.test(got) : got === want) return got; await sleep(100); } assert.equal(got, want, what); };
  // The message is on screen, and is the marked one.
  const landed = async id => { await until(() => page.evaluate(id => {
    const el = document.querySelector('[data-id="' + CSS.escape(id) + '"]'), sc = document.querySelector('.u-timeline'); if (!el) return 'not drawn';
    const a = el.getBoundingClientRect(), b = sc.getBoundingClientRect(); return a.top >= b.top - 1 && a.bottom <= b.bottom + 1 ? 'on screen' : 'off screen';
  }, id), 'on screen', id); await sleep(250); return page.evaluate(id => ({around: document.querySelectorAll('.u-row').length, now: !!document.querySelector('.u-found-now[data-id="' + CSS.escape(id) + '"]')}), id); };
  const marked = name => page.evaluate(name => [...(CSS.highlights?.get(name) || [])].map(r => r.toString()), name);

  await page.goto(st.origin + '/'); await page.locator('.u-ml-row').nth(4).waitFor({timeout: 20000}); await sleep(800);
  // 1. Three matches far apart in a 700-message chat: newest first, each in its place.
  await openChat('Mina');
  const draft = page.locator('.u-composer textarea'); await draft.fill('half a thought');
  await page.getByRole('button', {name: 'Search in chat'}).click();
  const input = page.locator('.u-find-input'); await input.pressSequentially('pelican', {delay: 30});
  await until(count, '1 of 3');
  const [oldest, middle, newest] = st.pelicans;
  assert.ok((await landed(newest)).now);
  if (!process.env.NO_HIGHLIGHT) assert.deepEqual(await marked('u-found-now'), ['Pelican']); else assert.equal(await page.locator('.u-found').count(), 1);
  await shot('in-chat');
  await page.getByRole('button', {name: 'Older match'}).click(); await until(count, '2 of 3'); assert.ok((await landed(middle)).now);
  await input.press('Enter'); await until(count, '3 of 3'); const deep = await landed(oldest);
  assert.ok(deep.now && deep.around > 30, 'the history around it is there'); assert.ok(await page.getByRole('button', {name: 'Older match'}).isDisabled());
  await input.press('Shift+Enter'); await until(count, '2 of 3'); await landed(middle);
  // The List: all matches as rows; one tap jumps there.
  await page.locator('.u-find-toggle').click(); const rows = page.locator('.u-find-list .u-result'); assert.equal(await rows.count(), 3);
  assert.deepEqual(await rows.locator('mark').allTextContents(), ['Pelican', 'Pelican', 'Pelican']); await shot('matches-list');
  await rows.nth(2).click(); await until(count, '3 of 3'); await landed(oldest);
  // 6. Back closes the bar, not the chat; the place and the draft stay, the marks go.
  await page.evaluate(() => window.__wizardCloseOverlay());
  assert.equal(await page.locator('.u-find').count(), 0); await landed(oldest); assert.equal(await draft.inputValue(), 'half a thought');
  assert.equal(await page.locator('.u-found-now').count(), 0); assert.deepEqual(await marked('u-found'), []);
  // Ctrl+F opens it, Escape closes it. 2. The start of a word; an accent left out.
  await page.keyboard.press('Control+f'); await input.fill('meet'); await until(count, '1 of 1'); assert.deepEqual(await page.locator('.u-found-now .u-text').allTextContents(), ['The board meetings moved to Thursday, and the café closes early']);
  await input.fill('CAFE'); await until(count, '1 of 1'); await input.fill('zzzz'); await until(count, 'No matches');
  await input.fill('crevasse'); await until(count, '1 of 1'); await page.locator('.u-found-now .u-album').waitFor(); // a caption on an album's second photo
  await page.route('**/api/unified/search?*', r => r.fulfill({status: 400, contentType: 'application/json', body: '{"ok":false,"error":{"code":"synthetic","message":"Synthetic refusal"}}'})); await input.fill('bank'); await until(count, 'Search failed'); await page.unroute('**/api/unified/search?*'); await input.fill('zzzz'); await until(count, 'No matches');
  // 4. A day: its first message.
  const day = Object.keys(st.days).sort()[12], [first, text] = st.days[day];
  await page.getByLabel('Jump to date').fill(day); await landed(first); assert.ok((await page.locator('[data-id="' + first + '"] .u-text').textContent()) === text); await shot('jump-to-date');
  await input.press('Escape'); assert.equal(await page.locator('.u-find').count(), 0); assert.ok(await page.locator('.u-thread-head', {hasText: 'Mina'}).isVisible());
  const leave = async () => { if (phone) await page.getByRole('button', {name: 'Back', exact: true}).click(); await page.locator('.u-ml-row').first().waitFor(); };
  await leave();

  // 3. A group: From one member.
  await openChat('Climbing group'); await page.getByRole('button', {name: 'Chat options'}).click(); await page.getByRole('menuitem', {name: 'Search in chat'}).click();
  await input.fill('rope'); await until(count, '1 of 4');
  await page.locator('.u-find-from').selectOption({label: 'From: Ana Silva'}); await until(count, '1 of 2'); await shot('from-member');
  await page.locator('.u-find-toggle').click(); assert.deepEqual(await rows.locator('strong').allTextContents(), ['Ana Silva', 'Ana Silva']);
  await page.locator('.u-find-from').selectOption('me'); await until(count, '1 of 1'); await page.getByRole('button', {name: 'Close search'}).click();
  // Shared media in the chat's details.
  await page.locator('.u-thread-head .u-who').click(); const tabs = page.locator('.u-shared [role=tab]'); await tabs.first().waitFor();
  assert.deepEqual(await tabs.allTextContents(), ['Photos & videos3', 'Files2', 'Links1', 'Voice1']); assert.equal(await page.locator('.u-shared-tile').count(), 3); await shot('shared-media');
  await tabs.nth(1).click(); assert.match(await page.locator('.u-shared .u-result').first().textContent(), /Campfire song\.mp3/); await page.locator('.u-shared .u-result', {hasText: 'Topo guide.pdf'}).click();
  assert.equal(await page.locator('.u-overlay').count(), 0); await until(() => page.locator('.u-file-name', {hasText: 'Topo guide.pdf'}).isVisible().then(String), 'true');
  await leave();
  // Every network the same: a merged person, a Wizard chat, Thai.
  for (const [name, word, want] of [['Mia', 'violin', '1 of 2'], ['Oscar', 'telesc', '1 of 2'], ['นก', 'กิน', '1 of 1']]) {
    await openChat(name); await page.getByRole('button', {name: 'Search in chat'}).click(); await input.fill(word); await until(count, want, name); await input.press('Escape'); await leave();
  }

  // 5. The list: kinds, a network, days; a result opens in its place and Back keeps the search.
  await page.locator('#unified-inbox button[aria-label="Search"]').click(); const field = page.locator('input.u-search'); await field.fill('lease');
  const results = page.locator('.u-list .u-result'), chip = name => page.locator('.u-search-filters .u-chip', {hasText: name});
  await chip('Files').click(); await results.first().waitFor(); assert.equal(await results.count(), 1); assert.match(await results.first().textContent(), /Lease_agreement-2026\.pdf/); await shot('list-files');
  await results.first().click(); await until(() => page.locator('.u-file-name', {hasText: 'Lease_agreement'}).isVisible().then(String), 'true');
  if (!process.env.NO_HIGHLIGHT) assert.deepEqual(await marked('u-found'), ['Lease']);
  await shot('opened-result');
  if (phone) { await page.getByRole('button', {name: 'Back', exact: true}).click(); await results.first().waitFor(); }
  assert.equal(await field.inputValue(), 'lease'); assert.equal(await chip('Files').getAttribute('aria-pressed'), 'true');
  await chip('All').first().click(); await field.fill('violin'); await until(() => results.count().then(String), '2');
  await page.locator('.u-search-filters .u-chip[data-value=signal]').click(); await until(() => results.count().then(String), '1'); await shot('list-network');
  await page.locator('.u-search-filters .u-chip[data-value=""]').click(); await field.fill('pelican'); await until(() => results.count().then(String), '3');
  const dayOf = n => new Date(Date.now() - n * 864e5).toLocaleDateString('sv');
  await chip('Dates').click(); await page.getByLabel('From date').fill(dayOf(30)); await until(() => results.count().then(String), '2'); await shot('list-dates');
  await page.getByLabel('To date').fill(dayOf(10)); await until(() => results.count().then(String), '1');
  await chip('Dates').click(); await until(() => results.count().then(String), '3');
  await field.fill(''); await chip('Photos & videos').click(); await until(() => results.count().then(String), '5');
  await chip('Chats').click(); await field.fill('mi'); await until(() => page.locator('.u-chat-result').count().then(String), '2'); assert.equal(await results.count(), 0);
  // Closed with a filter on and no words: the next search starts empty.
  await field.fill(''); await chip('Files').click(); await until(() => results.count().then(String), '3');
  await page.getByRole('button', {name: 'Close search'}).click(); await page.locator('#unified-inbox button[aria-label="Search"]').click();
  assert.match(await page.locator('.u-list').textContent(), /Type a name or any words/); assert.equal(await results.count(), 0); assert.equal(await chip('All').first().getAttribute('aria-pressed'), 'true');

  assert.deepEqual(outside, [], '8. nothing left the box'); assert.deepEqual(errors, []);
  console.log('search ok', VIEW); await browser.close();
})().catch(e => { console.error(e); process.exit(1); });
