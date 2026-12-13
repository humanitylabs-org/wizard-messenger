// Issue 781: several own reactions where the chat's network allows them (the bridge's room features
// `reaction_count`: Telegram Premium 3, free 1). On a fresh pickers stage (real ViewServer + UnifiedInbox, one
// Telegram chat Zoe, one WhatsApp chat Bram):
//   - Zoe's room says reaction_count 3: 👍, ❤️, 😂 from the quick row all stay on the bubble, highlighted as mine,
//     nothing is taken back; a 4th (😮) replaces only the oldest (👍); the quick row highlights every own one;
//     picking ❤️ again removes only ❤️;
//   - Bram's WhatsApp room publishes no limit: WhatsApp allows one, so ❤️ replaces 👍 as before.
// Run (fresh stage per viewport):
//   AGENT_STAGE_DIR=<dir> python tests/pickers_stage.py <port>   (background)
//   AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web VIEWPORT=phone|desktop node tests/multi_reactions_browser.cjs
// SHOTS=<dir> writes screenshots.
const pw = require(process.env.PLAYWRIGHT_MODULE || 'playwright'), engine = pw[process.env.BROWSER || 'chromium'];
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR;
if (!dir) { console.error('AGENT_STAGE_DIR is required'); process.exit(2); }
const WEB = process.env.WIZARD_WEB_DIR;
if (!WEB) { console.error('WIZARD_WEB_DIR is required (the shared emoji set)'); process.exit(2); }
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const SHOTS = process.env.SHOTS; if (SHOTS) fs.mkdirSync(SHOTS, {recursive: true});
const PHONE = (process.env.VIEWPORT || 'desktop') === 'phone';
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png'};
fs.writeFileSync(path.join(dir, 'features.json'), JSON.stringify({'!zoe': [{type: 'com.beeper.room_features',
  state_key: 'fi.mau.telegram://telegram/9', content: {id: 'x', reaction: 2, reaction_count: 3, custom_emoji_reactions: true}}]}));
const sends = () => fs.readFileSync(st.sends, 'utf8').split('\n').filter(Boolean).map(l => JSON.parse(l));
const reactionSends = () => sends().filter(x => /\/send\/m\.reaction\//.test(x.path));
const redacts = () => sends().filter(x => /\/redact\//.test(x.path));

(async () => {
  const browser = await engine.launch();
  const ctx = await browser.newContext(PHONE ? {viewport: {width: 412, height: 860}, isMobile: true, hasTouch: true, deviceScaleFactor: 2} : {viewport: {width: 1280, height: 860}});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const f = path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
    return fs.existsSync(f) ? r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'text/plain', body: fs.readFileSync(f)}) : r.fulfill({status: 404, body: ''});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const tap = loc => PHONE ? loc.tap() : loc.click();
  const shot = async name => { if (SHOTS) await page.screenshot({path: path.join(SHOTS, name + '.png')}); };
  async function openChat(name) {
    if (PHONE && await page.locator('.u-thread-body').count()) { await page.evaluate(() => window.MessengerUnified.back()); await page.waitForTimeout(400); }
    await tap(page.locator('.u-person', {hasText: name}).first());
    await page.locator('.u-thread-body .u-message').first().waitFor();
    await page.waitForTimeout(500);
  }
  async function openMenu() {
    const bubble = page.locator('.u-thread-body .u-message').first();
    if (PHONE) await bubble.tap(); else await bubble.click({button: 'right'});
    await page.locator('.u-menu .u-quick').waitFor({timeout: 5000});
    await page.waitForTimeout(400); // the chat's reaction rules arrive
  }
  async function react(key) {
    await openMenu();
    await tap(page.locator('.u-menu .u-quick .u-qr-btn:not(.more)', {hasText: key}).first());
    await page.waitForTimeout(700);
  }
  const chips = () => page.$$eval('.u-thread-body .u-reactions .u-react', bs => bs.map(b => b.getAttribute('aria-label').split(',')[0] + (b.classList.contains('mine') ? '*' : '')));
  const bare = k => k.replace(/\uFE0F/g, '');
  const sameSet = (a, b, msg) => assert.deepEqual([...a].map(bare).sort(), [...b].map(bare).sort(), msg);

  await page.goto(st.origin + '/');
  await page.locator('.u-person').first().waitFor({timeout: 20000});

  // Telegram Premium: three own reactions at once.
  await openChat('Zoe');
  for (const k of ['👍', '❤️', '😂']) await react(k);
  await shot('premium-bubble');
  sameSet(await chips(), ['👍*', '❤️*', '😂*'], 'all three stay, each mine');
  assert.equal(reactionSends().length, 3); assert.equal(redacts().length, 0, 'nothing taken back');
  await openMenu();
  const lit = await page.$$eval('.u-menu .u-quick .u-qr-btn.mine', bs => bs.map(b => b.textContent));
  sameSet(lit, ['👍', '❤️', '😂'], 'the quick row highlights every own reaction');
  await shot('premium-three');
  await page.evaluate(() => window.MessengerUnified.back()); await page.waitForTimeout(300);
  console.log('ok three own reactions kept and highlighted');

  // At the limit the oldest is replaced, never all of them.
  await react('😮');
  sameSet(await chips(), ['❤️*', '😂*', '😮*'], 'the 4th replaces only the oldest');
  assert.equal(redacts().length, 1, 'one taken back');
  // Picking an own one again removes only that one.
  await react('❤️');
  sameSet(await chips(), ['😂*', '😮*'], 'only ❤️ removed');
  assert.equal(redacts().length, 2);
  await shot('premium-after');
  console.log('ok oldest replaced at the limit; own one removed alone');

  // (A free Telegram account, reaction_count 1, is covered by tests/test_full_reactions.py: the box keeps a room's
  // rules for five minutes, so this stage can't switch them mid-run.)
  // WhatsApp, no limit published: one reaction per person, as before.
  await openChat('Bram');
  await react('👍'); await react('❤️');
  sameSet(await chips(), ['❤️*'], 'WhatsApp: the new one replaces the old one');
  await shot('whatsapp-one');
  console.log('ok WhatsApp keeps one reaction');

  assert.deepEqual(errors.filter(e => !/ResizeObserver loop/.test(e)), []);
  await browser.close();
  console.log('PASS', PHONE ? 'phone' : 'desktop');
})().catch(e => { console.error(e); process.exit(1); });
