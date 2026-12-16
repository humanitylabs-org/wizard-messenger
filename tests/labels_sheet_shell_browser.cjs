'use strict';
// Issue 823 in Wizard's real phone shell (WIZARD_WEB_DIR = a wizard-ux web/ folder) with this checkout's Messenger over
// a stand-in Messenger API, all inside Playwright (no ports). Wizard draws Messages' All · Unread · Filter as a floating
// pill over the bottom of Messenger's frame. With 24 labels, a chat's Labels sheet and Manage labels scroll to their
// end and every bottom control (Manage labels, New label, Create) is the topmost thing under a finger: while a sheet is
// open Messenger hands Wizard no tabs, and they come back when it closes. The Filter menu keeps Wizard's pill.
// Usage: WIZARD_WEB_DIR=<wizard-ux>/web PLAYWRIGHT_MODULE=<playwright> [QA_OUT=dir] node tests/labels_sheet_shell_browser.cjs
const fs = require('node:fs'), path = require('node:path');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const web = process.env.WIZARD_WEB_DIR, MSG = path.resolve(__dirname, '..', 'static');
if (!web || !fs.existsSync(path.join(web, 'core', 'app-services.js'))) { console.log('WIZARD_WEB_DIR must be a wizard-ux web/ folder'); process.exit(77); }
const W = +(process.env.QA_W || 412), H = 892, out = process.env.QA_OUT || '';
const TYPES = { '.js': 'application/javascript', '.mjs': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.png': 'image/png', '.json': 'application/json', '.woff2': 'font/woff2', '.webmanifest': 'application/manifest+json' };
const now = Date.now();
const person = (id, name, net, text, unread, ago, labels = []) => ({ id, display_name: name, avatar: null, identities: [{ id: id + '-i', network: net, kind: 'person', label: name }], labels, unread, unread_mentions: 0, muted: false, low_priority: false, last: { text, timestamp: now - ago * 60e3, outgoing: false }, language: '', peer_read_ts: 0 });
const PEOPLE = Array.from({ length: 30 }, (_, i) => person('p' + i, 'Person ' + String(i).padStart(2, '0'), ['signal', 'whatsapp', 'telegram'][i % 3], 'Hello', i % 4 ? 0 : 1, 10 + i * 9));
const LABELS = Array.from({ length: 24 }, (_, i) => ({ name: 'Label ' + String(i + 1).padStart(2, '0'), chats: 0 }));
const APP = { id: 'messenger', name: 'Messenger', url: '/messenger/', source: 'apps.json', kind: 'wizard', provides: ['messaging'], colors: ['#3f8cff', '#1b4ab8'] };
const NOTES = { id: 'notes', name: 'Notes', url: '/notes/', source: 'apps.json', kind: 'wizard' };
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
    // A chat's Labels (hold the row: the context menu), scrolled to its end.
    await frame.locator('#unified-inbox .u-ml-row').nth(2).click({ button: 'right' }); await nap(500);
    await frame.getByRole('menuitem', { name: 'Labels' }).click(); await nap(700);
    const sheet = frame.locator('.u-sheet.u-ss[aria-label="Labels"]'); ok(await sheet.count() === 1, 'Labels opens as the Settings sheet');
    const p1 = await pill(); ok(!p1 || !p1.shown, 'no Wizard pill over an open sheet', p1);
    await frame.locator('.u-ss-body').evaluate(b => { b.scrollTop = b.scrollHeight; }); await nap(300);
    const manage = frame.getByRole('button', { name: 'Manage labels' });
    ok(await onTop(manage) === 'frame', 'Manage labels is under the finger at the end of the list', await onTop(manage));
    if (out) { fs.mkdirSync(out, { recursive: true }); await p.screenshot({ path: path.join(out, 'shell-labels-end.png') }); }
    await manage.tap(); await nap(700);
    const mg = frame.locator('.u-sheet.u-ss.u-manage-labels'); ok(await mg.count() === 1, 'a tap on Manage labels opens it');
    await frame.locator('.u-ss-body').evaluate(b => { b.scrollTop = b.scrollHeight; }); await nap(300);
    const input = frame.getByLabel('New label name'), create = frame.getByRole('button', { name: 'Create' });
    ok(await onTop(input) === 'frame' && await onTop(create) === 'frame', 'New label and Create are under the finger', [await onTop(input), await onTop(create)]);
    ok(await onTop(frame.locator('.u-label-manage').last()) === 'frame', 'the last label is under the finger');
    await input.tap(); await nap(300);
    ok(await frame.evaluate(() => document.activeElement?.getAttribute('aria-label')) === 'New label name', 'a tap focuses New label');
    if (out) await p.screenshot({ path: path.join(out, 'shell-manage-end.png') });
    // Back returns to the picker; X closes it and Wizard's pill comes back.
    await frame.locator('.u-ss-back').tap(); await nap(600);
    ok(await frame.locator('.u-sheet.u-ss[aria-label="Labels"]').count() === 1, 'Back returns to the chat Labels');
    await frame.locator('.u-ss-x').tap(); await nap(900);
    const p2 = await pill(); ok(await frame.locator('.u-sheet').count() === 0 && p2 && p2.shown, 'closing the sheet brings the pill back', p2);
    // The Filter menu is not a sheet: Wizard's pill stays under it.
    const filt = p.locator('.wapp-tabs button[data-tab=filter], .wapp-tabs button').last(); await filt.tap(); await nap(800);
    const p3 = await pill(); ok(p3 && p3.shown, 'the Filter menu keeps the pill', p3);
    await p.mouse.click(W / 2, 140); await nap(700);
  } catch (e) { fails.push('probe ran: ' + e.message); }
  finally { await browser.close(); }
  ok(!errs.length, 'no page errors', errs.slice(0, 3));
  for (const s of seen) console.log('ok  ' + s);
  for (const f of fails) console.log('NOT ' + f);
  console.log(fails.length ? 'label sheets in the shell: broken' : 'label sheets in the shell: ok');
  process.exit(fails.length ? 1 : 0);
})();
