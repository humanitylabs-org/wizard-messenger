// Issue 858: a merged chat replies where you last talked while the conversation is live (newest message under 3 days),
// then falls back to the most secure network (#845). On a fresh reply network stage (real ViewServer + UnifiedInbox):
//   AGENT_STAGE_DIR=<dir> python tests/reply_network_stage.py <port>   (background)
//   AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web node tests/reply_live_browser.cjs [shots dir]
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
const WANT = {Lia: 'WhatsApp', Max: 'Wizard', Sid: 'WhatsApp', Nia: 'Signal', Pam: 'Telegram'};
const LAYOUTS = [['phone', {width: 390, height: 844}, true], ['wide', {width: 1440, height: 900}, false], ['narrow', {width: 900, height: 800}, false]];
const arrive = (network, room, name) => fs.appendFileSync(path.join(dir, 'arrive.jsonl'), JSON.stringify({network, room, name}) + '\n');
const sends = () => fs.readFileSync(st.sends, 'utf8').trim().split('\n').filter(Boolean).map(l => JSON.parse(l))
  .filter(s => /send\/m\.room\.message/.test(s.path)).map(s => decodeURIComponent(s.path.split('/')[2]));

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
    await page.locator('.u-person', {hasText: 'Lia'}).first().waitFor({timeout: 20000});
    await page.waitForTimeout(800);
    return {ctx, page, errors};
  };
  const openChat = async (page, name) => {
    await page.locator('.u-person', {hasText: name}).first().click();
    await page.locator('.u-composer').first().waitFor({timeout: 10000});
    await page.waitForTimeout(700);
  };
  const via = page => page.evaluate(() => { const b = [...document.querySelectorAll('.u-via-pick')].find(x => x.getClientRects().length); return b && !b.hidden ? b.querySelector('strong').textContent : null; });
  const back = async page => { if (await page.evaluate(() => document.documentElement.hasAttribute('data-split'))) await page.keyboard.press('Escape'); else await page.getByRole('button', {name: 'Back', exact: true}).click(); await page.waitForTimeout(400); };
  const pick = async (page, net) => { await page.locator('.u-via-pick').first().click(); await page.getByRole('menuitem', {name: new RegExp('^' + net)}).first().click(); await page.waitForTimeout(800); };
  try {
    // 1, 3, 5 and the saved pick: how each chat opens, in every layout.
    for (const [label, viewport, mobile] of LAYOUTS) {
      const {ctx, page, errors} = await open(viewport, mobile);
      const seen = {};
      for (const name of Object.keys(WANT)) { await openChat(page, name); seen[name] = await via(page); if (shots && name === 'Lia') await page.screenshot({path: path.join(shots, 'lia-' + label + '.png')}); await back(page); }
      out[label] = seen;
      assert.equal(errors.length, 0, errors.join('\n'));
      await ctx.close();
    }
    // 1, 2: a send without touching the picker goes to Lia's WhatsApp room; reopening (and another device) stays there.
    const phone = await open({width: 390, height: 844}, true);
    await openChat(phone.page, 'Lia');
    await phone.page.locator('.u-composer textarea').first().fill('hello Lia');
    await phone.page.locator('.u-send').first().click();
    await phone.page.waitForTimeout(2500);
    out.liaSend = sends();
    await back(phone.page); await openChat(phone.page, 'Lia'); out.liaReopen = await via(phone.page); await back(phone.page);
    // 4: pick Signal for Sid mid-conversation: reopen keeps Signal; a new WhatsApp message from him moves it back.
    await openChat(phone.page, 'Sid'); await pick(phone.page, 'Signal'); out.sidPicked = await via(phone.page);
    await back(phone.page); await openChat(phone.page, 'Sid'); out.sidReopen = await via(phone.page); await back(phone.page);
    const other = await open({width: 1440, height: 900}, false);
    await openChat(other.page, 'Lia'); out.liaReload = await via(other.page);
    await openChat(other.page, 'Sid'); out.sidReload = await via(other.page);
    await other.ctx.close();
    arrive('whatsapp', '!sid-wa', 'Sid');
    await phone.page.waitForTimeout(3000);
    await openChat(phone.page, 'Sid'); out.sidAfterNew = await via(phone.page);
    if (shots) await phone.page.screenshot({path: path.join(shots, 'sid-after-new-phone.png')});
    await back(phone.page);
    // 7: Edit contact's automatic Reply on option.
    await openChat(phone.page, 'Max');
    await phone.page.locator('.u-who').first().click();
    await phone.page.waitForTimeout(600);
    out.autoOption = await phone.page.evaluate(() => [...document.querySelectorAll('select option')].find(o => o.value === '' && /secure/.test(o.textContent))?.textContent || null);
    if (shots) await phone.page.screenshot({path: path.join(shots, 'edit-contact-phone.png')});
    assert.equal(phone.errors.length, 0, phone.errors.join('\n'));
    await phone.ctx.close();
    const fresh = await open({width: 900, height: 800}, false);
    await openChat(fresh.page, 'Sid'); out.sidAfterNewReload = await via(fresh.page);
    await fresh.ctx.close();
  } finally { await browser.close(); console.log(JSON.stringify(out, null, 1)); }
  for (const [label] of LAYOUTS) for (const [name, net] of Object.entries(WANT)) assert.equal(out[label][name], net, label + ' ' + name);
  assert.deepEqual(out.liaSend, ['!lia-wa']);
  assert.equal(out.liaReopen, 'WhatsApp'); assert.equal(out.liaReload, 'WhatsApp');
  assert.equal(out.sidPicked, 'Signal'); assert.equal(out.sidReopen, 'Signal'); assert.equal(out.sidReload, 'Signal');
  assert.equal(out.sidAfterNew, 'WhatsApp'); assert.equal(out.sidAfterNewReload, 'WhatsApp');
  assert.equal(out.autoOption, 'Where you last talked, else most secure');
  console.log('reply live: all asks hold');
})().catch(e => { console.error(e); process.exit(1); });
