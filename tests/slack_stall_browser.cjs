// Issue 562: Slack messages stop reaching Messenger (missed during an update, nothing new since).
// Runs Messenger (tests/slack_stall_stage.py: real ViewServer + ConnectorInbox) on tests/slack_rig/rig.py: a real Synapse
// and the real mautrix-slack image from runtipi/docker-compose.yml, with a stand-in Slack. As the owner, at phone size:
//  1. Bob's Slack DM shows in Messenger's Slack chat within seconds; Settings shows Slack connected.
//  2. An update: Messenger is stopped, Bob writes, and Slack's first answer at start-up fails a few times (a dropped
//     connection). While it retries Settings says Slack is Reconnecting; then the message from the update arrives, and
//     a new one after it arrives live.
//  3. Slack's live socket drops for 15 s while Bob writes: that message arrives once it is back.
//  4. Slack answers start-up with an error the bridge can't retry: Settings says Not receiving, with the bridge's reason.
//  5. The bridge keeps its warnings (not only errors) in its capped log file; its container log has errors only.
// RIG_ROOT=<empty dir> WIZARD_WEB_DIR=<wizard-ux>/web PLAYWRIGHT_MODULE=<playwright> PYTHON=<venv python> \
//   node tests/slack_stall_browser.cjs [shots dir]
// BRIDGE_IMAGE=<image> overrides the recipe's Slack image; REPO_DIR=<checkout> runs that checkout's Messenger code;
// NO_ASSERT=1 reports without failing (for a before run on main).
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {execFileSync, spawn} = require('node:child_process');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const here = path.join(__dirname, '..');
const repo = path.resolve(process.env.REPO_DIR || here);
const PY = process.env.PYTHON || 'python3';
const ROOT = path.resolve(process.env.RIG_ROOT || assert.fail('RIG_ROOT (an empty dir) is required'));
const WEB = process.env.WIZARD_WEB_DIR || assert.fail('WIZARD_WEB_DIR (wizard-ux/web) is required');
const out = path.resolve(process.argv[2] || path.join(ROOT, 'shots')); fs.mkdirSync(out, {recursive: true});
const IMAGE = process.env.BRIDGE_IMAGE || fs.readFileSync(path.join(repo, 'runtipi/docker-compose.yml'), 'utf8').match(/image: (dock\.mau\.dev\/mautrix\/slack@sha256:[0-9a-f]{64})/)[1];
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};
const failures = [];
const check = (ok, what) => { console.log((ok ? 'ok   ' : 'FAIL ') + what); if (!ok) failures.push(what); };
const data = path.join(ROOT, 'data');
const rig = (...a) => JSON.parse(execFileSync(PY, [path.join(here, 'tests/slack_rig/rig.py'), ...a], {cwd: here, env: {...process.env, SRC: repo}, encoding: 'utf8', timeout: 300000}).trim().split('\n').pop());
const sleep = ms => new Promise(r => setTimeout(r, ms));

