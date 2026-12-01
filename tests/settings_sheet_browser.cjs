// Issue 559 (app switch settings-sheet, off by default): Messenger Settings is one bottom sheet in the look of Wizard's
// apps menu (wizard-ux .ap-panel): opaque, 18 px corners, the skin's border, 44 px rows, a grab handle, "Settings" and a
// round X pinned on top (a hairline under them once the list scrolls), then one list: Accounts (one row per network with
// its account line, Connected as words or a Connect pill), Agent access (one row per agent, what it may do as the second
// line, › to its page), More (My QR codes ›, Suggested merges with its count and a one-line description ›,
// Notifications as a switch, Inbox view, the Agent and Reports rows), Try new features. Swipe down from the top, a tap
// outside, the X and Back each close it. Wizard's title bar then carries only Search and Settings, so "Messenger" fits.
// Switch off: today's title-bar tools and today's Settings sheet.
// Synthetic API only, no container: PLAYWRIGHT_MODULE=... node tests/settings_sheet_browser.cjs [outdir]
// SHOTS_ONLY=1 writes the 412 px pitch shots (off-<skin>.png, on-<skin>.png) and stops.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'settings-sheet-shots');
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const SWITCH = 'settings-sheet';
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const now = Date.now(), min = 60e3;
const base = (id, name, net, text, unread, ago, extra = {}) => ({id, display_name: name, avatar: null, identities: [{id: id + '-i', network: net, kind: 'person', label: name}], labels: [], unread, muted: false, low_priority: false, last: {text, timestamp: now - ago * min, outgoing: false}, language: '', peer_read_ts: 0, ...extra});
const PROVIDERS = [
  {network: 'whatsapp', label: 'WhatsApp', supported: true, state: 'connected', logins: [{name: '+1 415 555 0100'}], flows: [{id: 'qr'}]},
  {network: 'telegram', label: 'Telegram', supported: true, state: 'connected', logins: [{name: '@robert'}], flows: [{id: 'qr'}]},
  {network: 'slack', label: 'Slack', supported: true, state: 'connected', logins: [{name: 'Humanity Labs'}], flows: []},
  {network: 'signal', label: 'Signal', supported: true, state: 'disconnected', logins: [], flows: [{id: 'qr'}]},
  {network: 'instagram', label: 'Instagram', supported: true, state: 'not_configured', logins: [], flows: []},
  {network: 'kakaotalk', label: 'KakaoTalk', supported: false, state: 'unsupported', logins: [], flows: []}];
const AGENTS = {wizard_agents: [{id: 'hermes', label: 'Hermes', level: 'draft_only'}, {id: 'nebula', label: 'Nebula', level: 'read_only'}],
  wizard_levels: [{id: 'no_access', label: 'No access'}, {id: 'read_only', label: 'Read only'}, {id: 'draft_only', label: 'Draft only', recommended: true}, {id: 'draft_and_send', label: 'Draft and send'}],
  gateway_connected: true, agents: [], levels: [], log: []};
const LONG = 'Neighbourhood book club and friends';
const PEOPLE = [base('ana', 'Ana Silva', 'whatsapp', 'Are we still on for dinner tonight?', 2, 1, {labels: ['Family']}), base('ben', 'Ben Okafor', 'signal', 'Sent you the photos from Saturday', 0, 12, {labels: ['Work']}),
  base('chloe', 'Chloe Martin', 'telegram', 'Haha yes exactly', 1, 45, {labels: ['Friends']}), base('dan', 'Dan Wu', 'line', 'See you tomorrow', 0, 120, {labels: ['Family']}),
  base('eve', 'Eve Adams', 'whatsapp', 'Lunch on Friday?', 0, 200, {medium_priority: true}), base('finn', 'Finn Berg', 'signal', 'Got it, thanks', 3, 300, {low_priority: true}),
  base('gia', 'Gia Rossi', 'telegram', 'Photos are up', 0, 400, {labels: [LONG]}), base('hal', 'Hal Moore', 'line', 'On my way', 0, 500),
  base('ivy', 'Ivy Chen', 'whatsapp', 'Call me later', 0, 600), base('jon', 'Jon Park', 'signal', 'Sounds good', 0, 700)];
