'use strict';
// Issue 818 (approved, always on) where Wizard draws Messages' tabs: the real phone shell (WIZARD_WEB_DIR = a wizard-ux
// web/ folder) with this checkout's Messenger over a stand-in Messenger API, all inside Playwright (no ports). With a
// Wizard that reports holds (WizardApp.tabs.hold, wizard-ux PR for this issue): a hold on Wizard's Unread pill opens
// Messenger's menu with Mark all read and does not select Unread; a tap still selects; picking it posts read-all once;
// Mark all read left Settings and more (the Messages tile menu's last row). With an older Wizard: the hold is a tap and
// Mark all read stays in Settings and more.
// Issue 828: the menu opens right above Wizard's Unread pill with its stem on the pill (QA_W=320/393 for phone widths).
// Usage: WIZARD_WEB_DIR=<wizard-ux>/web PLAYWRIGHT_MODULE=<playwright> [QA_OUT=dir] [QA_W=px] node tests/unread_hold_shell_browser.cjs
const fs = require('node:fs'), path = require('node:path');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const web = process.env.WIZARD_WEB_DIR, MSG = path.resolve(__dirname, '..', 'static');
if (!web || !fs.existsSync(path.join(web, 'core', 'app-services.js'))) { console.log('WIZARD_WEB_DIR must be a wizard-ux web/ folder'); process.exit(77); }
const W = +(process.env.QA_W || 412), H = 892, out = process.env.QA_OUT || '';
const TYPES = { '.js': 'application/javascript', '.mjs': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.png': 'image/png', '.json': 'application/json', '.woff2': 'font/woff2', '.webmanifest': 'application/manifest+json' };
const now = Date.now();
const person = (id, name, net, text, unread, ago, labels = []) => ({ id, display_name: name, avatar: null, identities: [{ id: id + '-i', network: net, kind: 'person', label: name }], labels, unread, unread_mentions: 0, muted: false, low_priority: false, last: { text, timestamp: now - ago * 60e3, outgoing: false }, language: '', peer_read_ts: 0 });
const PEOPLE = [person('maya', 'Maya Lin', 'signal', 'Are we still on for Saturday?', 1, 24, ['Family']), person('omar', 'Omar Haddad', 'whatsapp', 'Thanks!', 0, 90),
  person('ines', 'Ines Duarte', 'telegram', 'See you at nine', 2, 130, ['Family']), person('kai', 'Kai Mori', 'whatsapp', 'Done', 0, 400)];
const LABELS = [{ name: 'Family', chats: ['maya', 'ines'] }];
const APP = { id: 'messenger', name: 'Messenger', url: '/messenger/', source: 'apps.json', kind: 'wizard', provides: ['messaging'], colors: ['#3f8cff', '#1b4ab8'] };
const NOTES = { id: 'notes', name: 'Notes', url: '/notes/', source: 'apps.json', kind: 'wizard' };
const fails = [], seen = [], readAll = [];
const ok = (cond, what, detail) => (cond ? seen : fails).push(what + (detail !== undefined ? ' ' + JSON.stringify(detail) : ''));
const serveFile = (route, file) => fs.existsSync(file) && fs.statSync(file).isFile() ? route.fulfill({ status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file) }) : route.fulfill({ status: 404, body: '' });
async function messenger(route, rel) {
  const json = result => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, result }) });
  if (rel === 'api/view/session') return json({ authenticated: true, csrf_token: 'fixture' });
  if (rel === 'api/view/switches') return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ contract: 'wizard.app-switches/1', switches: [] }) });
  if (rel === 'api/unified/read-all') { readAll.push(route.request().postDataJSON()); return json({ chats: 2 }); }
  if (rel === 'api/status') return json({ state: 'ready', account_configured: true });
  if (rel === 'api/identity') return json({ identity: { account_id: '11'.repeat(32), npub: 'npub1fixture', display_name: 'Owner' } });
  if (['api/contacts', 'api/invites', 'api/dms'].includes(rel)) return json({ contacts: [], invites: [], dms: [] });
  if (rel === 'api/unified/people') return json({ people: PEOPLE, seq: 5 });
  if (rel === 'api/unified/groups') return json({ groups: [], seq: 5 });
  if (rel === 'api/unified/labels') return json({ labels: LABELS, rev: 1 });
  if (rel === 'api/unified/connectors') return json({ providers: ['signal', 'whatsapp', 'telegram'].map(network => ({ network, supported: true, state: 'connected' })) });
  if (rel.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 15000)); return json({ seq: 5 }).catch(() => {}); }
  if (rel.startsWith('api/')) return json({});
  return serveFile(route, path.join(MSG, rel || 'index.html'));
}
const nap = ms => new Promise(r => setTimeout(r, ms));
(async () => {
  const browser = await chromium.launch();
  const errs = [];
  try {
    const ctx = await browser.newContext({ viewport: { width: W, height: H }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
    await ctx.addInitScript(([apps]) => {
      if (window !== top) return;
      if (sessionStorage.getItem('qaBoot')) return; sessionStorage.setItem('qaBoot', '1');
      for (const [k, v] of Object.entries({ 'wos.coached': 'true', 'wos.tour.v1': 'true', 'wos.tour.done': '1', 'wos.welcome.v1': 'done', 'wos.voiceTipSeen': 'true', 'wux.apps.v1': JSON.stringify(apps),
        'wos.skin-tweaks.v1': JSON.stringify({ version: 1, preset: 'none', off: {}, mix: {} }), 'wos.channel.v1': 'latest', 'wos.tweaks.expect': JSON.stringify([]) })) localStorage.setItem(k, v);
    }, [[APP, NOTES]]);
    await ctx.route('https://x.test/**', async route => {
      const pn = decodeURIComponent(new URL(route.request().url()).pathname);
      if (pn.startsWith('/wizard-os-home/')) return serveFile(route, path.join(web, pn.slice(16) || 'index.html'));
      if (pn.startsWith('/messenger/')) return messenger(route, pn.slice(11));
      if (pn.startsWith('/notes/')) return route.fulfill({ status: 200, contentType: 'text/html', body: '<!doctype html><body style="background:#111;color:#eee">Notes</body>' });
      const j = (b, s = 200) => route.fulfill({ status: s, contentType: 'application/json', body: JSON.stringify(b) });
      if (pn === '/wizard/v1/apps') return j({ apps: [APP, NOTES] });
      if (pn === '/wizard/hermes/api/sessions') return j({ sessions: [] });
      return j({}, route.request().method() === 'GET' ? 404 : 403);
    });
    const p = await ctx.newPage(); p.on('pageerror', e => errs.push(e.message));
    await p.goto('https://x.test/wizard-os-home/index.html?phone');
    await p.waitForFunction(() => !!window.__wos, null, { timeout: 30000 }); await nap(3000);
    const tile = () => p.locator('#dock .sec-tile[data-sec=slot]').first();
    await tile().click();
    let frame = null;
    for (let i = 0; i < 40 && !frame; i++) { await nap(400); frame = p.frames().find(f => f.url().includes('/messenger/')); }
    ok(!!frame, 'Messages tile opens Messenger'); if (!frame) throw new Error('no Messenger frame');
    await frame.waitForSelector('#unified-inbox .u-ml-row', { timeout: 20000 }); await nap(1500);

    const tabsBar = () => p.evaluate(() => [...document.querySelectorAll('.wapp-tabs button')].map(b => ({ id: b.dataset.tab, hold: 'hold' in b.dataset, text: b.textContent.trim() })));
    const st = () => frame.evaluate(() => ({ on: document.querySelector('#u-ml-tabs .u-ml-tab.on')?.dataset.tab, menu: [...document.querySelectorAll('#u-overlay [role=menuitem]')].map(b => b.textContent.trim()), unread: [...document.querySelectorAll('#unified-inbox .u-ml-row')].filter(r => r.querySelector('.u-unread,.u-count,.u-badge')).length }));
    const supports = await frame.evaluate(() => window.WizardApp?.tabs?.hold === true), want = supports;
    const cdp = await ctx.newCDPSession(p);
    const holdPill = async () => { const box = await p.locator('.wapp-tabs button[data-tab=unread]').boundingBox(), pt = [{ x: box.x + box.width / 2, y: box.y + box.height / 2 }];
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: pt }); await nap(800); const mid = await st();
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] }); await nap(600); return mid; };
    const moreMenu = async () => { await tile().click(); await nap(700); await p.locator('#appsPanel [data-apmenu]', { hasText: 'Settings and more' }).first().click(); await nap(900);
      const m = (await st()).menu; await p.mouse.click(W / 2, 120); await nap(700); return m; };
    const bar = await tabsBar();
    ok(bar.some(t => t.id === 'unread'), 'Wizard draws Unread', bar);
    ok(bar.find(t => t.id === 'unread')?.hold === want, 'Unread asks for a hold only with a Wizard that reports holds', { bar, supports });
    ok(!bar.some(t => t.id !== 'unread' && t.hold), 'no other tab holds', bar);
    const s0 = await st();
    const more = want ? await moreMenu() : null; // (asked again below with nothing unread)
    if (want) ok(more.includes('Settings') && !more.includes('Mark all read'), 'Mark all read left Settings and more', more);
    const mid = await holdPill(), after = await st();
    if (want) {
      ok(JSON.stringify(mid.menu) === '["Mark all read"]', 'the hold opens Mark all read', mid);
      ok(after.on === s0.on && JSON.stringify(after.menu) === '["Mark all read"]', 'the hold did not select Unread; the menu stays after the release', { s0, after });
      // Issue 828: the menu stands right above Wizard's Unread pill, its stem on the pill's centre, inside the window,
      // clear of the pill (Wizard sends the held pill's rect; QA_OLD_SHELL=1: a shell without it, only reported).
      const pill = await p.locator('.wapp-tabs button[data-tab=unread]').boundingBox(), fb = await (await frame.frameElement()).boundingBox();
      const g = await frame.evaluate(() => { const m = document.querySelector('#u-overlay .u-tabmenu'); if (!m) return null; const r = m.getBoundingClientRect(), stem = getComputedStyle(m, '::after');
        return { left: r.left, right: r.right, bottom: r.bottom + parseFloat(stem.height) - 1, ptr: parseFloat(m.style.getPropertyValue('--u-fm-ptr')), fill: getComputedStyle(m).backgroundImage, stemFill: stem.backgroundImage }; });
      const at = g && { tip: fb.x + g.left + g.ptr, centre: pill.x + pill.width / 2, stemBottom: fb.y + g.bottom, pillTop: pill.y, left: fb.x + g.left, right: fb.x + g.right };
      if (process.env.QA_OLD_SHELL) console.log('older shell (no rect): ' + JSON.stringify(at));
      else {
        ok(!!g && Math.abs(at.tip - at.centre) <= 1, 'the stem points at the centre of Wizard\'s Unread pill', at);
        ok(!!g && at.stemBottom <= at.pillTop + 0.5 && at.pillTop - at.stemBottom <= 6, 'the menu stands right above the pill, clear of it', at);
        ok(!!g && at.left >= 0 && at.right <= W, 'the menu is inside the window', at);
        ok(!!g && g.fill === g.stemFill, 'menu and stem share one fill', g);
      }
      if (out) { fs.mkdirSync(out, { recursive: true }); await p.screenshot({ path: path.join(out, 'shell-unread-hold-menu.png') }); }
      ok(readAll.length === 0, 'holding marks nothing');
      await frame.getByRole('menuitem', { name: 'Mark all read' }).click(); await nap(1200);
      const done = await st();
      ok(readAll.length === 1 && done.unread === 0, 'picking it marks every chat read, once', { readAll, done });
      const bar2 = await tabsBar(); ok(bar2.find(t => t.id === 'unread')?.hold === false && /Unread\s*0/.test(bar2.find(t => t.id === 'unread')?.text || ''), 'nothing left to clear: Unread 0, no hold', bar2);
    } else {
      ok(mid.menu.length === 0 && after.on === 'unread', 'the hold is a plain tap (selects Unread, no menu)', { mid, after });
      if (out) { fs.mkdirSync(out, { recursive: true }); await p.screenshot({ path: path.join(out, 'shell-unread-hold-off.png') }); }
      ok(readAll.length === 0, 'nothing marked');
    }
    if (!want) { const m2 = await moreMenu(); ok(m2.includes('Settings') && m2.includes('Mark all read') === (readAll.length === 0), 'Mark all read stays in Settings and more', m2); }
    // A tap selects as always.
    await p.locator('.wapp-tabs button[data-tab=all]').click(); await nap(500);
    ok((await st()).on === 'all', 'a tap on All selects All');
    await p.locator('.wapp-tabs button[data-tab=unread]').click(); await nap(500);
    const t = await st(); ok(t.on === 'unread' && t.menu.length === 0, 'a tap on Unread selects Unread, no menu', t);
  } catch (e) { fails.push('probe ran: ' + e.message); }
  finally { await browser.close(); }
  ok(!errs.length, 'no page errors', errs.slice(0, 3));
  for (const s of seen) console.log('ok  ' + s);
  for (const f of fails) console.log('NOT ' + f);
  console.log(fails.length ? 'unread hold in the shell: broken' : 'unread hold in the shell: ok');
  process.exit(fails.length ? 1 : 0);
})();
