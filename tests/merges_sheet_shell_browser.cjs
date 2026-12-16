'use strict';
// Issue 829 in Wizard's real phone shell (WIZARD_WEB_DIR = a wizard-ux web/ folder) with this checkout's Messenger over
// a stand-in Messenger API, all inside Playwright (no ports). Settings > Suggested merges with 8 suggestions opens as
// the Settings sheet (ssSheet: pinned title and X, one bounded body), real touch swipes scroll that body to the last
// card, whose Merge and Not the same are the topmost thing under a finger (no All · Unread pill over the sheet), a
// swipe merges or dismisses nothing, Back returns to Settings, and the pill comes back once the sheet closes.
// Usage: WIZARD_WEB_DIR=<wizard-ux>/web PLAYWRIGHT_MODULE=<playwright> [QA_W=412 QA_H=892] [QA_OUT=dir] node tests/merges_sheet_shell_browser.cjs
const fs = require('node:fs'), path = require('node:path');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const web = process.env.WIZARD_WEB_DIR, MSG = path.resolve(__dirname, '..', 'static');
if (!web || !fs.existsSync(path.join(web, 'core', 'app-services.js'))) { console.log('WIZARD_WEB_DIR must be a wizard-ux web/ folder'); process.exit(77); }
const W = +(process.env.QA_W || 412), H = +(process.env.QA_H || 892), out = process.env.QA_OUT || '';
const TYPES = { '.js': 'application/javascript', '.mjs': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.png': 'image/png', '.json': 'application/json', '.woff2': 'font/woff2', '.webmanifest': 'application/manifest+json' };
const now = Date.now();
const person = (id, name, net, text, unread, ago, labels = []) => ({ id, display_name: name, avatar: null, identities: [{ id: id + '-i', network: net, kind: 'person', label: name }], labels, unread, unread_mentions: 0, muted: false, low_priority: false, last: { text, timestamp: now - ago * 60e3, outgoing: false }, language: '', peer_read_ts: 0 });
const PEOPLE = Array.from({ length: 30 }, (_, i) => person('p' + i, 'Person ' + String(i).padStart(2, '0'), ['signal', 'whatsapp', 'telegram'][i % 3], 'Hello', i % 4 ? 0 : 1, 10 + i * 9));
const LABELS = Array.from({ length: 24 }, (_, i) => ({ name: 'Label ' + String(i + 1).padStart(2, '0'), chats: 0 }));
const APP = { id: 'messenger', name: 'Messenger', url: '/messenger/', source: 'apps.json', kind: 'wizard', provides: ['messaging'], colors: ['#3f8cff', '#1b4ab8'] };
const NOTES = { id: 'notes', name: 'Notes', url: '/notes/', source: 'apps.json', kind: 'wizard' };
const SUGG = Array.from({ length: 8 }, (_, i) => ({ id: 'm' + i, why: i % 2 ? 'Same name' : '', people: [
  { id: 'a' + i, display_name: 'Friend ' + i, avatar: null, networks: ['whatsapp'], last: { timestamp: now - i * 3600e3 } },
  { id: 'b' + i, display_name: 'Friend ' + i, avatar: null, networks: ['telegram'], last: { timestamp: now - i * 7200e3 } }] }));
const posted = [];
const fails = [], seen = [];
const ok = (cond, what, detail) => (cond ? seen : fails).push(what + (detail !== undefined ? ' ' + JSON.stringify(detail) : ''));
const serveFile = (route, file) => fs.existsSync(file) && fs.statSync(file).isFile() ? route.fulfill({ status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file) }) : route.fulfill({ status: 404, body: '' });
async function messenger(route, rel) {
  const json = result => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, result }) });
  if (rel === 'api/view/session') return json({ authenticated: true, csrf_token: 'fixture' });
  if (rel === 'api/view/switches') return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ contract: 'wizard.app-switches/1', switches: [] }) });
  if (rel === 'api/status') return json({ state: 'ready', account_configured: true });
  if (rel === 'api/identity') return json({ identity: { account_id: '11'.repeat(32), npub: 'npub1fixture', display_name: 'Owner' } });
  if (['api/contacts', 'api/invites', 'api/dms'].includes(rel)) return json({ contacts: [], invites: [], dms: [] });
  if (rel === 'api/unified/people') return json({ people: PEOPLE, seq: 5 });
  if (rel === 'api/unified/groups') return json({ groups: [], seq: 5 });
  if (rel === 'api/unified/labels' && route.request().method() === 'GET') return json({ labels: LABELS, rev: 1 });
  if (rel === 'api/unified/merge-suggestions') return json({ suggestions: SUGG });
  if (/merge/.test(rel) && route.request().method() === 'POST') { posted.push(rel); return json({}); }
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

    const pill = () => p.evaluate(() => { const b = document.querySelector('.wapp-tabs'); if (!b) return null; const r = b.getBoundingClientRect(), cs = getComputedStyle(b);
      return { shown: !!b.querySelector('button') && r.height > 0 && cs.display !== 'none' && cs.visibility !== 'hidden' && +cs.opacity > 0.05, top: Math.round(r.top) }; });
    // What a finger lands on at the centre of a control inside Messenger: the top document must hit Messenger's frame.
    const onTop = async loc => { const r = await loc.boundingBox(); if (!r) return 'no box';
      // frame locators report page coordinates
      return p.evaluate(([x, y]) => { const e = document.elementFromPoint(x, y); return e && e.tagName === 'IFRAME' ? 'frame' : (e ? e.tagName + '.' + e.className : 'nothing'); }, [r.x + r.width / 2, r.y + r.height / 2]); };
    const p0 = await pill(); ok(p0 && p0.shown, 'Wizard draws the All · Unread pill on the list', p0);
    const list0 = await frame.evaluate(() => { const s = document.querySelector('#unified-inbox .u-ml-scroll, #unified-inbox .u-list, #unified-inbox'); return s ? s.scrollTop : -1; });
    // Settings, then Suggested merges.
    // On the phone Settings is in the Messages tile's menu (tap the open app's tile), under its last row.
    await tile().click(); await nap(800);
    const more = p.getByText('Settings and more', { exact: true }).last();
    await more.scrollIntoViewIfNeeded(); await more.tap(); await nap(800);
    // Messenger's own list menu: Settings opens the one-list Settings sheet.
    await frame.locator('.u-menu [role=menuitem]', { hasText: /^Settings/ }).first().tap();
    await nap(900);
    ok(await frame.locator('.u-sheet.u-ss[aria-label="Settings"]').count() === 1, 'Settings opens');
    await frame.locator('.u-ss-merges').tap(); await nap(900);
    const sheet = frame.locator('.u-sheet[aria-label="Suggested merges"]');
    ok(await sheet.count() === 1, 'Suggested merges opens');
    ok(await frame.locator('.u-sheet.u-ss[aria-label="Suggested merges"] > .u-ss-body .u-merge-card').count() === 8, 'it is the Settings sheet with one bounded body holding all 8 cards');
    const p1 = await pill(); ok(!p1 || !p1.shown, 'no Wizard pill over the open sheet', p1);
    const geo = () => frame.evaluate(() => { const s = document.querySelector('.u-sheet[aria-label="Suggested merges"]'), b = s && s.querySelector('.u-ss-body'), h = s && s.querySelector('header');
      const r = s.getBoundingClientRect(); return { sheetH: Math.round(r.height), top: Math.round(r.top), bottom: Math.round(r.bottom), vh: innerHeight, body: b ? { st: Math.round(b.scrollTop), sh: b.scrollHeight, ch: b.clientHeight } : null, headTop: h ? Math.round(h.getBoundingClientRect().top) : null }; });
    const g0 = await geo(); seen.push('geometry before ' + JSON.stringify(g0));
    ok(g0.body && g0.sheetH >= g0.vh * 0.7, 'the sheet uses the phone height (at least 70% of the window)', g0);
    // Real touch swipes (CDP touch events) up inside the cards.
    const cdp = await ctx.newCDPSession(p);
    const box = await sheet.boundingBox();
    const swipe = async () => { const x = Math.round(box.x + box.width / 2), y0 = Math.round(box.y + box.height * 0.75), y1 = Math.round(box.y + box.height * 0.25);
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y: y0 }] });
      for (let i = 1; i <= 10; i++) { await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x, y: Math.round(y0 + (y1 - y0) * i / 10) }] }); await nap(16); }
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] }); await nap(500); };
    for (let i = 0; i < 8; i++) await swipe();
    const g1 = await geo(); seen.push('geometry after swipes ' + JSON.stringify(g1));
    ok(g1.body && g1.body.st > 0 && g1.body.st >= g1.body.sh - g1.body.ch - 2, 'touch swipes scroll the body to its end', g1.body);
    ok(g1.headTop === g0.headTop, 'title and X stay put while the list moves', [g0.headTop, g1.headTop]);
    ok(!posted.length, 'swipes merged or dismissed nothing', posted);
    const lastCard = frame.locator('.u-merge-card').last();
    const merge = lastCard.getByRole('button', { name: 'Merge' }), not = lastCard.getByRole('button', { name: 'Not the same' });
    ok(await onTop(merge) === 'frame' && await onTop(not) === 'frame', 'the last Merge and Not the same are under the finger', [await onTop(merge), await onTop(not)]);
    const mb = await merge.boundingBox(); ok(mb && mb.y + mb.height <= H, 'the last Merge is fully inside the window', mb);
    const list1 = await frame.evaluate(() => { const s = document.querySelector('#unified-inbox .u-ml-scroll, #unified-inbox .u-list, #unified-inbox'); return s ? s.scrollTop : -1; });
    ok(list1 === list0, 'the inbox behind did not scroll', [list0, list1]);
    if (out) { fs.mkdirSync(out, { recursive: true }); await p.screenshot({ path: path.join(out, 'shell-merges-end-' + W + 'x' + H + '.png') }); }
    // Back returns to Settings; X closes; the pill comes back.
    const backBtn = frame.locator('.u-sheet[aria-label="Suggested merges"] .u-ss-back');
    ok(await backBtn.count() === 1, 'Suggested merges has the Settings Back');
    if (await backBtn.count()) { await backBtn.tap(); await nap(700); }
    ok(await frame.locator('.u-sheet.u-ss[aria-label="Settings"]').count() === 1, 'Back returns to Settings');
    await frame.locator('.u-ss-x').tap(); await nap(900);
    const p2 = await pill(); ok(await frame.locator('.u-sheet').count() === 0 && p2 && p2.shown, 'closing the sheet brings the pill back', p2);
    ok(!posted.length, 'Back and Close merged or dismissed nothing', posted);
  } catch (e) { fails.push('probe ran: ' + e.message); }
  finally { await browser.close(); }
  ok(!errs.length, 'no page errors', errs.slice(0, 3));
  for (const s of seen) console.log('ok  ' + s);
  for (const f of fails) console.log('NOT ' + f);
  console.log(fails.length ? 'suggested merges in the shell: broken' : 'suggested merges in the shell: ok');
  process.exit(fails.length ? 1 : 0);
})();
