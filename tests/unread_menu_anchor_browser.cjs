'use strict';
// Issue 828: the Unread hold menu (issue 818's Mark all read) opens right above the held Unread tab as one compact
// row, its stem on the tab's centre, inside the window, never over the tab's label or count, the panel and the stem in
// the same fill: on Messenger's own bar at 320 and 393 px phones and in wide and narrow desktop windows, dark and light,
// with All and with Unread selected, by touch hold, right-click and the Menu key / Shift+F10, with and without saved
// tabs. Only opens and dismisses the menu (nothing is marked), so one stage serves every run.
// Wizard's own bar (the pill drawn by the shell): tests/unread_hold_shell_browser.cjs.
//   AGENT_STAGE_DIR=<dir> python tests/unread_divider_stage.py <port>   (background)
//   AGENT_STAGE_DIR=<dir> WIZARD_WEB_DIR=<wizard-ux>/web PLAYWRIGHT_MODULE=<playwright> node tests/unread_menu_anchor_browser.cjs [outdir]
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path');
const dir = process.env.AGENT_STAGE_DIR;
if (!dir) { console.error('AGENT_STAGE_DIR is required'); process.exit(2); }
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const out = path.resolve(process.argv[2] || dir); fs.mkdirSync(out, {recursive: true});
const WEB = process.env.WIZARD_WEB_DIR;
if (!WEB) { console.error('WIZARD_WEB_DIR is required (the shared WizardApp client)'); process.exit(2); }
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};
const nap = ms => new Promise(r => setTimeout(r, ms));
const LAYOUTS = [
  {name: 'phone-320-dark', viewport: {width: 320, height: 700}, touch: true, scheme: 'dark'},
  {name: 'phone-393-light', viewport: {width: 393, height: 852}, touch: true, scheme: 'light'},
  {name: 'desktop-wide-dark', viewport: {width: 1440, height: 900}, touch: false, scheme: 'dark'},
  {name: 'desktop-narrow-light', viewport: {width: 900, height: 800}, touch: false, scheme: 'light'},
];
const fails = [], seen = [];
const ok = (cond, what, detail) => (cond ? seen : fails).push(what + (detail !== undefined ? ' ' + JSON.stringify(detail) : ''));

