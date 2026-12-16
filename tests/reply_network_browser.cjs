// Issue 845: a merged chat opens "Replying on <the most secure live network you share>"; the owner's pick sticks.
// On a fresh reply network stage (real ViewServer + UnifiedInbox):
//   AGENT_STAGE_DIR=<dir> python tests/reply_network_stage.py <port>   (background)
//   AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web node tests/reply_network_browser.cjs [shots dir]
// Layouts: phone 390x844, desktop wide 1440x900 and narrow 900x800.
const pw = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR;
if (!dir) { console.error('AGENT_STAGE_DIR is required'); process.exit(2); }
const WEB = process.env.WIZARD_WEB_DIR;
if (!WEB) { console.error('WIZARD_WEB_DIR is required (the shell files Messenger loads)'); process.exit(2); }
const shots = process.argv[2] ? path.resolve(process.argv[2]) : null;
if (shots) fs.mkdirSync(shots, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.png': 'image/png'};
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const WANT = {Mia: 'Wizard', Tom: 'WhatsApp', Sam: 'Signal', Olga: 'WhatsApp', Ned: 'WhatsApp', Pia: 'Telegram'};
const LAYOUTS = [['phone', {width: 390, height: 844}, true], ['wide', {width: 1440, height: 900}, false], ['narrow', {width: 900, height: 800}, false]];

(async () => {
  const browser = await pw.chromium.launch(), out = {};
  const open = async (viewport, mobile) => {
    const ctx = await browser.newContext({viewport, isMobile: mobile, hasTouch: mobile, deviceScaleFactor: 2});
    await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
    await ctx.route('**/wizard-os-home/**', r => {
      const f = path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
      return fs.existsSync(f) ? r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'text/plain', body: fs.readFileSync(f)}) : r.fulfill({status: 404, body: ''});
    });
    const page = await ctx.newPage(), errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await page.goto(st.origin + '/');
    await page.locator('.u-person', {hasText: 'Mia'}).first().waitFor({timeout: 20000});
    await page.waitForTimeout(800);
    return {ctx, page, errors};
  };
  const openChat = async (page, name) => {
    await page.locator('.u-person', {hasText: name}).first().click();
    await page.locator('.u-composer').first().waitFor({timeout: 10000});
    await page.waitForTimeout(500);
  };
  const via = page => page.evaluate(() => { const b = [...document.querySelectorAll('.u-via-pick')].find(x => x.getClientRects().length); return b && !b.hidden ? b.querySelector('strong').textContent : null; });
  const back = async page => { if (await page.evaluate(() => document.documentElement.hasAttribute('data-split'))) await page.keyboard.press('Escape'); else await page.getByRole('button', {name: 'Back', exact: true}).click(); await page.waitForTimeout(400); };
  try {
    for (const [label, viewport, mobile] of LAYOUTS) {
      const {ctx, page, errors} = await open(viewport, mobile);
      const seen = {};
      for (const name of Object.keys(WANT)) { await openChat(page, name); seen[name] = await via(page); if (shots && name === 'Mia') await page.screenshot({path: path.join(shots, 'mia-' + label + '.png')}); await back(page); }
      await openChat(page, 'Una'); seen.Una = await via(page); await back(page);
      out[label] = seen;
      assert.equal(errors.length, 0, errors.join('\n'));
      await ctx.close();
    }
    // Send without touching the picker goes out on the shown network (Tom: WhatsApp).
    const {ctx, page} = await open({width: 390, height: 844}, true);
    await openChat(page, 'Tom');
    await page.locator('.u-composer textarea').first().fill('hello Tom');
    await page.locator('.u-send').first().click();
    await page.waitForTimeout(2500);
    const sends = fs.readFileSync(st.sends, 'utf8').trim().split('\n').filter(Boolean).map(l => JSON.parse(l));
    out.tomSend = sends.filter(s => /send\/m\.room\.message/.test(s.path)).map(s => decodeURIComponent(s.path.split('/')[2]));
    // Picking Telegram from "Replying on ▾" sticks on reopen and after a reload (another device).
    await page.locator('.u-via-pick').first().click();
    await page.getByRole('menuitem', {name: /^Telegram/}).first().click();
    await page.waitForTimeout(800);
    out.tomPicked = await via(page);
    await back(page); await openChat(page, 'Tom'); out.tomReopen = await via(page);
    await ctx.close();
    const fresh = await open({width: 1440, height: 900}, false);
    await openChat(fresh.page, 'Tom'); out.tomReload = await via(fresh.page);
    // Replying to a message switches to that message's network (Mia: the Telegram line) and saves nothing.
    await openChat(fresh.page, 'Mia');
    const line = fresh.page.locator('.u-message', {hasText: 'on telegram'}).first();
    await line.click({button: 'right'});
    await fresh.page.getByRole('menuitem', {name: /^Reply/}).first().click();
    await fresh.page.waitForTimeout(500);
    out.miaReply = await via(fresh.page);
    if (shots) await fresh.page.screenshot({path: path.join(shots, 'mia-reply-wide.png')});
    await fresh.ctx.close();
    const again = await open({width: 390, height: 844}, true);
    await openChat(again.page, 'Mia'); out.miaAfterReply = await via(again.page);
    await again.ctx.close();
  } finally { await browser.close(); console.log(JSON.stringify(out, null, 1)); }
  for (const [label] of LAYOUTS) for (const [name, net] of Object.entries(WANT)) assert.equal(out[label][name], net, label + ' ' + name);
  for (const [label] of LAYOUTS) assert.equal(out[label].Una, null, 'unmerged chat has no Replying on');
  assert.deepEqual(out.tomSend, ['!tom-wa']);
  assert.equal(out.tomPicked, 'Telegram'); assert.equal(out.tomReopen, 'Telegram'); assert.equal(out.tomReload, 'Telegram');
  assert.equal(out.miaReply, 'Telegram'); assert.equal(out.miaAfterReply, 'Wizard');
  console.log('reply network: all asks hold');
})().catch(e => { console.error(e); process.exit(1); });
