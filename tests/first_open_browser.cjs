// Issue 966: with no account connected and no chats, Messages opens on a screen that says what it is, lists every network
// with how it connects, answers five questions and says who made it; Settings › About Messages shows the same. Real
// static files, listing/ and connectors.py's own provider list; the box's API is a synthetic fixture, no container.
// PLAYWRIGHT_MODULE=... node tests/first_open_browser.cjs [outdir]
// LISTING_SHOTS=1 rewrites listing/*.png instead: this app's own screens at phone width with invented people.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {execFileSync} = require('node:child_process');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const repo = path.join(__dirname, '..'), root = path.join(repo, 'static'), out = path.resolve(process.argv[2] || 'first-open-shots');
const {openSettings} = require('./helpers/messages_list.cjs');
const L = require(path.join(root, 'app.js')), listing = JSON.parse(fs.readFileSync(path.join(repo, 'listing/listing.json'), 'utf8'));
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};
const PROVIDERS = JSON.parse(execFileSync('python3', ['-c', 'import json;from connectors import PROVIDERS as P;print(json.dumps([[p.id,p.label,p.supported,p.flows] for p in P.values()]))'], {cwd: repo, encoding: 'utf8'}))
  .map(([network, label, supported, flows]) => ({network, label, supported, all: flows.map(id => ({id, name: id})), flows: [], logins: [], state: supported ? 'not_configured' : 'unsupported'}));
const now = process.env.LISTING_SHOTS ? Date.parse('2026-12-28T14:02:00') : Date.now(), min = 60e3;
const chat = (id, name, network, text, unread, ago, kind = 'person', sender = '') => ({id, display_name: name, avatar: null, identities: [{id: id + '-i', network, kind, label: name}], labels: [], unread, muted: false, low_priority: false,
  last: {text, timestamp: now - ago * min, outgoing: false, sender}, language: '', peer_read_ts: 0});
const PEOPLE = [chat('mara', 'Mara Lind', 'whatsapp', 'Landing at 6, see you there', 2, 4), chat('ana', 'Ana Kovac', 'telegram', 'Sounds good', 0, 95), chat('ravi', 'Ravi Shah', 'whatsapp', 'Sent you the address', 1, 130),
  chat('jo', 'Jo Park', 'telegram', 'Thanks for yesterday', 0, 1500), chat('lena', 'Lena Fischer', 'slack', 'The draft is in the folder', 0, 1700), chat('omar', 'Omar Haddad', 'whatsapp', 'Call me when you are free', 0, 3100)];
const GROUPS = [chat('crew', 'Design crew', 'slack', 'New build is up', 5, 22, 'group', 'Tomas'), chat('fam', 'Family', 'whatsapp', 'Dinner on Sunday?', 0, 280, 'group', 'Dad')];
const line = (id, text, ago, outgoing = false) => ({id: '$' + id, identity_id: 'mara-i', network: 'whatsapp', sender: outgoing ? 'You' : 'Mara Lind', outgoing, original: text, timestamp: now - ago * min, timeline_order: 100 - ago, reactions: [], msgtype: 'm.text'});
const THREAD = [line('a', 'Hi! Still good for tonight?', 60), line('b', 'Yes, I booked the table for eight', 55, true), line('c', 'Perfect', 54), line('d', 'Can you bring the charger?', 30), line('e', 'Already packed', 28, true), line('f', 'Landing at 6, see you there', 4)];
const AGENTS = {wizard_agents: [{id: 'hermes', label: 'Hermes', level: 'draft_only'}, {id: 'nebula', label: 'Nebula', level: 'no_access'}],
  wizard_levels: [{id: 'no_access', label: 'No access'}, {id: 'read_only', label: 'Read-only'}, {id: 'draft_only', label: 'Draft-only', recommended: true}], gateway_connected: true, agents: [], levels: [], log: []};
const TOKENS = {canvas: 'transparent', base: '#0b0817', surface: 'color-mix(in srgb, #f3efff 6%, transparent)', 'surface-raised': 'color-mix(in srgb, #f3efff 10%, transparent)', text: '#f3efff', 'text-secondary': '#b9b0d8', 'text-muted': '#7d74a3', border: 'rgba(205,190,255,.24)', accent: '#b99bff', 'on-accent': '#0b0817', 'font-ui': 'Roboto, system-ui, sans-serif'};

