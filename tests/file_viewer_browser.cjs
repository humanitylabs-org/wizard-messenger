// Issue 713: tapping a file someone sent (a Markdown note, a text file, a PDF, a zip) opens it in Wizard's own viewer
// (Markdown rendered, text as text, PDF inline or the file card with Download), not as a bare download. Runs the real
// Wizard shell (SHELL_DIR = a wizard-ux checkout) with Messenger's static/ at /messenger/ over a stand-in API, inside
// Playwright (no ports), on the phone (393 px) and in the desktop shell. With a shell whose WizardApp.media has no
// `files` (an older Wizard), the tap downloads exactly as before. Photos still open as photos.
// SHELL_DIR=<ux> PLAYWRIGHT_MODULE=~/work/pw/node_modules/playwright node tests/file_viewer_browser.cjs [outdir]
// Exit 0 holds, 1 broken, 77 cannot run.
const fs = require('fs'), path = require('path');
let chromium; try { ({chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright')); } catch { console.log('no playwright'); process.exit(77); }
const SHELL = process.env.SHELL_DIR ? path.resolve(process.env.SHELL_DIR, 'web') : '';
if (!SHELL || !fs.existsSync(path.join(SHELL, 'core/app-client.js'))) { console.log('set SHELL_DIR to a wizard-ux checkout'); process.exit(77); }
const STATIC = path.resolve(__dirname, '..', 'static'), out = path.resolve(process.argv[2] || 'file-viewer-shots');
fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.mjs': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.png': 'image/png', '.json': 'application/json', '.woff2': 'font/woff2', '.webmanifest': 'application/manifest+json'};
const now = Date.now(), min = 60e3;
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAYAAABytg0kAAAAFklEQVR4AWP4z8DwHwyBNIwBYwBkAFHiB/m3m8yxAAAAAElFTkSuQmCC', 'base64');
const FILES = {
  'ana-md': {name: 'notes.md', mime: 'text/markdown', body: Buffer.from('# Trip notes\n\n- pack **boots**\n- book the [hut](https://example.com)\n')},
  'ana-txt': {name: 'readme.txt', mime: 'text/plain', body: Buffer.from('plain words, not markdown\n# not a heading\n')},
  'ana-pdf': {name: 'report.pdf', mime: 'application/pdf', body: Buffer.from('%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj 2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n')},
  'ana-zip': {name: 'photos.zip', mime: 'application/zip', body: Buffer.from('PK\x05\x06' + '\0'.repeat(18), 'binary')},
};
const person = {id: 'ana', display_name: 'Ana Souza', avatar: null, identities: [{id: 'ana-i', network: 'whatsapp', kind: 'person', label: 'Ana'}], labels: [], unread: 0, unread_mentions: 0, muted: false, low_priority: false, last: {text: 'photos.zip', timestamp: now - min, outgoing: false}, language: '', peer_read_ts: 0};
const msg = (id, i, extra) => ({id, sender: 'Ana Souza', outgoing: false, original: extra.original || '', translated: '', timestamp: now - (20 - i) * min, identity_id: 'ana-i', network: 'whatsapp', reactions: [], ...extra});
const MESSAGES = [
  msg('ana-t', 0, {original: 'Files for the trip', msgtype: 'm.text'}),
  msg('ana-pic', 1, {original: 'lake.png', msgtype: 'm.image', media: {filename: 'lake.png', size: PNG.length, mime: 'image/png', w: 2, h: 2}}),
  ...Object.entries(FILES).map(([id, f], i) => msg(id, 2 + i, {original: f.name, msgtype: 'm.file', media: {filename: f.name, size: f.body.length, mime: f.mime}})),
];
const APP = {id: 'messenger', name: 'Messenger', url: '/messenger/', source: 'apps.json', colors: ['#3f8cff', '#1b4ab8']};
const fails = [], seen = [];
const ok = (cond, what, detail) => (cond ? seen : fails).push(what + (cond || detail === undefined ? '' : ' ' + JSON.stringify(detail)));
const serveFile = (route, file) => fs.existsSync(file) && fs.statSync(file).isFile() ? route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)}) : route.fulfill({status: 404, body: ''});
async function messenger(route, rel, url) {
  const json = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
  if (rel === 'api/view/session') return json({authenticated: true, csrf_token: 'fixture'});
  if (rel === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: []})});
  if (rel === 'api/status') return json({state: 'ready', account_configured: true});
  if (rel === 'api/identity') return json({identity: {account_id: '11'.repeat(32), npub: 'npub1fixture', display_name: 'Owner'}});
  if (['api/contacts', 'api/invites', 'api/dms'].includes(rel)) return json({contacts: [], invites: [], dms: []});
  if (rel === 'api/unified/people') return json({people: [person], seq: 5});
  if (rel === 'api/unified/groups') return json({groups: [], seq: 5});
  if (rel === 'api/unified/labels') return json({labels: [], rev: 1});
  if (rel === 'api/unified/people/ana') return json({person, messages: MESSAGES, has_more: false, next_cursor: null, seq: 5, typing: []});
  if (rel.startsWith('api/unified/media/')) {
    const id = rel.slice(18), f = FILES[id], save = url.searchParams.get('save');
    if (id === 'ana-pic') return route.fulfill({status: 200, headers: {'Content-Type': 'image/png'}, body: PNG});
    if (!f) return route.fulfill({status: 404, body: ''});
    // The box answers a file as an attachment under its name (save=<name> too).
    return route.fulfill({status: 200, headers: {'Content-Type': f.mime, 'Content-Disposition': `attachment; filename="${save || f.name}"`, 'Content-Length': String(f.body.length)}, body: f.body});
  }
  if (rel.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 15000)); return json({seq: 5}).catch(() => {}); }
  if (rel.startsWith('api/')) return json({});
  return serveFile(route, path.join(STATIC, rel || 'index.html'));
}
async function run(browser, desktop) {
  const tag = desktop ? 'desktop' : 'phone';
  const ctx = await browser.newContext(desktop ? {viewport: {width: 1280, height: 820}, acceptDownloads: true} : {viewport: {width: 393, height: 852}, isMobile: true, hasTouch: true, deviceScaleFactor: 2, acceptDownloads: true});
  await ctx.addInitScript(app => {
    if (window !== top) return;
    localStorage.setItem('wos.coached', 'true'); localStorage.setItem('wos.tour.done', '1'); localStorage.setItem('wux.apps.v1', JSON.stringify([app]));
  }, APP);
  await ctx.route('https://x.test/**', async route => {
    const u = new URL(route.request().url()), pn = decodeURIComponent(u.pathname);
    if (pn.startsWith('/wizard-os-home/')) return serveFile(route, path.join(SHELL, pn.slice(16) || 'index.html'));
    if (pn.startsWith('/messenger/')) return messenger(route, pn.slice(11), u);
    const j = (b, s = 200) => route.fulfill({status: s, contentType: 'application/json', body: JSON.stringify(b)});
    if (pn === '/wizard/v1/apps') return j({apps: [APP]});
    if (pn === '/wizard/hermes/api/sessions') return j({sessions: []});
    return j({}, route.request().method() === 'GET' ? 404 : 403);
  });
  const p = await ctx.newPage(), errs = [], downloads = [];
  p.on('pageerror', e => errs.push(e.message));
  p.on('download', d => downloads.push(d));
  await p.goto('https://x.test/wizard-os-home/' + (desktop ? 'desktop.html' : 'index.html?phone'));
  await p.waitForFunction(() => !!(window.__wos || window.__wux || window.WizOpenApp), null, {timeout: 30000});
  await p.waitForTimeout(3000);
  if (desktop) { await p.mouse.move(640, 400); await p.evaluate(() => window.WizOpenApp('messenger')); }
  else await p.locator('[data-sec=slot]').first().click();
  let frame = null;
  for (let i = 0; i < 40 && !frame; i++) { await p.waitForTimeout(400); frame = p.frames().find(f => f.url().includes('/messenger/')); }
  if (!frame) { ok(false, `${tag}: Messenger frame opened`); await ctx.close(); return; }
  { const row = frame.locator('.u-ml-row', {hasText: 'Ana Souza'}).first(); await row.waitFor({timeout: 20000}); await p.waitForTimeout(1500); await (desktop ? row.click() : row.evaluate(e => e.click())); }
  await frame.locator('.u-file', {hasText: 'notes.md'}).waitFor({timeout: 15000});
  const files = await frame.evaluate(() => window.WizardApp?.media?.files === true);
  console.log(`${tag}: shell WizardApp.media.files = ${files}`);
  const viewer = () => p.evaluate(() => { const v = document.querySelector('.mviewer'); if (!v || v.hidden) return null; const st = v.querySelector('.mv-stage');
    return {title: v.querySelector('.mv-ti b')?.textContent || '', kind: v.dataset.kind, h1: st.querySelector('.md-doc h1')?.textContent || '', li: st.querySelectorAll('.md-doc li').length,
      link: st.querySelector('.md-doc a')?.getAttribute('href') || '', pre: st.querySelector('pre')?.textContent || '', pdf: !!st.querySelector('iframe.mv-pdf'), card: st.querySelector('.mv-file b')?.textContent || '',
      copy: !v.querySelector('[data-mv=copy]').hidden, save: v.querySelector('.mv-bar [data-mv=save]')?.textContent || ''}; });
  const close = async () => { await p.locator('.mviewer [data-mv=close]').click(); await p.waitForTimeout(400); };
  const tap = async name => { const n = downloads.length; await frame.locator('.u-file', {hasText: name}).first().click(); await p.waitForTimeout(1500); return downloads.length > n; };
  if (!files) {
    // An older Wizard (no media.files): the tap downloads exactly as before, no viewer.
    const dl = await tap('notes.md');
    await p.screenshot({path: path.join(out, `${tag}-old-shell.png`)});
    ok(dl && downloads.at(-1).suggestedFilename() === 'notes.md', `${tag}: older shell: notes.md downloads as before`, downloads.map(d => d.suggestedFilename()));
    ok(!(await viewer()), `${tag}: older shell: no viewer opens`);
  } else {
    let dl = await tap('notes.md'), v = await viewer();
    await p.screenshot({path: path.join(out, `${tag}-notes-md.png`)});
    ok(!dl, `${tag}: notes.md tap starts no download`);
    ok(v && v.title === 'notes.md' && v.h1 === 'Trip notes' && v.li === 2 && v.link === 'https://example.com', `${tag}: notes.md opens in Wizard's viewer, Markdown rendered, titled notes.md`, v);
    ok(v?.copy, `${tag}: Copy shown for the Markdown`);
    // Download in the viewer saves the original under its name.
    const n = downloads.length; await p.locator('.mviewer .mv-bar [data-mv=save]').click(); await p.waitForTimeout(2000);
    ok(downloads.length > n && downloads.at(-1).suggestedFilename() === 'notes.md', `${tag}: Download in the viewer saves notes.md`, downloads.map(d => d.suggestedFilename()));
    const saved = downloads.length > n ? fs.readFileSync(await downloads.at(-1).path()) : Buffer.alloc(0);
    ok(saved.equals(FILES['ana-md'].body), `${tag}: the saved notes.md is the original file`, saved.toString().slice(0, 80));
    await close();
    ok(!(await viewer()) && await frame.locator('.u-file', {hasText: 'notes.md'}).isVisible(), `${tag}: × closes the viewer back to the chat`);
    dl = await tap('readme.txt'); v = await viewer();
    ok(!dl && v?.title === 'readme.txt' && /# not a heading/.test(v.pre) && !v.h1, `${tag}: readme.txt opens as plain text`, v);
    await close();
    dl = await tap('report.pdf'); v = await viewer();
    await p.screenshot({path: path.join(out, `${tag}-report-pdf.png`)});
    const pdfInline = await p.evaluate(() => navigator.pdfViewerEnabled === true);
    ok(!dl && v?.title === 'report.pdf' && (pdfInline ? v.pdf : v.card === 'report.pdf'), `${tag}: report.pdf opens in the viewer (${pdfInline ? 'inline' : 'file card: this browser has no PDF reader'})`, v);
    await close();
    dl = await tap('photos.zip'); v = await viewer();
    await p.screenshot({path: path.join(out, `${tag}-zip.png`)});
    ok(!dl && v?.title === 'photos.zip' && v.card === 'photos.zip', `${tag}: photos.zip shows the viewer's file card`, v);
    await close();
    // A Markdown file staged in the composer opens in the viewer too.
    const input = frame.locator('.u-composer input[type=file], form input[type=file]').first();
    await input.waitFor({state: 'attached', timeout: 10000});
    await input.setInputFiles({name: 'plan.md', mimeType: 'text/markdown', buffer: Buffer.from('# Plan\n\n1. one\n2. two\n')});
    const chip = frame.locator('.u-attach-strip .ch-att', {hasText: 'plan.md'}).first();
    await chip.waitFor({timeout: 10000}); await p.waitForTimeout(500);
    ok(await chip.getAttribute('role') === 'button', `${tag}: the staged plan.md chip can be opened`);
    dl = await (async () => { const n = downloads.length; await chip.locator('.ch-attname, b, span').first().click().catch(() => chip.click()); await p.waitForTimeout(1500); return downloads.length > n; })();
    v = await viewer();
    await p.screenshot({path: path.join(out, `${tag}-tray-md.png`)});
    ok(!dl && v?.title === 'plan.md' && v.h1 === 'Plan' && v.li === 2, `${tag}: a staged plan.md opens rendered in the viewer`, v);
    if (v) await close();
    ok(await chip.isVisible(), `${tag}: the staged file stays in the tray`);
    // Back (the shell's Back / Esc) closes it too.
    await tap('notes.md'); await p.keyboard.press('Escape'); await p.waitForTimeout(400);
    ok(!(await viewer()), `${tag}: Esc/Back closes the viewer`);
  }
  // Photos open exactly as before (Wizard's viewer, kind image).
  await frame.locator('.u-photo, .u-media img, .u-bubble img').first().click().catch(() => {});
  await p.waitForTimeout(1200);
  const pv = await viewer();
  ok(pv?.kind === 'image', `${tag}: a photo still opens as a photo in Wizard's viewer`, pv);
  if (pv) await close();
  ok(!errs.length, `${tag}: no page errors`, errs);
  await ctx.close();
}
(async () => {
  const browser = await chromium.launch();
  try { for (const desktop of [false, true]) if (!process.env.ONLY || process.env.ONLY === (desktop ? 'desktop' : 'phone')) await run(browser, desktop); }
  finally { await browser.close(); }
  for (const s of seen) console.log('ok   ' + s);
  for (const f of fails) console.log('FAIL ' + f);
  process.exit(fails.length ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