(async () => {
  const browser = await chromium.launch();
  const run = async (L, saved) => {
    const ctx = await browser.newContext({viewport: L.viewport, ...(L.touch ? {isMobile: true, hasTouch: true} : {}), deviceScaleFactor: 2, colorScheme: L.scheme});
    await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
    await ctx.route('**/wizard-os-home/**', r => {
      const f = path.join(WEB, new URL(r.request().url()).pathname.replace(/^\/wizard-os-home\//, ''));
      return fs.existsSync(f) && fs.statSync(f).isFile() ? r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'text/plain', body: fs.readFileSync(f)}) : r.fulfill({status: 404, body: ''});
    });
    const page = await ctx.newPage(), errors = [], readAll = [];
    page.on('pageerror', e => errors.push(e.message));
    page.on('request', r => { if (r.url().endsWith('/api/unified/read-all')) readAll.push(r.url()); });
    const cdp = L.touch ? await ctx.newCDPSession(page) : null;
    await page.goto(st.origin + '/');
    await page.locator('.u-person').first().waitFor({timeout: 20000}); await nap(1500);
    // A light skin as Wizard hands it to its apps (the --wz-* tokens and html[data-color-scheme=light]).
    if (L.scheme === 'light') await page.evaluate(() => { const r = document.documentElement; r.dataset.colorScheme = 'light'; for (const [k, v] of Object.entries({base: '#f5f2ec', canvas: '#f5f2ec', surface: '#ffffff', panel: '#fbf8f3', text: '#211c17', 'text-secondary': '#62584c', 'text-muted': '#756958', accent: '#674a29', border: '#d4c7b8'})) r.style.setProperty('--wz-' + k, v); });
    const tag = L.name + (saved ? ' saved tabs' : '');
    const unread = () => page.locator('.u-ml-tab[data-tab=unread]');
    const geo = () => page.evaluate(() => {
      const p = document.querySelector('#u-overlay .u-tabmenu'), t = document.querySelector('.u-ml-tab[data-tab=unread]');
      if (!p) return null;
      const pr = p.getBoundingClientRect(), tr = t.getBoundingClientRect(), cs = getComputedStyle(p), stem = getComputedStyle(p, '::after');
      const label = t.querySelector('.u-ml-tab-text').getBoundingClientRect(), count = t.querySelector('.u-ml-tab-n');
      const ptr = parseFloat(p.style.getPropertyValue('--u-fm-ptr'));
      return {tip: Math.round((pr.left + ptr) * 10) / 10, centre: Math.round((tr.left + tr.width / 2) * 10) / 10, left: pr.left, right: pr.right, top: pr.top, W: innerWidth,
        stemBottom: pr.bottom + parseFloat(stem.height) - 1, tabTop: tr.top, labelTop: label.top, countTop: count && !count.hidden ? count.getBoundingClientRect().top : null,
        fill: cs.backgroundImage + ' ' + cs.backgroundColor, stemFill: stem.backgroundImage + ' ' + stem.backgroundColor, stem: stem.content !== 'none' && 'ptr' in p.dataset,
        rows: [...p.querySelectorAll('[role=menuitem]')].map(b => b.textContent.trim()), heads: p.querySelectorAll('.u-fm-h, .u-menu-head').length,
        scheme: document.documentElement.dataset.colorScheme || '', on: document.querySelector('.u-ml-tab.on')?.dataset.tab, tabs: [...document.querySelectorAll('.u-ml-tabs .u-ml-tab')].filter(b => b.getClientRects().length).map(b => b.dataset.tab)};
    });
    const check = (g, how) => {
      const w = tag + ' / ' + how;
      ok(!!g, w + ': the menu opens'); if (!g) return;
      ok(JSON.stringify(g.rows) === '["Mark all read"]' && g.heads === 0, w + ': one row, no heading', g.rows);
      ok(Math.abs(g.tip - g.centre) <= 1, w + ': the stem points at the centre of Unread', {tip: g.tip, centre: g.centre});
      ok(g.stem, w + ': it has the stem');
      ok(g.left >= 0 && g.right <= g.W, w + ': inside the window', {left: g.left, right: g.right, W: g.W});
      ok(g.stemBottom <= g.tabTop + 0.5 && g.stemBottom <= g.labelTop && (g.countTop == null || g.stemBottom <= g.countTop), w + ': clear of the tab, its label and count', {stemBottom: g.stemBottom, tabTop: g.tabTop});
      ok(g.tabTop - g.stemBottom <= 6, w + ': right above the tab', {stemBottom: g.stemBottom, tabTop: g.tabTop});
      ok(g.fill === g.stemFill, w + ': panel and stem share one fill', {fill: g.fill, stem: g.stemFill});
      ok(g.scheme === (L.scheme === 'light' ? 'light' : '') || L.scheme === 'dark', w + ': skin ' + L.scheme, g.scheme);
    };
    const holdIt = async () => {
      const b = await unread().boundingBox(), pt = {x: b.x + b.width / 2, y: b.y + b.height / 2};
      if (!L.touch) { await page.mouse.click(pt.x, pt.y, {button: 'right'}); await nap(600); return; }
      await cdp.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: [pt]}); await nap(700);
      await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []}); await nap(600);
    };
    const away = async () => { await page.mouse.click(Math.round(L.viewport.width / 2), 90); await nap(700); };
    const pick = async id => { await page.locator(`.u-ml-tab[data-tab=${id}]`).click(); await nap(500); };
    try {
      for (const sel of ['all', 'unread']) {
        await pick(sel);
        await holdIt(); const g = await geo(); check(g, (L.touch ? 'hold' : 'right-click') + ' with ' + sel + ' selected');
        ok(g && g.on === sel, tag + ': the hold did not change the selected tab (' + sel + ')', g && g.on);
        if (sel === 'all') await page.screenshot({path: path.join(out, 'unread-menu-' + L.name + (saved ? '-saved' : '') + '.png')});
        await away(); ok(!(await geo()), tag + ': an outside tap closes it');
        await unread().focus(); await page.keyboard.press(L.touch ? 'ContextMenu' : 'Shift+F10'); await nap(500);
        check(await geo(), (L.touch ? 'Menu key' : 'Shift+F10') + ' with ' + sel + ' selected');
        await page.keyboard.press('Escape'); await nap(600); ok(!(await geo()), tag + ': Escape closes it');
      }
      const own = await page.evaluate(() => document.querySelectorAll('.u-ml-tabs .u-ml-own').length);
      ok(saved ? own > 0 : own === 0, tag + (saved ? ': a saved tab is in the bar' : ': no saved tabs (a fresh stage)'), own);
      ok(readAll.length === 0, tag + ': nothing was marked read', readAll.length);
      ok(!errors.length, tag + ': no page errors', errors.slice(0, 3));
    } catch (e) { fails.push(tag + ': ' + e.message); }
    return {ctx, page};
  };
  try {
    for (const L of LAYOUTS) await (await run(L, false)).ctx.close();
    // Saved tabs (switch filter-tabs): turn it on and save one tab (WhatsApp), then the same in every layout.
    const {ctx, page} = await run(LAYOUTS[3], false);
    await page.evaluate(async () => {
      const s = await (await fetch('api/view/session', {credentials: 'same-origin'})).json(), csrf = s.result?.csrf_token || s.csrf_token;
      const r = await fetch('api/view/switches', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json', 'X-Wizard-Switch': '1', 'X-Messenger-CSRF': csrf}, body: JSON.stringify({id: 'filter-tabs', on: true})});
      if (!r.ok) throw new Error('switch ' + r.status);
      document.dispatchEvent(new Event('visibilitychange'));
    });
    await nap(1500);
    if (!(await page.locator('.u-ml-own').count())) {
      await page.locator('.u-ml-pick').click(); await nap(300);
      await page.locator('.u-fmenu .u-fm-micon[title="WhatsApp"]').click(); await nap(300);
      await page.mouse.click(450, 90); await nap(700);
      await page.locator('.u-ml-add').click(); await nap(800);
    }
    await ctx.close();
    for (const L of LAYOUTS) await (await run(L, true)).ctx.close();
  } catch (e) { fails.push('probe ran: ' + e.message); }
  finally { await browser.close(); }
  for (const s of seen) console.log('ok  ' + s);
  for (const f of fails) console.log('NOT ' + f);
  console.log(fails.length ? 'unread menu anchor: broken (' + fails.length + ')' : 'unread menu anchor: ok (' + seen.length + ' checks)');
  process.exit(fails.length ? 1 : 0);
})();
