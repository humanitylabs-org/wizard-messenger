// wizard-ux issue 2544 (Wizard's switch wizard/app-frame, off by default): in Wizard's one app frame the Messages list's
// title, Search and New message are Wizard's header and All · Unread · Filter are Wizard's tab bar, in exactly the
// places Agents uses. Runs the real Wizard phone shell (SHELL_DIR = a wizard-ux checkout that has the switch) with
// Messenger's static/ at /messenger/ over a stand-in API, inside Playwright (no ports). For 393 and 320 px, a 0 and a
// 34 px bottom safe area: taps Agents and measures its header, Search, Filter and Inbox · Sent bar, taps Messages and
// checks Wizard's header and tab bar sit on the same rectangles, Messenger's own top bar is gone and its own tab bar
// unseen, a tap on Unread and on New message reach Messenger; with the switch off Messenger's own header is back.
// Exit 0 holds, 1 broken, 77 cannot run (no Playwright, or a Wizard without the switch).
const {createRequire} = require('module');
const fs = require('fs'), path = require('path');
let chromium; try { ({chromium} = createRequire((process.env.NODE_PATH || __dirname) + '/')('playwright')); } catch (e) { console.log('no playwright'); process.exit(77); }
const SHELL = process.env.SHELL_DIR ? path.resolve(process.env.SHELL_DIR, 'web') : '';
if (!SHELL || !fs.existsSync(path.join(SHELL, 'tweaks/wizard/app-frame/tweak.css'))) { console.log('SHELL_DIR has no wizard/app-frame'); process.exit(77); }
const STATIC = path.resolve(__dirname, '..', 'static');
const TYPES = {'.js': 'application/javascript', '.mjs': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.png': 'image/png', '.json': 'application/json', '.woff2': 'font/woff2', '.webmanifest': 'application/manifest+json'};
const now = Date.now();
const person = (id, name, net, text, unread, ago) => ({id, display_name: name, avatar: null, identities: [{id: id + '-i', network: net, kind: 'person', label: name}], labels: [], unread, unread_mentions: 0, muted: false, low_priority: false, last: {text, timestamp: now - ago * 60e3, outgoing: false}, language: '', peer_read_ts: 0});
const PEOPLE = [person('maya', 'Maya Lin', 'signal', 'Are we still on for Saturday?', 1, 24), person('omar', 'Omar Haddad', 'whatsapp', 'Thanks!', 0, 90)];
const APP = {id: 'messenger', name: 'Messenger', url: '/messenger/', source: 'apps.json', colors: ['#3f8cff', '#1b4ab8']};
const fails = [], seen = [];
const ok = (cond, what, detail) => (cond ? seen : fails).push(what + (detail !== undefined ? ' ' + JSON.stringify(detail) : ''));
const same = (a, b) => !!a && !!b && ['x', 'y', 'w', 'h'].every(k => Math.abs(a[k] - b[k]) <= 1);
const serveFile = (route, file) => fs.existsSync(file) && fs.statSync(file).isFile() ? route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)}) : route.fulfill({status: 404, body: ''});
async function messenger(route, rel) {
  const json = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
  if (rel === 'api/view/session') return json({authenticated: true, csrf_token: 'fixture'});
  if (rel === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: []})});
  if (rel === 'api/status') return json({state: 'ready', account_configured: true});
  if (rel === 'api/identity') return json({identity: {account_id: '11'.repeat(32), npub: 'npub1fixture', display_name: 'Owner'}});
  if (['api/contacts', 'api/invites', 'api/dms'].includes(rel)) return json({contacts: [], invites: [], dms: []});
  if (rel === 'api/unified/people') return json({people: PEOPLE, seq: 5});
  if (rel === 'api/unified/groups') return json({groups: [], seq: 5});
  if (rel === 'api/unified/labels') return json({labels: [], rev: 1});
  if (rel.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 15000)); return json({seq: 5}).catch(() => {}); }
  if (rel.startsWith('api/')) return json({});
  return serveFile(route, path.join(STATIC, rel || 'index.html'));
}
const rr = 'e => { const r = e.getBoundingClientRect(); return {x: r.x, y: r.y, w: r.width, h: r.height}; }';
async function run(browser, w, safe, on) {
  const tag = `${w}px safe=${safe} switch=${on ? 'on' : 'off'}`;
  const ctx = await browser.newContext({viewport: {width: w, height: 852}, isMobile: true, hasTouch: true, deviceScaleFactor: 1});
  await ctx.addInitScript(([on, app]) => {
    if (window !== top) return;
    localStorage.setItem('wos.coached', 'true'); localStorage.setItem('wos.tour.done', '1'); localStorage.setItem('wux.apps.v1', JSON.stringify([app]));
    if (on) localStorage.setItem('wos.skin-tweaks.v1', JSON.stringify({version: 1, preset: 'none', off: {}, mix: {'wizard/app-frame': true}}));
  }, [on, APP]);
  await ctx.route('https://x.test/**', async route => {
    const pn = decodeURIComponent(new URL(route.request().url()).pathname);
    if (pn.startsWith('/wizard-os-home/')) return serveFile(route, path.join(SHELL, pn.slice(16) || 'index.html'));
    if (pn.startsWith('/messenger/')) return messenger(route, pn.slice(11));
    const j = (b, s = 200) => route.fulfill({status: s, contentType: 'application/json', body: JSON.stringify(b)});
    if (pn === '/wizard/v1/apps') return j({apps: [APP]});
    if (pn === '/wizard/hermes/api/sessions') return j({sessions: []});
    return j({}, route.request().method() === 'GET' ? 404 : 403);
  });
  const p = await ctx.newPage(), errs = [];
  if (safe) await (await ctx.newCDPSession(p)).send('Emulation.setSafeAreaInsetsOverride', {insets: {top: 0, left: 0, right: 0, bottom: safe}});
  p.on('pageerror', e => errs.push(e.message));
  await p.goto('https://x.test/wizard-os-home/index.html?phone');
  await p.waitForFunction(() => !!window.__wos, null, {timeout: 30000});
  await p.waitForTimeout(3500);
  await p.locator('[data-sec=chats]').first().click(); await p.waitForTimeout(1200);
  const A = await p.evaluate(`(() => { const rr = ${rr}; const vis = e => e && e.getBoundingClientRect().width > 0;
    const head = [...document.querySelectorAll('.ch-list > .ch-top.ch-tbar')].find(vis), t = head && (head.querySelector('.ch-tbar-t span') || head.querySelector('.ch-tbar-t'));
    const b = head ? [...head.querySelectorAll('.ch-tbar-b')].filter(vis) : [];
    return head ? {head: rr(head), title: rr(t), font: getComputedStyle(t).font, left: b[0] && rr(b[0]), right: b[1] && rr(b[1]), tabs: rr([...document.querySelectorAll('.ch-pbar')].find(vis))} : null; })()`);
  ok(!!A, `${tag}: Agents header measured`);
  await p.locator('[data-sec=slot]').first().click();
  let frame = null;
  for (let i = 0; i < 40 && !frame; i++) { await p.waitForTimeout(400); frame = p.frames().find(f => f.url().includes('/messenger/')); }
  await p.waitForTimeout(3500);
  const S = await p.evaluate(`(() => { const rr = ${rr}; const vis = e => e && e.getBoundingClientRect().width > 0 && getComputedStyle(e).display !== 'none';
    const win = [...document.querySelectorAll('.win.app-frame')].filter(vis).pop(); if (!win) return null;
    const head = win.querySelector(':scope > .wbar'), t = head && head.querySelector('.wt, .t'), tabs = win.querySelector(':scope > .wapp-tabs > .ch-pbar');
    const tool = id => { const b = head && head.querySelector('[data-tool=' + id + ']'); return vis(b) ? rr(b) : null; };
    return {head: vis(head) ? rr(head) : null, title: t ? rr(t) : null, font: t ? getComputedStyle(t).font : '', search: tool('search'), compose: tool('compose'), tabs: vis(tabs) ? rr(tabs) : null,
      pills: tabs ? [...tabs.children].map(b => b.textContent.trim()) : [], frameTop: rr(win.querySelector('iframe')).y}; })()`);
  const M = frame ? await frame.evaluate(() => { const vis = e => !!e && e.getBoundingClientRect().height > 0 && getComputedStyle(e).display !== 'none' && getComputedStyle(e).visibility !== 'hidden';
    const dock = document.querySelector('#unified-inbox .u-ml-dock');
    return {framed: document.documentElement.hasAttribute('data-wz-frame'), ownHead: vis(document.querySelector('#unified-inbox > .u-ml-head')), ownTabs: !!dock && vis(dock) && vis(document.getElementById('u-ml-tabs'))}; }) : null;
  ok(!!S && !!M, `${tag}: Messages window and page measured`);
  if (S && M && A) {
    if (on) {
      ok(M.framed, `${tag}: Messenger is told it sits in Wizard's frame`);
      ok(same(S.head, A.head), `${tag}: header rectangle = Agents'`, {A: A.head, M: S.head});
      ok(S.title && Math.abs(S.title.x - A.title.x) <= 1 && Math.abs(S.title.y + S.title.h - (A.title.y + A.title.h)) <= 1 && S.font === A.font, `${tag}: title origin, baseline and type = Agents'`, {A: [A.title, A.font], M: [S.title, S.font]});
      ok(same(S.search, A.left), `${tag}: Search on Agents' Search`, {A: A.left, M: S.search});
      ok(same(S.compose, A.right), `${tag}: New message on Agents' Filter place`, {A: A.right, M: S.compose});
      ok(same(S.tabs, A.tabs), `${tag}: All · Unread · Filter on Agents' Inbox · Sent bar`, {A: A.tabs, M: S.tabs});
      ok(S.pills.length === 3 && /^All/.test(S.pills[0]) && /^Unread ?1$/.test(S.pills[1]) && /^Filter/.test(S.pills[2]), `${tag}: the tabs and the live count`, S.pills);
      ok(!M.ownHead && !M.ownTabs, `${tag}: Messenger's own top bar and tab bar not shown (title once)`, M);
      if (w === 393 && safe === 0) {
        await p.locator('.wapp-tabs .ch-ppill[data-tab=unread]').click(); await p.waitForTimeout(700);
        const un = await p.evaluate(() => document.querySelector('.wapp-tabs .ch-ppill[data-tab=unread]')?.classList.contains('on'));
        const rows = await frame.evaluate(() => [...document.querySelectorAll('#unified-inbox .u-ml-row')].filter(e => e.getBoundingClientRect().height > 0).length);
        ok(un && rows === 1, `${tag}: tapping Unread in Wizard's bar shows Messenger's unread chats`, {un, rows});
        await p.locator('.wbar [data-tool=compose]').first().click(); await p.waitForTimeout(800);
        const sheet = await frame.evaluate(() => [...document.querySelectorAll('[role=dialog], .u-sheet, .u-overlay, #u-overlay')].some(e => e.getBoundingClientRect().height > 0));
        ok(sheet, `${tag}: New message in Wizard's header opens Messenger's New chat sheet`);
      }
    } else {
      ok(!M.framed && M.ownHead && M.ownTabs, `${tag}: switch off, Messenger's own header and tab bar as before`, M);
      ok(!S.tabs, `${tag}: switch off, no tab bar from Wizard`);
    }
  }
  ok(!errs.length, `${tag}: no page errors`, errs.slice(0, 3));
  await ctx.close();
}
// wizard-ux issue 2648 (Wizard's switch wizard/standalone-app-bottom-navigation, off by default): Messenger opened from its
// own home-screen icon (index.html?app-session=messenger). On: All · Unread · Filter are Wizard's bottom bar around the
// orb, AI Chats last, Messenger's own tab bar unseen, a tap on Unread reaches Messenger. Off: Messenger's own tab bar,
// no bar from Wizard. Skipped (not failed) with a Wizard that has no such switch.
async function standalone(browser, w, on) {
  const tag = `own icon ${w}px switch=${on ? 'on' : 'off'}`;
  const ctx = await browser.newContext({viewport: {width: w, height: 852}, isMobile: true, hasTouch: true, deviceScaleFactor: 1});
  await ctx.addInitScript(([on, app]) => {
    if (window !== top) return;
    localStorage.setItem('wos.coached', 'true'); localStorage.setItem('wos.tour.done', '1'); localStorage.setItem('wux.apps.v1', JSON.stringify([app]));
    localStorage.setItem('wos.skin-tweaks.v1', JSON.stringify({version: 1, preset: 'none', off: {}, mix: on ? {'wizard/standalone-app-bottom-navigation': true} : {}}));
    localStorage.setItem('wos.channel.v1', 'latest'); localStorage.setItem('wos.tweaks.expect', JSON.stringify(on ? ['wizard/standalone-app-bottom-navigation'] : []));
  }, [on, APP]);
  await ctx.route('https://x.test/**', async route => {
    const pn = decodeURIComponent(new URL(route.request().url()).pathname);
    if (pn.startsWith('/wizard-os-home/')) return serveFile(route, path.join(SHELL, pn.slice(16) || 'index.html'));
    if (pn.startsWith('/messenger/')) return messenger(route, pn.slice(11));
    const j = (b, s = 200) => route.fulfill({status: s, contentType: 'application/json', body: JSON.stringify(b)});
    if (pn === '/wizard/v1/apps') return j({apps: [APP]});
    if (pn === '/wizard/hermes/api/sessions') return j({sessions: []});
    return j({}, route.request().method() === 'GET' ? 404 : 403);
  });
  const p = await ctx.newPage(), errs = []; p.on('pageerror', e => errs.push(e.message));
  await p.goto('https://x.test/wizard-os-home/index.html?app-session=messenger', {waitUntil: 'commit'});
  await p.waitForSelector('#singleApp iframe.appframe', {timeout: 30000}); await p.waitForTimeout(6000);
  const look = () => p.evaluate(() => {
    const nav = document.querySelector('#singleApp > .wapp-nav'), f = document.querySelector('#singleApp > iframe'), d = f?.contentDocument;
    const dock = d?.querySelector('.u-ml-dock'), vis = e => !!e && getComputedStyle(e).visibility !== 'hidden' && getComputedStyle(e).display !== 'none' && e.getBoundingClientRect().height > 0;
    return {items: nav ? [...nav.querySelectorAll('button')].map(b => b.dataset.tab || (b.dataset.wact === 'appchats' ? 'ai-chats' : '?')) : null, lit: nav?.querySelector('button.on')?.dataset.tab || '',
      ownTabs: vis(dock) && vis(d.getElementById('u-ml-tabs')), frameTabs: d?.documentElement.hasAttribute('data-frame-tabs'), unreadOn: !!d?.querySelector('.u-ml-tab[data-tab=unread].on')};
  });
  const S = await look();
  if (on) {
    ok(JSON.stringify(S.items) === JSON.stringify(['all', 'unread', 'filter', 'ai-chats']), `${tag}: All · Unread · Filter in Wizard's bottom bar, AI Chats last`, S);
    ok(!S.ownTabs && S.frameTabs, `${tag}: Messenger's own tab bar unseen while Wizard shows them`, S);
    await p.locator('#singleApp > .wapp-nav button[data-tab=unread]').click(); await p.waitForTimeout(900);
    const U = await look(); ok(U.unreadOn && U.lit === 'unread', `${tag}: a tap on Unread in the bar reaches Messenger`, U);
  } else {
    ok(S.items === null && S.ownTabs && !S.frameTabs, `${tag}: switch off, Messenger's own tab bar and no bar from Wizard`, S);
  }
  ok(!errs.length, `${tag}: no page errors`, errs.slice(0, 3));
  await ctx.close();
}
(async () => {
  const browser = await chromium.launch();
  try {
    for (const w of [393, 320]) for (const safe of [0, 34]) await run(browser, w, safe, true);
    await run(browser, 393, 0, false);
    if (fs.existsSync(path.join(SHELL, 'tweaks/wizard/standalone-app-bottom-navigation/manifest.json'))) for (const w of [412, 360]) for (const on of [true, false]) await standalone(browser, w, on);
    else console.log('skip: this Wizard has no wizard/standalone-app-bottom-navigation');
  } catch (e) { fails.push('probe ran: ' + e.message); }
  finally { await browser.close(); }
  for (const s of seen) console.log('ok  ', s);
  for (const f of fails) console.log('FAIL', f);
  process.exit(fails.length ? 1 : 0);
})();
