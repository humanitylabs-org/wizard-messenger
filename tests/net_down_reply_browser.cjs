// Issue 945: in a merged chat the "isn't working right now, messages won't be delivered" bar names only the network
// the reply goes out on. Staged by tests/bridge_refused_stage.py (Rob: one person on Telegram + Instagram; Ana:
// Instagram only; Zoe: Telegram only), with Instagram refusing the account.
//  1. Rob's chat, replying on Telegram: no warning bar, only the quiet line "Instagram isn’t working right now ·
//     replies go by Telegram".
//  2. Picking Instagram in "Replying on ▾" brings the warning bar back at once; picking Telegram again removes it.
//  3. Replying to Rob's Instagram message (the composer moves to Instagram) shows the warning bar too.
//  4. Single-network chats are unchanged: Ana (Instagram) has the warning bar, Zoe (Telegram) nothing.
// Phone (390x844), desktop wide (1440x900) and narrow (900x800).
// AGENT_STAGE_DIR=<dir> python tests/bridge_refused_stage.py <port> &
// AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web node tests/net_down_reply_browser.cjs [shots dir]
// NO_ASSERT=1 prints what happened without failing (for a before run).
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR; assert.ok(dir, 'AGENT_STAGE_DIR is required');
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const shots = process.argv[2] ? path.resolve(process.argv[2]) : ''; if (shots) fs.mkdirSync(shots, {recursive: true});
const WEB = process.env.WIZARD_WEB_DIR; assert.ok(WEB, 'WIZARD_WEB_DIR (wizard-ux/web) is required');
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};
const WARN = 'Instagram isn’t working right now, messages won’t be delivered';
const QUIET = 'Instagram isn’t working right now · replies go by Telegram';
const LAYOUTS = [['phone', {width: 390, height: 844}, true], ['wide', {width: 1440, height: 900}, false], ['narrow', {width: 900, height: 800}, false]];
const failures = [];
const check = (ok, what) => { console.log((ok ? 'ok   ' : 'FAIL ') + what); if (!ok) failures.push(what); };

function refuse(minutes) {
  // mautrix-meta's own refusal lines, as tests/network_warnings_browser.cjs writes them.
  const now = Date.now(), lines = [];
  for (let i = 0; i < minutes * 2; i++) {
    const t = new Date(now - (minutes * 60 - i * 30) * 1000).toISOString().replace('Z', '123456Z');
    lines.push(JSON.stringify({level: 'error', stream_id: 1, error: `failed to get thread info for 34028236684171${1000 + i % 5}: 1357031: The content you requested cannot be displayed right now`, time: t, message: 'Failed to handle frame'}));
  }
  fs.mkdirSync(path.dirname(st.instagram_log), {recursive: true});
  fs.appendFileSync(st.instagram_log, lines.join('\n') + '\n');
}

// What the chat shows above the timeline: {text, warn} of the visible bar, or text '' when there is none.
const bar = page => page.evaluate(() => {
  const b = [...document.querySelectorAll('.u-net-down')].find(x => x.isConnected && !x.hidden && x.getClientRects().length);
  return b ? {text: b.textContent, warn: !b.classList.contains('quiet'), bg: getComputedStyle(b).backgroundColor} : {text: ''};
});

(async () => {
  refuse(8);
  const browser = await chromium.launch();
  try {
    for (const [label, viewport, mobile] of LAYOUTS) {
      const ctx = await browser.newContext({viewport, deviceScaleFactor: 2, isMobile: mobile, hasTouch: mobile, colorScheme: 'dark'});
      await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
      await ctx.route('**/wizard-os-home/**', r => {
        const f = path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
        return fs.existsSync(f) ? r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'text/plain', body: fs.readFileSync(f)}) : r.fulfill({status: 404, body: ''});
      });
      const page = await ctx.newPage(), errors = [];
      page.on('pageerror', e => errors.push(e.message));
      await page.goto(st.origin + '/');
      await page.locator('.u-person', {hasText: 'Rob'}).first().waitFor({timeout: 20000});
      await page.waitForTimeout(1200);
      const open = async name => {
        await page.locator('.u-person', {hasText: name}).first().click();
        await page.locator('.u-composer').first().waitFor({timeout: 15000});
        await page.waitForTimeout(1500);
      };
      const back = async () => {
        if (await page.evaluate(() => document.documentElement.hasAttribute('data-split'))) await page.keyboard.press('Escape');
        else await page.getByRole('button', {name: 'Back', exact: true}).filter({visible: true}).first().click();
        await page.waitForTimeout(600);
      };
      const pick = async net => {
        await page.locator('.u-via-pick').filter({visible: true}).first().click();
        await page.getByRole('menuitem', {name: new RegExp('^' + net)}).first().click();
        await page.waitForTimeout(300);
      };
      await open('Rob');
      let b = await bar(page);
      check(b.text === QUIET && !b.warn, label + ' 1. Rob on Telegram: quiet line only: ' + JSON.stringify(b));
      if (shots) await page.screenshot({path: path.join(shots, 'rob-telegram-' + label + '.png')});
      await pick('Instagram');
      b = await bar(page);
      check(b.text === WARN && b.warn, label + ' 2. Rob picked Instagram: warning bar: ' + JSON.stringify(b));
      if (shots) await page.screenshot({path: path.join(shots, 'rob-instagram-' + label + '.png')});
      await pick('Telegram');
      b = await bar(page);
      check(b.text === QUIET && !b.warn, label + ' 2. Rob picked Telegram again: quiet line: ' + JSON.stringify(b));
      const line = page.locator('.u-message', {hasText: 'on instagram'}).filter({visible: true}).first();
      await line.click({button: 'right'});
      await page.getByRole('menuitem', {name: /^Reply/}).first().click();
      await page.waitForTimeout(400);
      b = await bar(page);
      check(b.text === WARN && b.warn, label + ' 3. replying to the Instagram message: warning bar: ' + JSON.stringify(b));
      await back();
      await open('Ana');
      b = await bar(page);
      check(b.text === WARN && b.warn, label + ' 4. Ana (Instagram only): warning bar unchanged: ' + JSON.stringify(b));
      await back();
      await open('Zoe');
      b = await bar(page);
      check(b.text === '', label + ' 4. Zoe (Telegram only): no bar: ' + JSON.stringify(b));
      check(!errors.length, label + ' no page errors ' + JSON.stringify(errors));
      await ctx.close();
    }
  } finally { await browser.close(); }
  if (failures.length && !process.env.NO_ASSERT) { console.error(failures.length + ' failed'); process.exit(1); }
  if (shots) console.log('shots in ' + shots);
})().catch(e => { console.error(e); process.exit(1); });