async function open(browser, {w, h, phone = false, people = [], groups = [], connected = [], down = [], keys = true, scale = 1, listingUp = true}) {
  const ctx = await browser.newContext({viewport: {width: w, height: h}, screen: {width: w, height: h}, deviceScaleFactor: scale, isMobile: phone, hasTouch: phone, colorScheme: 'dark'});
  await ctx.addInitScript(tokens => {
    const noop = () => {};
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop}};
    const mark = () => { const r = document.documentElement; if (!r) return false; r.dataset.colorScheme = 'dark'; for (const [k, v] of Object.entries(tokens)) r.style.setProperty('--wz-' + k, v); r.style.background = tokens.base; return true; };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
  }, TOKENS);
  const page = await ctx.newPage(), box = {providers: PROVIDERS.map(p => ({...p})), people, groups, seq: 5, posts: [], elsewhere: [], errors: [], listingUp};
  const find = id => box.providers.find(p => p.network === id), link = id => Object.assign(find(id), {state: 'connected', logins: [{id: 'x', name: 'Sample account'}]});
  connected.forEach(link); down.forEach(id => Object.assign(find(id), {state: 'unavailable'}));
  if (!keys) find('telegram').needs_keys = true;
  page.on('pageerror', e => box.errors.push(e.message));
  page.on('request', r => { if (!/^(https:\/\/messenger\.test\/|data:|blob:)/.test(r.url())) box.elsewhere.push(r.url()); });
  const ownKey = '11'.repeat(32), identity = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
  await page.route('**/*', async route => {
    const url = new URL(route.request().url()), p = url.pathname.slice(1), method = route.request().method();
    const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
    if (method === 'POST') box.posts.push(p);
    const act = /^api\/unified\/connectors\/(\w+)\/(\w+)$/.exec(p);
    if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
    if (p === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: []})});
    if (p === 'api/view/about') return box.listingUp ? ok({listing, version: '0.2.0-unified.16.310', maker: 'Humanity Labs', license: 'MIT', source: 'https://github.com/humanitylabs-org/wizard-messenger', whats_new: 'A sample line.'}) : route.fulfill({status: 503, body: ''});
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity});
    if (p === 'api/view/agents') return ok(AGENTS);
    if (['api/contacts', 'api/invites', 'api/dms'].includes(p)) return ok({contacts: [], invites: [], dms: []});
    if (p === 'api/unified/connectors') return ok({providers: box.providers});
    if (act && act[2] === 'enable') { Object.assign(find(act[1]), {state: 'disconnected', flows: find(act[1]).all}); return ok({enabled: true}); }
    if (act && act[2] === 'status') return ok(find(act[1]));
    if (act && act[2] === 'start') { link(act[1]); return ok({type: 'complete'}); }
    if (p === 'api/unified/people') return ok({people: box.people, seq: box.seq});
    if (p === 'api/unified/groups') return ok({groups: box.groups, seq: box.seq});
    if (p === 'api/unified/people/mara') return ok({person: PEOPLE[0], messages: THREAD, has_more: false});
    if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 1500)); return ok({seq: box.seq}).catch(() => {}); }
    if (p.startsWith('api/')) return ok({});
    const file = p.startsWith('listing/') ? path.join(repo, p) : path.join(root, p || 'index.html');
    if (!fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
  });
  if (process.env.LISTING_SHOTS) await page.clock.setFixedTime(now);
  await page.goto('https://messenger.test/');
  return {ctx, page, box};
}
const screen = page => page.locator('.u-list .u-first');
const read = el => el.evaluate(e => ({head: e.querySelector('h2').textContent, about: e.querySelector('.u-first-say > p').textContent, caption: e.querySelector('figcaption').textContent,
  rows: [...e.querySelectorAll('.u-first-net')].map(r => [r.querySelector('strong').textContent, r.querySelector('small').textContent, r.disabled]),
  facts: [...e.querySelectorAll('dl > div')].map(d => ({q: d.querySelector('dt').textContent, a: d.querySelector('dd').textContent})), made: e.querySelector('.u-first-made').innerText.replace(/\s+/g, ' ').trim()}));