const GROUPS = [{...base('g-team', 'Team lunch', 'telegram', 'Pizza?', 1, 30), identities: [{id: 'g-team-i', network: 'telegram', kind: 'group', label: 'Team lunch'}]}];
const LABELS = ['Family', 'Friends', 'Work', LONG];
// Two Wizard skins as their apps get them (wizard-ux core/appearance-host.js tokens), Roboto as the UI font.
const SKINS = {
  nebula: {scheme: 'dark', tokens: {canvas: 'transparent', base: '#0b0817', surface: 'color-mix(in srgb, #f3efff 6%, transparent)', 'surface-raised': 'color-mix(in srgb, #f3efff 10%, transparent)', text: '#f3efff', 'text-secondary': '#b9b0d8', 'text-muted': '#7d74a3', border: 'rgba(205,190,255,.24)', accent: '#b99bff', 'on-accent': '#0b0817', 'font-ui': 'Roboto, system-ui, sans-serif'}},
  light: {scheme: 'light', tokens: {canvas: 'transparent', base: '#f6f3ec', surface: 'color-mix(in srgb, #1d1b17 6%, transparent)', 'surface-raised': 'color-mix(in srgb, #1d1b17 10%, transparent)', text: '#1d1b17', 'text-secondary': '#4a463e', 'text-muted': '#7a7468', border: 'rgba(60,50,30,.18)', accent: '#6b4bd8', 'on-accent': '#fffdf8', 'font-ui': 'Roboto, system-ui, sans-serif'}},
};

async function open(browser, {w = 390, h = 844, shell = 'phone', on, skin = 'nebula', barTools = true, tweaks = ''}) {
  const mobile = w < 600, state = {on, levels: []};
  const ctx = await browser.newContext({viewport: {width: w, height: h}, deviceScaleFactor: 1, isMobile: mobile, hasTouch: mobile, colorScheme: SKINS[skin].scheme});
  await ctx.addInitScript(({skin, barTools}) => {
    if (window === top) return; // the stand-in Wizard page
    const noop = () => {};
    window.__bar = {tools: null, fn: null};
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: h => { window.__back = h; }}, on: noop, nav: {}, toast: noop, badge: {set: noop},
      titlebar: {set: (tools, fn) => { window.__bar.tools = tools; window.__bar.fn = fn; return Promise.resolve(barTools); }}};
    const mark = () => {
      const r = document.documentElement; if (!r) return false;
      r.dataset.wzHosted = ''; r.dataset.colorScheme = skin.scheme;
      for (const [k, v] of Object.entries(skin.tokens)) r.style.setProperty('--wz-' + k, v);
      return true;
    };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
  }, {skin: SKINS[skin], barTools});
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const ownKey = '11'.repeat(32), identity = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
  await page.route('https://messenger.test/**', async route => {
    const url = new URL(route.request().url()), p = url.pathname.slice(1);
    const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
    if (p === 'wizard.html') return route.fulfill({status: 200, contentType: 'text/html', body: `<!doctype html><html data-shell="${shell}" data-tweaks="${tweaks}"><meta name="viewport" content="width=device-width,initial-scale=1"><body style="margin:0;background:${SKINS[skin].tokens.base}"><iframe id="app" src="/" style="display:block;border:0;width:${w}px;height:${h}px"></iframe></body></html>`});
    if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
    if (p === 'api/view/switches') {
      if (route.request().method() === 'POST') { const b = JSON.parse(route.request().postData() || '{}'); if (b.id === SWITCH && 'on' in b) state.on = b.on; }
      return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: [
        {id: SWITCH, name: 'Settings in one list', description: '', on: state.on, default: false, issues: ['humanitylabs-org/wizard-messenger#559'], tried: false, vote: null}]})});
    }
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity});
    if (p === 'api/contacts') return ok({contacts: []});
    if (p === 'api/invites') return ok({invites: []});
    if (p === 'api/dms') return ok({dms: []});
    if (p === 'api/unified/connectors') return ok({providers: PROVIDERS});
    if (p === 'api/view/agents') {
      if (route.request().method() === 'POST') return ok({});
      return ok(AGENTS);
    }
    if (p.startsWith('api/view/agents/wizard/') && route.request().method() === 'POST') { const b = JSON.parse(route.request().postData() || '{}'); state.levels.push([p.split('/').pop(), b.level]); const a = AGENTS.wizard_agents.find(x => x.id === p.split('/').pop()); if (a) a.level = b.level; return ok({}); }
    if (p === 'api/unified/merge-suggestions') return ok({suggestions: [{id: 'm1', people: []}, {id: 'm2', people: []}]});
    if (p === 'api/unified/qr-codes') return ok({codes: [{network: 'whatsapp', value: '+14155550100', shown: true}]});
    if (p === 'api/view/push') return ok({enabled: true, scope: '/', worker: '/push-sw.js', public_key: 'AAAA'});
    if (p === 'api/unified/people') return ok({people: PEOPLE, seq: 5});
    if (p === 'api/unified/groups') return ok({groups: GROUPS, seq: 5});
    if (p === 'api/unified/labels') return ok({labels: LABELS.map(name => ({name, chats: 1})), rev: 1});
    if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
    if (p.startsWith('api/')) return ok({});
    const file = path.join(root, p || 'index.html');
    if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
  });
  await page.goto('https://messenger.test/wizard.html');
  const app = page.frameLocator('#app'), frame = () => page.frames().find(f => f !== page.mainFrame());
  await app.locator('.u-person', {hasText: 'Ana Silva'}).first().waitFor({timeout: 20000});
  await page.waitForTimeout(1200); // the box's switch answer (300 ms after mount) and a repaint
  await frame().evaluate(() => document.fonts.ready);
  return {ctx, page, app, frame, errors, state};
}