(async () => {
  console.log('bridge image', IMAGE, 'code', repo);
  rig('down'); fs.rmSync(data, {recursive: true, force: true});
  rig('up', IMAGE, data); rig('login', data);
  const stageDir = path.join(ROOT, 'stage');
  const stage = spawn(PY, [path.join(here, 'tests/slack_stall_stage.py'), '18562'], {cwd: repo, stdio: ['ignore', 'pipe', 'inherit'],
    env: {...process.env, RIG_ROOT: data, AGENT_STAGE_DIR: stageDir, REPO_DIR: repo, PYTHONPATH: `${repo}:${path.join(repo, 'tests')}:${path.join(here, 'tests')}`}});
  await new Promise((resolve, reject) => { stage.stdout.on('data', d => /^ready$/m.test(String(d)) && resolve()); stage.once('exit', c => reject(new Error('stage exited ' + c))); });
  const st = JSON.parse(fs.readFileSync(path.join(stageDir, 'state.json')));
  const browser = await chromium.launch();
  const ctx = await browser.newContext({viewport: {width: 412, height: 860}, deviceScaleFactor: 2, isMobile: true, hasTouch: true, colorScheme: 'dark'});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const f = path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
    if (!fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
    return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
  });
  await ctx.addInitScript(() => {
    const mark = () => { const r = document.documentElement; if (!r) return false; r.dataset.wzHosted = ''; r.dataset.colorScheme = 'dark'; return true; };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  async function home() {
    await page.goto(st.origin + '/');
    await page.locator('.u-person, .u-timeline').first().waitFor({timeout: 30000});
    // A reload reopens the last chat on a phone: go Back to the list.
    if (await page.locator('.u-timeline:visible').count()) await page.getByRole('button', {name: 'Back'}).first().tap();
    await page.locator('.u-person').first().waitFor({timeout: 30000});
    await page.waitForTimeout(800);
  }
  // Every message text in Messenger's Slack chat with Bob, as the owner sees it.
  async function chat(words = []) {
    await home();
    const row = page.locator('.u-person', {hasText: /Bob|Slack/}).first();
    if (!await row.waitFor({timeout: 20000}).then(() => true, () => false)) {
      await page.screenshot({path: path.join(out, 'no-slack-chat.png')});
      return 'no Slack chat in the list: ' + (await page.locator('.u-person').allInnerTexts()).join(' / ');
    }
    await row.tap();
    await page.locator('.u-timeline').waitFor({timeout: 15000});
    await page.waitForFunction(w => w.every(x => document.querySelector('.u-timeline')?.innerText.includes(x)), words, {timeout: 15000}).catch(() => {});
    return page.locator('.u-timeline').innerText();
  }
  // The words show in Messenger's Slack chat within `seconds` (the inbox is reloaded until they do).
  async function arrives(words, seconds) {
    const end = Date.now() + seconds * 1000;
    let text = '';
    while (Date.now() < end) {
      text = await chat(words);
      if (words.every(w => text.includes(w))) return true;
      await sleep(2000);
    }
    console.log('   chat shows: ' + text.replace(/\s+/g, ' ').slice(-300) + ' | Matrix has: ' + JSON.stringify(rig('texts', data)));
    return false;
  }
  async function settings(shot) {
    await home();
    const gear = page.locator('.u-settings-btn:visible');
    if (await gear.count()) await gear.first().tap();
    else { await page.locator('.u-hc-more:visible, .u-inbox-more:visible').first().tap(); await page.getByRole('menuitem', {name: /^Settings/}).first().tap(); }
    const tile = page.locator('.u-sheet .c-tile[data-network="slack"], .u-sheet .c-row[data-network="slack"]').first();
    await tile.waitFor({timeout: 15000});
    await page.waitForTimeout(500);
    const said = {text: (await tile.innerText()).replace(/\s+/g, ' '), label: await tile.getAttribute('aria-label') || '', warn: await tile.locator('.warn, .c-tile-dot.warn').count() > 0 || /c-warn/.test(await tile.getAttribute('class'))};
    if (shot) await page.screenshot({path: path.join(out, shot)});
    return said;
  }
  try {
    // 1. Live.
    rig('send', 'Live message 1');
    check(await arrives(['Live message 1'], 30), '1. Bob\'s live Slack message shows in Messenger');
    let s = await settings('1-connected-settings.png');
    check(!s.warn, '1. Settings: Slack connected ' + JSON.stringify(s));
    await page.screenshot({path: path.join(out, '1-connected.png')});

    // 2. Update: stopped, a message comes in, Slack's first answers at start-up fail (a dropped connection).
    rig('stop');
    rig('send', 'Sent during the update');
    rig('fail', 'client.userBoot', '4', 'reset');
    rig('start', IMAGE, data);
    await sleep(3000);
    console.log('   bridge says', JSON.stringify(rig('whoami', data)));
    s = await settings('2-retrying-settings.png');
    check(/Reconnecting/.test(s.text) && /retrying|by itself/i.test(s.label), '2. while Slack is retrying, Settings says Reconnecting ' + JSON.stringify(s));
    check(await arrives(['Sent during the update'], 120), '2. the message sent during the update arrives once Slack answers');
    rig('send', 'Live after the update');
    check(await arrives(['Live after the update'], 30), '2. a new message after the update arrives live');
    await page.screenshot({path: path.join(out, '2-after-update-chat.png')});
    console.log('   bridge says', JSON.stringify(rig('whoami', data)));

    // 3. Slack's socket drops for 15 s while Bob writes.
    rig('drop', '15');
    rig('send', 'Sent while the connection dropped');
    check(await arrives(['Sent while the connection dropped'], 90), '3. the message sent while the connection dropped arrives after it reconnects');
    await page.screenshot({path: path.join(out, '3-after-drop-chat.png')});

    // 4. Slack answers start-up with an error the bridge does not retry.
    rig('stop');
    rig('fail', 'client.userBoot', '1', 'odd');
    rig('start', IMAGE, data);
    await sleep(3000);
    console.log('   bridge says', JSON.stringify(rig('whoami', data)));
    s = await settings('4-not-receiving-settings.png');
    check(/Not receiving/.test(s.text) && /Unknown error from Slack/.test(s.label), '4. Settings: Slack Not receiving, with the bridge\'s reason ' + JSON.stringify(s));
    await page.locator('.u-sheet [data-network="slack"]').first().tap();
    const card = page.locator('.u-sheet .c-card[data-network="slack"]');
    await card.waitFor({timeout: 10000}).catch(() => {});
    const cardText = await card.innerText().catch(() => '');
    check(/Not receiving/.test(cardText) && /Sign in again/.test(cardText), '4. Slack card: Not receiving, the reason and how to restart it');
    await page.screenshot({path: path.join(out, '4-not-receiving-card.png')});

    // 5. Logs.
    const file = fs.readFileSync(path.join(data, 'slack/logs/wizard-errors.log'), 'utf8').trim().split('\n').filter(Boolean).map(l => JSON.parse(l));
    check(file.some(l => l.level === 'warn'), '5. the capped bridge log file keeps warnings (' + file.filter(l => l.level === 'warn').map(l => l.message).slice(0, 3).join(' | ') + ')');
    check(!file.some(l => /Sent during|Live message|connection dropped/.test(JSON.stringify(l))), '5. no message text in the bridge log file');
    const stdout = execFileSync('docker', ['logs', 'slack-562'], {encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe']});
    check(!/"level":"warn"/.test(stdout), '5. the container log keeps errors only');
    check(!errors.length, 'no page errors ' + JSON.stringify(errors));
  } finally {
    await browser.close(); stage.kill();
    if (!process.env.KEEP_RIG) rig('down');
  }
  if (failures.length && !process.env.NO_ASSERT) { console.error(failures.length + ' failed'); process.exit(1); }
  console.log('shots in ' + out);
})().catch(e => { console.error(e); try { rig('down'); } catch {} process.exit(1); });