const PHONE_LINES = {WhatsApp: 'Link on this phone', Signal: 'Link on this phone', Telegram: 'Use your phone number and a code', LINE: 'Use your email and password'};

async function shots(browser) {
  const phone = {w: 390, h: 780, phone: true, people: PEOPLE, groups: GROUPS, connected: ['whatsapp', 'telegram', 'slack'], scale: 2};
  const save = (page, name) => page.screenshot({path: path.join(repo, 'listing', name)});
  const {ctx, page} = await open(browser, phone);
  await page.locator('.u-person').first().waitFor(); await page.waitForTimeout(600); await save(page, 'inbox.png');
  await openSettings(page);
  await page.locator('.u-ss-agent').first().tap(); await page.waitForTimeout(600); await save(page, 'agent.png');
  await ctx.close();
  const t = await open(browser, phone);
  await t.page.locator('.u-person').first().tap(); await t.page.getByText('Can you bring the charger?').waitFor(); await t.page.waitForTimeout(600); await save(t.page, 'thread.png');
  await t.ctx.close();
}

(async () => {
  const browser = await chromium.launch({args: ['--no-sandbox'], executablePath: process.env.CHROME_PATH || undefined});
  try {
    if (process.env.LISTING_SHOTS) return await shots(browser);
    fs.mkdirSync(out, {recursive: true});
    for (const [name, size] of Object.entries({phone: {w: 390, h: 844, phone: true}, narrow: {w: 900, h: 800}, wide: {w: 1440, h: 900}})) {
      const {ctx, page, box} = await open(browser, size);
      await screen(page).waitFor(); await page.waitForTimeout(400);
      const got = await read(screen(page));
      // The words are listing.json's; the rows are the box's networks in its order, the unavailable one last and dead.
      assert.equal(got.head, listing.headline); assert.equal(got.about, listing.about[0]); assert.equal(got.caption, listing.screenshots[0].caption); assert.deepEqual(got.facts, listing.facts);
      assert.deepEqual(got.rows, listing.connect.map(c => [c.name, (size.phone && PHONE_LINES[c.name]) || c.how, c.name === 'KakaoTalk']), name);
      assert.match(got.made, /^Messages 0\.2\.0 \(310\) Made by Humanity Labs Open source, MIT Source What's new$/);
      const fit = await page.evaluate(() => { const l = document.querySelector('.u-list'), f = l.querySelector('.u-first'), w = innerWidth;
        return {list: l.scrollWidth - l.clientWidth, doc: document.documentElement.scrollWidth - w, fills: Math.round(f.getBoundingClientRect().width) >= w - 20, img: f.querySelector('img').naturalWidth,
          cols: getComputedStyle(f.querySelector('.u-first-nets')).gridTemplateColumns.split(' ').length, lead: getComputedStyle(f.querySelector('.u-first-lead')).gridTemplateColumns.split(' ').length,
          out: [...f.querySelectorAll('*')].filter(e => e.getBoundingClientRect().right > w + 1).length}; });
      assert.ok(fit.list <= 0 && fit.doc <= 0 && !fit.out && fit.fills && fit.img > 0, name + ': fits and fills the window ' + JSON.stringify(fit));
      assert.deepEqual([fit.lead, fit.cols], {phone: [1, 1], narrow: [2, 2], wide: [2, 3]}[name], name + ': columns');
      await page.screenshot({path: path.join(out, name + '.png')});
      await page.waitForTimeout(1500); await page.reload(); await screen(page).waitFor({timeout: 5000}); // still here after a reload, from the saved copy
      const what = screen(page).getByRole('button', {name: "What's new"}); await what.click();
      assert.ok(await page.getByText('A sample line.').isVisible());
      // Connect an account opens the Accounts sheet; closing it leaves the screen as it was.
      await screen(page).getByRole('button', {name: 'Connect an account'}).click();
      await page.locator('.u-sheet .c-add').first().waitFor();
      assert.deepEqual(await page.locator('.u-sheet .c-tile .c-tile-name').allTextContents(), got.rows.map(r => r[0]), 'same networks, same order as the sheet');
      await page.locator('.u-sheet').getByRole('button', {name: 'Close'}).click();
      await screen(page).waitFor();
      // A row starts that network as its tile does: enabled, then its own sign-in card.
      await screen(page).locator('.u-first-net[data-network=whatsapp]').click();
      await page.locator('.c-card[data-network=whatsapp] .c-go').waitFor({timeout: 6000});
      assert.deepEqual(box.posts.filter(p => p.includes('connectors')), ['api/unified/connectors/whatsapp/enable']);
      assert.equal(await page.locator('.c-card .c-go').textContent(), size.phone ? 'Link on this phone' : 'Show QR code', 'the row said what the sheet leads with');
      await page.locator('.c-card .c-go').click();
      if (size.phone && await page.locator('.c-card, .c-form').count()) await page.waitForTimeout(300);
      await page.getByText('WhatsApp connected').waitFor();
      // Connected, no chats yet: one sentence. Then the chats, and never this screen again, also after a reload.
      await page.getByText('No chats yet. New messages land here as they arrive.').waitFor({state: 'attached'});
      assert.equal(await screen(page).count(), 0);
      box.people = PEOPLE; box.seq = 9; await page.reload(); await page.locator('.u-person').first().waitFor();
      assert.equal(await page.locator('.u-first').count(), 0);
      box.people = []; box.seq = 12; Object.assign(box.providers.find(p => p.network === 'whatsapp'), {state: 'unavailable', logins: []});
      await page.evaluate(() => localStorage.removeItem('messenger-unified-cache-v2')); await page.reload();
      await page.getByText('No chats yet. New messages land here').waitFor({timeout: 8000}); // its bridge is restarting
      assert.deepEqual([box.errors, box.elsewhere], [[], []], name + ': no errors, nothing from another site');
      await ctx.close();
    }
    // Settings › About Messages: the same content, also with accounts and chats.
    for (const [name, size] of Object.entries({phone: {w: 390, h: 844, phone: true}, wide: {w: 1440, h: 900}})) {
      const {ctx, page, box} = await open(browser, {...size, people: PEOPLE, groups: GROUPS, connected: ['whatsapp']});
      await page.locator('.u-person').first().waitFor();
      await openSettings(page);
      await page.locator('.u-ss-about').click(); const about = page.locator('.u-ss .u-first'); await about.waitFor(); await page.waitForTimeout(400);
      const got = await read(about);
      assert.deepEqual([got.head, got.facts, got.rows.map(r => r[0])], [listing.headline, listing.facts, listing.connect.map(c => c.name)]);
      assert.ok(await page.evaluate(() => { const b = document.querySelector('.u-ss-body'); return b.scrollWidth <= b.clientWidth; }), name + ': About fits its sheet');
      await page.screenshot({path: path.join(out, 'about-' + name + '.png')});
      await page.locator('.u-ss-back').click(); await page.locator('.u-ss-about').waitFor();
      assert.deepEqual(box.errors, []); await ctx.close();
    }
    // Telegram with no keys in this build says so; the filtered empty list is as it was; words that can't load leave a way in.
    const k = await open(browser, {w: 900, h: 800, keys: false}); await screen(k.page).waitFor();
    assert.match(await screen(k.page).locator('.u-first-net[data-network=telegram] small').textContent(), /own Telegram app key/);
    await k.page.locator('.u-ml-tab[data-tab=unread]').click(); await k.page.getByText('No unread chats').waitFor(); assert.equal(await screen(k.page).count(), 0);
    await k.page.locator('.u-ml-tab[data-tab=all]').click(); await screen(k.page).waitFor(); await k.ctx.close();
    const off = await open(browser, {w: 390, h: 844, phone: true, listingUp: false});
    await off.page.getByText('No chats yet. Connect an account and its chats land here.').waitFor(); assert.ok(await off.page.getByRole('button', {name: 'Connect an account'}).isVisible()); await off.ctx.close();
    console.log('first open: ok, shots in', out);
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
