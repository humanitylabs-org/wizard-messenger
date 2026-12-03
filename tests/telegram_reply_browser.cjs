// Issue 603: tapping Reply on an incoming Telegram message on the Android phone app restarted WizardOS.
// Real ViewServer + real unified store with every Telegram message kind (tests/telegram_reply_stage.py). On a phone
// (412 px, touch, the Android app's user agent, CPU slowed down 4x) it opens Reply on every message from the message
// menu (a tap on the bubble) and by swiping it right, with the phone keyboard coming up (the page shrinks like the
// app's adjustResize window), and checks: no page error, the reply bar quotes the message, no main-thread task over
// LONG_TASK_MS, the JS heap stays bounded, and a reply really goes out quoting the message.
// Last, the cause James's phone hit: the phone app's own "page ignored taps" check (wizard-ux android TapWatch, run
// from SHELL_DIR/../android) over Messenger framed like the phone shell frames an app: the keyboard Reply brings up
// must not make the taps just made below it count as ignored (three of those rebuild the page: the restart).
// AGENT_STAGE_DIR=<dir> python3 tests/telegram_reply_stage.py <port> &  then
// SHELL_DIR=<wizard-ux>/web PLAYWRIGHT_MODULE=... node tests/telegram_reply_browser.cjs [outdir]
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path');
const dir = process.env.AGENT_STAGE_DIR;
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const out = path.resolve(process.argv[2] || dir); fs.mkdirSync(out, {recursive: true});
const WEB = process.env.SHELL_DIR;
const LONG_TASK_MS = +(process.env.LONG_TASK_MS || 1000);
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};
const UA = 'Mozilla/5.0 (Linux; Android 15; SM-S938B Build/AP3A; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/131.0.0.0 Mobile Safari/537.36 WizardOS-Android/0.10.101';
const W = 412, H = 915, KEYBOARD = 340;

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({viewport: {width: W, height: H}, deviceScaleFactor: 2.6, isMobile: true, hasTouch: true, userAgent: UA});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const u = new URL(r.request().url());
    if (!WEB) return r.fulfill({status: 404, body: ''});
    const f = path.join(WEB, u.pathname.replace(/^\/wizard-os-home\//, ''));
    if (!fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
    return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
  });
  await ctx.addInitScript(() => {
    window.__long = [];
    try { new PerformanceObserver(l => { for (const e of l.getEntries()) window.__long.push(Math.round(e.duration)); }).observe({type: 'longtask', buffered: true}); } catch {}
  });
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('crash', () => errors.push('PAGE CRASHED'));
  const cdp = await ctx.newCDPSession(page);
  await page.goto(st.origin + '/');
  await page.locator('.u-person').first().waitFor({timeout: 30000});
  await cdp.send('Emulation.setCPUThrottlingRate', {rate: +(process.env.CPU_SLOWDOWN || 4)});
  const heap = async () => (await cdp.send('Runtime.getHeapUsage')).usedSize / 1048576;
  let failed = 0;
  const check = (ok, what) => { console.log((ok ? 'ok   ' : 'FAIL ') + what); if (!ok) failed++; };
  const touch = async (type, x, y) => cdp.send('Input.dispatchTouchEvent', {type, touchPoints: type === 'touchEnd' ? [] : [{x, y}]});
  // The phone keyboard: the app's window is adjustResize, so the page gets shorter while the box has focus.
  const keyboard = async up => { await page.setViewportSize({width: W, height: up ? H - KEYBOARD : H}); await page.waitForTimeout(150); };
  const bar = page.locator('.u-composer .u-quote.in-bar');
  const cancelReply = async () => { await page.locator('.u-composer .u-bar').getByRole('button', {name: 'Cancel'}).tap(); await bar.waitFor({state: 'detached', timeout: 5000}).catch(() => {}); };

  await page.locator('.u-person', {hasText: 'Anna'}).first().tap();
  await page.locator('.u-thread-body .u-row').first().waitFor({timeout: 30000});
  await page.waitForTimeout(2500);
  const ids = await page.locator('.u-thread-body .u-row[data-id]').evaluateAll(rows => rows.map(r => r.dataset.id));
  const incoming = await page.locator('.u-thread-body .u-row[data-id]:not(.out):not(.outgoing)').evaluateAll(rows => rows.map(r => r.dataset.id));
  console.log(`Anna: ${ids.length} rows; kinds staged ${st.kinds.length}`);
  for (const id of st.kinds) if (!['$gone', '$unknown'].includes(id)) check(ids.includes(id), `${id} is shown`);
  await page.screenshot({path: path.join(out, 'telegram-chat.png')});
  const heap0 = await heap();
  await page.evaluate(() => { window.__long = []; });

  // A point on the bubble that is no control (a link, the voice wave, a quote): where a finger tap or swipe starts.
  const freePoint = b => b.evaluate(el => {
    const r = el.getBoundingClientRect(), busy = 'a,button,input,textarea,select,audio,video,.u-reply,.u-wave,.reply-quote,.u-quote,.u-media';
    for (let fy = 0.9; fy > 0.05; fy -= 0.05) for (let fx = 0.04; fx < 0.98; fx += 0.04) {
      const x = r.left + r.width * fx, y = r.top + r.height * fy, at = document.elementFromPoint(x, y);
      if (at && el.contains(at) && !at.closest(busy)) return {x, y};
    }
    return null;
  });
  // How a person opens a message's menu on a phone: a tap on its words, a hold on a photo or video, or (an album) a
  // tap on the row's empty space beside it. Returns false when the message offers no menu.
  const openMenu = async id => {
    const row = page.locator(`.u-thread-body .u-row[data-id="${id}"]`);
    await row.scrollIntoViewIfNeeded();
    const b = row.locator('.u-message').first();
    if (!await b.count()) return false;
    const media = b.locator('.u-media').first(), free = await freePoint(b);
    if (await row.evaluate(r => !!r.dataset.album) || (!free && !await media.count())) {
      const box = await b.boundingBox(), rb = await row.boundingBox();
      await page.touchscreen.tap(Math.min(rb.x + rb.width - 8, box.x + box.width + 30), box.y + box.height / 2);
    } else if (free) await page.touchscreen.tap(free.x, free.y);
    else {
      const box = await media.boundingBox(), x = box.x + box.width / 2, y = box.y + box.height / 2;
      await touch('touchStart', x, y); await page.waitForTimeout(650); await touch('touchEnd');
    }
    return page.locator('.u-menu [role=menuitem]').first().waitFor({timeout: 3000}).then(() => true, () => false);
  };
  const closeMenu = async () => { if (await page.locator('.u-menu-layer').count()) { await page.keyboard.press('Escape'); await page.locator('.u-menu-layer').waitFor({state: 'detached', timeout: 2000}).catch(() => {}); } };
  const replyVia = async id => {
    if (!await openMenu(id)) return 'no menu';
    const reply = page.locator('.u-menu [role=menuitem]', {hasText: /^Reply$/});
    if (!await reply.count()) { await closeMenu(); return 'no Reply'; }
    await reply.tap();
    return await bar.waitFor({timeout: 3000}).then(() => 'open', () => 'no bar');
  };

  // Reply from the message menu, on every message in the chat (received ones and the owner's own).
  for (const id of ids) {
    const how = await replyVia(id);
    const deleted = await page.locator(`.u-thread-body .u-row[data-id="${id}"] .u-message.deleted`).count();
    if (how !== 'open') { check(deleted > 0, `${id}: Reply opens the reply bar (${how})${deleted ? ': deleted, nothing to quote, as before' : ''}`); continue; }
    await keyboard(true);
    const quote = await bar.innerText();
    const focused = await page.evaluate(() => document.activeElement?.closest?.('.u-composer') ? document.activeElement.tagName : '');
    check(/Reply to/.test(quote) && focused === 'TEXTAREA' && !errors.length, `${id}: Reply opens the reply bar and the box (${JSON.stringify(quote.replace(/\s+/g, ' ').slice(0, 70))})`);
    await keyboard(false);
    await cancelReply();
  }
  const long1 = await page.evaluate(() => window.__long.slice());
  const heap1 = await heap();
  console.log(`menu Reply on ${ids.length} messages: heap ${heap0.toFixed(1)} -> ${heap1.toFixed(1)} MB, longest task ${Math.max(0, ...long1)} ms`);
  check(Math.max(0, ...long1) <= LONG_TASK_MS, `no main-thread task over ${LONG_TASK_MS} ms`);
  check(heap1 - heap0 < 60, 'heap grows under 60 MB');

  // Swipe right to reply, on every received message.
  let swiped = 0;
  for (const id of incoming) {
    const row = page.locator(`.u-thread-body .u-row[data-id="${id}"]`);
    await row.scrollIntoViewIfNeeded();
    const b = row.locator('.u-message:not(.deleted)').first(); if (!await b.count()) continue;
    const free = await freePoint(b); if (!free) continue; const {x, y} = free;
    await touch('touchStart', x, y);
    for (let dx = 6; dx <= 90; dx += 12) { await touch('touchMove', x + dx, y); await page.waitForTimeout(16); }
    await touch('touchEnd');
    const opened = await bar.waitFor({timeout: 2000}).then(() => true, () => false);
    if (opened) { swiped++; await keyboard(true); await keyboard(false); await cancelReply(); }
    else if (!await row.evaluate(r => /deleted/i.test(r.className + ' ' + r.textContent))) check(false, `${id}: swipe right opens the reply bar`);
    await page.locator('.u-menu-layer, .u-photo-view').first().waitFor({state: 'detached', timeout: 500}).catch(() => page.keyboard.press('Escape'));
  }
  check(swiped > 0 && !errors.length, `swipe to reply opened the reply bar on ${swiped} received messages with no page error`);

  // Send one reply for real: it goes out quoting the message, and the bar closes.
  const sentBefore = fs.existsSync(path.join(dir, 'sent.json')) ? JSON.parse(fs.readFileSync(path.join(dir, 'sent.json'))).length : 0;
  for (const id of ['$photo', '$sticker', '$voice', '$reply']) {
    if (await replyVia(id) !== 'open') { check(false, `${id}: Reply opens before sending`); continue; }
    await keyboard(true);
    await page.locator('.u-composer textarea').fill('reply to ' + id);
    await page.locator('.u-composer .u-send').tap();
    await bar.waitFor({state: 'detached', timeout: 8000}).catch(() => {});
    await page.waitForTimeout(1500);
    await keyboard(false);
    const sent = JSON.parse(fs.readFileSync(path.join(dir, 'sent.json')));
    const last = sent.slice(sentBefore).map(s => s.join(' ')).find(s => s.includes('reply to ' + id)) || '';
    check(/m\.in_reply_to/.test(last) && last.includes(id) && !await bar.count(), `${id}: the reply went out quoting the message and the bar closed`);
  }
  await page.screenshot({path: path.join(out, 'telegram-replied.png')});

  // The long group: Reply on the newest messages, keyboard up and down, heap stays bounded.
  await page.locator('.u-back').first().tap();
  await page.locator('.u-person', {hasText: 'Book club'}).first().tap();
  await page.locator('.u-thread-body .u-row').first().waitFor({timeout: 30000});
  await page.waitForTimeout(2000);
  const g0 = await heap();
  const gids = (await page.locator('.u-thread-body .u-row[data-id]').evaluateAll(rows => rows.map(r => r.dataset.id))).slice(-12);
  for (const id of gids) {
    if (await replyVia(id) !== 'open') { check(false, `group ${id}: Reply opens the reply bar`); continue; }
    await keyboard(true); await keyboard(false); await cancelReply();
  }
  const g1 = await heap();
  check(g1 - g0 < 60 && !errors.length, `long Telegram group (${st.long} messages): Reply on the last ${gids.length}, heap ${g0.toFixed(1)} -> ${g1.toFixed(1)} MB, no page error`);
  check(!errors.length, `no page error ${JSON.stringify(errors)}`);
  await page.close();

  // The phone app's tap check through Reply (wizard-ux TapWatch + ReachPolicy.deafPage), with Messenger in an app frame.
  const java = WEB && path.join(WEB, '..', 'android', 'app', 'src', 'main', 'java', 'ai', 'wizards', 'os');
  if (java && fs.existsSync(path.join(java, 'TapWatch.java'))) {
    const SCRIPT = fs.readFileSync(path.join(java, 'TapWatch.java'), 'utf8').split('static final String SCRIPT = """')[1].split('""";')[0].replace(/\\\\/g, '\\');
    const policy = fs.readFileSync(path.join(java, 'ReachPolicy.java'), 'utf8');
    const num = name => Number(policy.match(new RegExp(name + ' = ([\\d_]+)L?;'))[1].replace(/_/g, ''));
    const deaf = a => (a.missed >= num('DEAF_TAPS') && a.span >= num('DEAF_SPAN_MS')) || a.streak >= num('DEAD_TAPS');
    await ctx.route('**/__phone-shell-603', r => r.fulfill({status: 200, contentType: 'text/html', body: '<!doctype html><meta name=viewport content="width=device-width,initial-scale=1"><style>html,body{margin:0;height:100%}#bar{height:44px}#f{display:block;border:0;width:100%;height:calc(100% - 44px)}</style><div id=bar></div><iframe id=f src="/"></iframe>'}));
    const shell = await ctx.newPage(); shell.on('pageerror', e => errors.push(e.message));
    const scdp = await ctx.newCDPSession(shell);
    await shell.goto(st.origin + '/__phone-shell-603');
    await shell.evaluate(SCRIPT.trim());
    const fr = shell.frameLocator('#f');
    await fr.locator('.u-person, .u-thread-body .u-row').first().waitFor({timeout: 30000});
    if (!await fr.locator('.u-thread-body .u-row').count() || !await fr.locator('.u-thread-body .u-row[data-id="$last"]').count()) {
      if (await fr.locator('.u-back').count()) await fr.locator('.u-back').first().tap();
      await fr.locator('.u-person', {hasText: 'Anna'}).first().tap();
    }
    await fr.locator('.u-thread-body .u-row[data-id="$last"]').waitFor({timeout: 30000}); await shell.waitForTimeout(1500);
    const taps = [], t0 = Date.now(), DPR = 2.6; let rebuilt = 0;
    const ask = async label => {
      const n = Date.now() - t0, pts = taps.filter(t => n - t.at >= num('DEAF_SETTLE_MS') && n - t.at <= num('DEAF_WINDOW_MS')).map(t => [Math.round(t.x * DPR), Math.round(t.y * DPR), n - t.at]);
      const a = JSON.parse(await shell.evaluate(p => window.__wosTapWatch.state(p), pts));
      console.log(`  phone tap check after ${label}: ${pts.length} taps, missed ${a.missed} over ${a.span} ms, on the app frame ${a.frames}${a.off !== undefined ? ', off the page ' + a.off : ''}`);
      if (deaf(a)) rebuilt++;
    };
    const down = (x, y) => { taps.push({x, y, at: Date.now() - t0}); return scdp.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: [{x, y}]}); };
    const lift = () => scdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []});
    for (const [y0, y1] of [[760, 560], [600, 800]]) { await down(200, y0); for (let k = 1; k <= 8; k++) { await scdp.send('Input.dispatchTouchEvent', {type: 'touchMove', touchPoints: [{x: 200, y: y0 + (y1 - y0) * k / 8}]}); await shell.waitForTimeout(16); } await lift(); await shell.waitForTimeout(1000); await ask('a thumb scroll'); }
    const last = fr.locator('.u-thread-body .u-row[data-id="$last"] .u-message');
    await last.scrollIntoViewIfNeeded(); await shell.waitForTimeout(300);
    const msg = await (await last.locator('.u-text').count() ? last.locator('.u-text').first() : last).boundingBox();
    await down(msg.x + Math.min(20, msg.width / 2), msg.y + msg.height / 2); await lift(); await shell.waitForTimeout(1000); await ask('a tap on the message');
    const item = fr.locator('.u-menu [role=menuitem]', {hasText: /^Reply$/}); await item.waitFor({timeout: 5000});
    const rb = await item.boundingBox();
    await down(rb.x + rb.width / 2, rb.y + rb.height / 2); await lift();
    await shell.setViewportSize({width: W, height: H - KEYBOARD}); // the reply box takes focus: the keyboard comes up
    await shell.waitForTimeout(1000); await ask('Reply, keyboard up');
    const open = await fr.locator('.u-composer .u-quote.in-bar').count();
    const tb = await fr.locator('.u-composer textarea').boundingBox();
    await down(tb.x + 30, tb.y + tb.height / 2); await lift(); await shell.waitForTimeout(1000); await ask('a tap in the reply box');
    check(open === 1 && rebuilt === 0, `framed like the phone app: Reply opens the reply bar and the phone's tap check never rebuilds the page (${rebuilt} rebuilds)`);
  } else console.log('skip the phone tap check: no wizard-ux android next to SHELL_DIR');
  check(!errors.length, `no page error ${JSON.stringify(errors)}`);
  await browser.close();
  if (failed) { console.log(`FAILED ${failed}`); process.exit(1); }
  console.log('ALL OK');
})().catch(e => { console.error(e); process.exit(1); });