async function look(frame) {
  return frame().evaluate(() => {
    const seen = n => !!n && n.getClientRects().length > 0 && n.getBoundingClientRect().width > 0 && getComputedStyle(n).visibility !== 'hidden' && getComputedStyle(n).display !== 'none';
    const box = n => { const b = n.getBoundingClientRect(); return {t: Math.round(b.top), b: Math.round(b.bottom), l: Math.round(b.left), r: Math.round(b.right), h: Math.round(b.height), w: Math.round(b.width)}; };
    const sheet = document.querySelector('#u-overlay .u-sheet'), ss = sheet && sheet.classList.contains('u-ss') ? sheet : null;
    const out = {tools: window.__bar.tools ? window.__bar.tools.map(t => t.id) : null, overlay: sheet ? sheet.querySelector('h2')?.textContent : null, ss: !!ss,
      header: [...document.querySelectorAll('.u-header .u-head-actions > button')].filter(seen).map(b => b.getAttribute('aria-label'))};
    if (!ss) return out;
    const cs = getComputedStyle(ss), head = ss.querySelector('.u-ss-head'), body = ss.querySelector('.u-ss-body');
    out.panel = {...box(ss), radius: cs.borderRadius, bg: cs.backgroundColor, img: cs.backgroundImage, border: cs.borderTopWidth + ' ' + cs.borderTopStyle, grab: seen(ss.querySelector('.grabber'))};
    out.head = {...box(head), line: getComputedStyle(head).borderBottomColor, title: head.querySelector('h2').textContent, titleLeft: Math.round(head.querySelector('h2').getBoundingClientRect().left - ss.getBoundingClientRect().left),
      x: (() => { const x = head.querySelector('.u-ss-x'); const r = x.getBoundingClientRect(); return {right: Math.round(ss.getBoundingClientRect().right - r.right), label: x.getAttribute('aria-label'), round: getComputedStyle(x, '::before').borderRadius}; })()};
    out.scroll = {top: body.scrollTop, h: body.scrollHeight, ch: body.clientHeight};
    out.heads = [...ss.querySelectorAll('.u-ss-h, .u-blocked > .u-more-head')].filter(seen).map(h => h.textContent.trim());
    out.accounts = [...ss.querySelectorAll('.c-row')].filter(seen).map(r => ({name: r.querySelector('.c-row-name').textContent, sub: r.querySelector('.c-row-sub')?.textContent || '', state: r.querySelector('.c-row-state')?.textContent || '', pill: r.querySelector('.c-row-pill')?.textContent || '', icon: !!r.querySelector('.c-row-icon .c-mark'), h: Math.round(r.getBoundingClientRect().height)}));
    out.rows = [...ss.querySelectorAll('.u-ss-row')].filter(seen).map(r => ({name: r.querySelector('.u-ss-nm')?.textContent || '', sub: r.querySelector('.u-ss-sub:not([hidden])')?.textContent || '', chev: !!r.querySelector('.u-ss-chev'), count: r.querySelector('.u-ss-count:not([hidden])')?.textContent || '', role: r.getAttribute('role') || '', checked: r.getAttribute('aria-checked'), h: Math.round(r.getBoundingClientRect().height), size: getComputedStyle(r).fontSize}));
    out.drafts = seen(ss.querySelector('.u-more-agent-drafts-pick'));
    out.kit = !!ss.querySelector('.u-try-kit');
    out.hsize = getComputedStyle(ss.querySelector('.u-ss-h')).fontSize;
    return out;
  });
}
const shot = (r, name) => r.page.screenshot({path: path.join(out, name)});
const opaque = c => !/rgba\(.*,\s*0(\.\d+)?\)$/.test(c) && c !== 'transparent';
const openSettings = async r => { await r.frame().evaluate(() => window.__bar.fn({id: 'settings'})); await r.app.locator('.u-ss .c-row').first().waitFor({timeout: 5000}); await r.app.locator('.u-ss .u-ss-agent').first().waitFor({timeout: 5000}); await r.page.waitForTimeout(500); };
const closed = async r => { await r.page.waitForTimeout(450); return r.frame().evaluate(() => !document.getElementById('u-overlay')); };
async function swipe(r, from, dy) {
  const c = await r.page.context().newCDPSession(r.page);
  const pt = y => [{x: from.x, y}];
  await c.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: pt(from.y)});
  for (let k = 1; k <= 6; k++) { await c.send('Input.dispatchTouchEvent', {type: 'touchMove', touchPoints: pt(from.y + dy * k / 6)}); await r.page.waitForTimeout(16); }
  await c.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []});
  await c.detach();
}

(async () => {
  const browser = await chromium.launch({args: ['--no-sandbox']});
  try {
    if (process.env.SHOTS_ONLY) {
      for (const skin of Object.keys(SKINS)) {
        const off = await open(browser, {w: 412, h: 860, on: false, skin}); await off.frame().evaluate(() => window.__bar.fn({id: 'settings'})); await off.page.waitForTimeout(1200); await shot(off, `off-${skin}.png`); await off.ctx.close();
        const r = await open(browser, {w: 412, h: 860, on: true, skin}); await openSettings(r); await shot(r, `on-${skin}.png`); await r.ctx.close();
      }
      console.log('settings sheet: pitch shots in', out); return;
    }
    // 0. Switch off: today's four title-bar tools and today's Settings sheet.
    const off = await open(browser, {on: false});
    const O = await look(off.frame);
    assert.deepEqual(O.tools, ['qr', 'agent-rows', 'search', 'settings'], 'switch off: today\'s title-bar tools');
    await off.frame().evaluate(() => window.__bar.fn({id: 'settings'})); await off.page.waitForTimeout(1200);
    const O2 = await look(off.frame); await shot(off, 'off-settings.png');
    assert.ok(O2.overlay === 'Settings' && !O2.ss, 'switch off: today\'s Settings sheet ' + JSON.stringify(O2));
    assert.ok(off.errors.length === 0, 'no page errors (off): ' + off.errors.join(' | '));
    await off.ctx.close();
    // Without Wizard's title bar (a browser tab): the list's own header keeps only Search and Settings.
    const tab = await open(browser, {on: true, barTools: false});
    const T = await look(tab.frame);
    assert.deepEqual(T.header, ['Search', 'Settings'], 'own header: only Search and Settings ' + JSON.stringify(T.header));
    await tab.ctx.close();
    for (const skin of Object.keys(SKINS)) {
      const r = await open(browser, {on: true, skin});
      const L0 = await look(r.frame); await shot(r, `on-${skin}-list.png`);
      // 6. The title bar carries only Search and Settings.
      assert.deepEqual(L0.tools, ['search', 'settings'], skin + ': title bar keeps only Search and Settings ' + JSON.stringify(L0.tools));
      // 1./2. The gear opens one sheet in the apps-menu look, header pinned.
      await openSettings(r);
      const S = await look(r.frame); await shot(r, `on-${skin}-settings.png`);
      assert.ok(S.ss && S.overlay === 'Settings', skin + ': the gear opens the one-list sheet');
      assert.ok(S.panel.radius === '18px' && S.panel.border === '1px solid' && S.panel.grab && (opaque(S.panel.bg) || S.panel.img !== 'none'), skin + ': opaque, 18 px corners, border, grab handle ' + JSON.stringify(S.panel));
      assert.ok(S.head.title === 'Settings' && S.head.titleLeft < 40 && S.head.x.right < 24 && S.head.x.label === 'Close' && S.head.x.round === '50%', skin + ': Settings left, round X right ' + JSON.stringify(S.head));
      assert.ok(/rgba\(.*, 0\)$|transparent/.test(S.head.line), skin + ': no hairline before scrolling ' + S.head.line);
      // 3. One flat list with quiet section heads.
      assert.deepEqual(S.heads.slice(0, 3), ['Accounts', 'Agent access', 'More'], skin + ': sections ' + JSON.stringify(S.heads));
      assert.ok(S.hsize === '12.5px', skin + ': quiet section heads ' + S.hsize);
      const acc = Object.fromEntries(S.accounts.map(a => [a.name, a]));
      assert.ok(acc.WhatsApp.sub === '+1 415 555 0100' && acc.WhatsApp.state === 'Connected' && !acc.WhatsApp.pill && acc.WhatsApp.icon, skin + ': WhatsApp row ' + JSON.stringify(acc.WhatsApp));
      assert.ok(acc.Telegram.sub === '@robert' && acc.Slack.sub === 'Humanity Labs', skin + ': account lines');
      assert.ok(acc.Signal.pill === 'Connect' && acc.Instagram.pill === 'Connect' && !acc.Signal.state, skin + ': Connect pills ' + JSON.stringify([acc.Signal, acc.Instagram]));
      assert.ok(acc.KakaoTalk.state === 'Soon', skin + ': not available yet stays listed');
      assert.ok(S.accounts.every(a => a.h >= 44), skin + ': 44 px rows ' + JSON.stringify(S.accounts.map(a => a.h)));
      const row = Object.fromEntries(S.rows.map(x => [x.name, x]));
      assert.ok(row.Hermes.sub === 'Reads and drafts. Only you send.' && row.Hermes.chev && row.Nebula.sub === 'Reads chats. Can\'t draft.', skin + ': agent rows ' + JSON.stringify([row.Hermes, row.Nebula]));
      assert.ok(S.drafts, skin + ': the Agent drafts choice (issue 202) stays');
      assert.ok(row['My QR codes']?.chev, skin + ': My QR codes ›');
      // 4. Suggested merges says what it does, with its count.
      assert.ok(row['Suggested merges']?.chev && row['Suggested merges'].count === '2' && /same person/.test(row['Suggested merges'].sub), skin + ': Suggested merges ' + JSON.stringify(row['Suggested merges']));
      assert.ok(row.Notifications?.role === 'switch', skin + ': Notifications switch ' + JSON.stringify(row.Notifications));
      assert.ok(row['Inbox view'] && row['Agent and Reports in the list']?.role === 'switch' && row['Agent and Reports in the list'].checked === 'true', skin + ': Inbox view and the Agent rows switch');
      assert.ok(S.kit, skin + ': Try new features');
      assert.ok(S.rows.every(x => x.h >= 44 && x.size === '14px'), skin + ': rows 44 px, 14 px names ' + JSON.stringify(S.rows.map(x => [x.name, x.h, x.size])));
      // 2. Scrolling: the header stays put and a hairline shows under it.
      await r.frame().evaluate(() => { const b = document.querySelector('.u-ss-body'); b.scrollTop = 300; b.dispatchEvent(new Event('scroll')); });
      await r.page.waitForTimeout(300);
      const S2 = await look(r.frame); await shot(r, `on-${skin}-scrolled.png`);
      assert.ok(S2.scroll.top > 0 && S2.head.t === S.head.t && S2.panel.t === S.panel.t, skin + ': header stays while the list scrolls ' + JSON.stringify([S.head, S2.head, S2.scroll]));
      assert.ok(!/rgba\(.*, 0\)$|transparent/.test(S2.head.line), skin + ': hairline once scrolled ' + S2.head.line);
      // The Agent and Reports switch hides and shows the two rows.
      await r.app.locator('.u-ss-agent-rows').click(); await r.page.waitForTimeout(200);
      assert.equal(await r.frame().evaluate(() => document.querySelector('.u-ss-agent-rows').getAttribute('aria-checked')), 'false', skin + ': Agent rows switch flips');
      await r.app.locator('.u-ss-agent-rows').click(); await r.page.waitForTimeout(200);
      // 5. Close: X.
      await r.app.locator('.u-ss .u-ss-x').click();
      assert.ok(await closed(r), skin + ': X closes it');
      // Outside tap.
      await openSettings(r);
      const P = (await look(r.frame)).panel;
      await r.page.mouse.click(195, Math.max(4, P.t - 20));
      assert.ok(await closed(r), skin + ': a tap outside closes it');
      // Back.
      await openSettings(r);
      assert.ok(await r.frame().evaluate(() => window.__back.canGoBack() && window.__back.back()) !== false, skin + ': Back handled');
      assert.ok(await closed(r), skin + ': Back closes it');
      // Swipe down at the top of the list; a short drag springs back.
      await openSettings(r);
      const P2 = (await look(r.frame)).panel;
      await swipe(r, {x: 200, y: P2.t + 60}, 40); await r.page.waitForTimeout(400);
      assert.ok(!(await closed(r)), skin + ': a short drag does not close it');
      assert.equal(await r.frame().evaluate(() => document.querySelector('.u-ss').style.transform), '', skin + ': it springs back');
      // Scrolled away from the top, a downward swipe on the list scrolls, it does not close.
      await r.frame().evaluate(() => { document.querySelector('.u-ss-body').scrollTop = 200; });
      await swipe(r, {x: 200, y: P2.t + 200}, 200); await r.page.waitForTimeout(300);
      assert.ok(!(await closed(r)), skin + ': a swipe on a scrolled list does not close it');
      await r.frame().evaluate(() => { document.querySelector('.u-ss-body').scrollTop = 0; });
      await r.page.waitForTimeout(100);
      await swipe(r, {x: 200, y: P2.t + 60}, 260);
      assert.ok(await closed(r), skin + ': swipe down closes it');
      // An agent's page: its levels, a pick saves, Back returns to Settings.
      await openSettings(r);
      await r.app.locator('.u-ss-agent', {hasText: 'Nebula'}).click();
      await r.app.locator('.u-ss-level').first().waitFor({timeout: 5000}); await r.page.waitForTimeout(300); await shot(r, `on-${skin}-agent.png`);
      const levels = await r.frame().evaluate(() => [...document.querySelectorAll('.u-ss-level')].map(x => [x.dataset.level, x.getAttribute('aria-checked')]));
      assert.deepEqual(levels, [['no_access', 'false'], ['read_only', 'true'], ['draft_only', 'false']], skin + ': Nebula\'s levels ' + JSON.stringify(levels));
      await r.app.locator('.u-ss-level[data-level=draft_only]').click(); await r.page.waitForTimeout(400);
      assert.deepEqual(r.state.levels.at(-1), ['nebula', 'draft_only'], skin + ': the pick is saved');
      await r.app.locator('.u-ss .u-ss-back').click(); await r.page.waitForTimeout(500);
      assert.ok((await look(r.frame)).overlay === 'Settings', skin + ': Back from an agent returns to Settings');
      AGENTS.wizard_agents[1].level = 'read_only';
      // My QR codes from Settings; Back returns to Settings.
      await r.app.locator('.u-ss-qr').click(); await r.page.waitForTimeout(600);
      assert.equal((await look(r.frame)).overlay, 'My QR codes', skin + ': My QR codes opens');
      await r.frame().evaluate(() => window.__back.back()); await r.page.waitForTimeout(600);
      assert.equal((await look(r.frame)).overlay, 'Settings', skin + ': Back from My QR codes returns to Settings');
      // A connected account opens its options in place.
      await r.app.locator('.u-ss .c-row', {hasText: 'WhatsApp'}).click(); await r.page.waitForTimeout(400);
      assert.ok(await r.frame().evaluate(() => !!document.querySelector('.u-ss .c-disconnect')), skin + ': an account row opens its options');
      assert.ok(r.errors.length === 0, skin + ': no page errors: ' + r.errors.join(' | '));
      await r.ctx.close();
    }
    console.log('settings sheet: ok (switch off unchanged; on: title bar Search + Settings, one-list sheet in two skins, header pinned with hairline, every setting reachable, X / outside / Back / swipe close)');
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
