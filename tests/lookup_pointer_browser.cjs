// Issue 837 (switch lookup-pointer, off by default): Look up's card points at the words it explains. Its stem sits on
// the line of the selection nearest the card (the last line when the card opens below, the first when it opens
// above), stays on those words when the card is pushed in from an edge, never covers them and is never clipped; the
// old box-shadow and its hard 1 px ring give way to one soft drop shadow cast by card and stem together. With the
// switch off the card is exactly as before (no stem, the old shadow, the words scroll in the card itself).
// Synthetic API, no container: PLAYWRIGHT_MODULE=~/work/pw/node_modules/playwright [STATIC_DIR=<main>/static]
//   [OFF=1] node tests/lookup_pointer_browser.cjs [outdir]
// Cases: 320 and 393 px phones and a 1280 px desktop window, dark and light skin; a word at the left and right edge,
// near the top (card below) and the bottom (card above), and a selection that wraps over two lines.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = path.resolve(process.argv[2] || 'lookup-pointer-shots');
const L = require(path.join(root, 'app.js'));
fs.mkdirSync(out, {recursive: true});
const ON = process.env.OFF !== '1';
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const now = Date.now(), min = 60e3;
const person = {id: 'ann', display_name: 'Ann Lee', identities: [{id: 'ann-i', network: 'telegram', kind: 'person', label: 'Ann Lee'}], labels: [], unread: 0, muted: false, low_priority: false, last: {text: 'Hi', timestamp: now - min, outgoing: false}, language: '', peer_read_ts: 0};
const msg = (id, i, text, outgoing) => ({id, identity_id: 'ann-i', network: 'telegram', sender: outgoing ? '' : 'Ann Lee', outgoing: !!outgoing, original: text, msgtype: 'm.text', timestamp: now - (20 - i) * min, timeline_order: i + 1, reactions: []});
// Fictional sample messages.
const TEXTS = [
  ['$t0', 'Itinerary first: the ferry leaves the quay at seven, then the coastal train to the lighthouse village', false],
  ['$t1', 'Bring the binoculars please, the cormorants nest along the breakwater this month', true],
  ['$t2', 'Lunch at the chowder shack by the marina, they only take cash and close at three, so we should get there early and grab a table outside by the water', false],
  ['$t3', 'Perfect, I will book the kayaks for the estuary afternoon tour', true],
  ['$t4', 'Mind the tide table, the sandbar crossing floods quickly after four', false],
  ['$t5', 'Noted. Dinner at the old harbour market, then the late ferry back', true],
  ['$t6', 'Wonderful. Check the itinerary before Friday so nothing clashes with the regatta, the fireworks on the pier or the night market that opens at nine on Saturday', false],
];
const MESSAGES = TEXTS.map(([id, t, o], i) => msg(id, i, t, o));
// [message id, start word, end word (or the same), what we expect]
const CASES = [
  ['top-left', '$t0', 'Itinerary', 'Itinerary'],
  ['top-right', '$t1', 'binoculars', 'binoculars'],
  ['wrapped', '$t2', '*', '*'],
  ['bottom-left', '$t6', 'Wonderful.', 'Wonderful.'],
  ['bottom-right', '$t5', 'ferry', 'back'],
  ['wrapped-bottom', '$t6', '*', '*'],
];

async function run(browser, {width, height, mobile, light, tag}) {
  const ctx = await browser.newContext({viewport: {width, height}, deviceScaleFactor: 2, isMobile: mobile, hasTouch: mobile, colorScheme: light ? 'light' : 'dark'});
  await ctx.addInitScript(light => {
    const noop = () => {};
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop}};
    const mark = () => { const r = document.documentElement; if (!r) return false; if (light) r.dataset.colorScheme = 'light'; return true; };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
  }, light);
  const page = await ctx.newPage(), errors = [], lookups = [];
  page.on('pageerror', e => errors.push(e.message));
  const ownKey = '11'.repeat(32), identity = {account_id: ownKey, npub: L.encodePublic(ownKey), display_name: 'Owner'};
  const SWITCHES = {contract: 'wizard.app-switches/1', switches: [{id: 'lookup-pointer', name: 'Look up points at the words', on: ON, default: false, issues: ['humanitylabs-org/wizard-messenger#837']}]};
  await page.route('https://messenger.test/**', async route => {
    const req = route.request(), url = new URL(req.url()), p = url.pathname.slice(1);
    const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
    if (p === 'wizard/v1/lookup/stream') {
      const q = JSON.parse(req.postData() || '{}'); lookups.push(q);
      const body = [{type: 'delta', text: 'A plan '}, {type: 'done', model: 'claude-haiku-4-5', text: `"${q.text}": a short, fictional explanation of the selected words, long enough to wrap over a few lines in the card.`}].map(x => JSON.stringify(x)).join('\n') + '\n';
      return route.fulfill({status: 200, contentType: 'application/x-ndjson', body});
    }
    if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
    if (p === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(SWITCHES)});
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity});
    if (p === 'api/contacts') return ok({contacts: []});
    if (p === 'api/invites') return ok({invites: []});
    if (p === 'api/dms') return ok({dms: []});
    if (p === 'api/unified/people') return ok({people: [person], seq: 5});
    if (p === 'api/unified/groups') return ok({groups: [], seq: 5});
    if (p === 'api/unified/people/ann') return ok({person, messages: MESSAGES, has_more: false, next_cursor: null, seq: 5, typing: []});
    if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
    if (p.startsWith('api/')) return ok({});
    const file = path.join(root, p || 'index.html');
    if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
  });
  await page.goto('https://messenger.test/index.html');
  await page.locator('.u-person', {hasText: 'Ann Lee'}).first().click({timeout: 20000});
  await page.locator('.u-row[data-id="$t6"]').waitFor({timeout: 15000});
  await page.waitForTimeout(1500); // the switch answer is in
  const smenu = page.locator('.u-selmenu:not([hidden])'), pop = page.locator('.u-lookup:not([hidden])');
  const results = [];
  for (const [name, id, w1, w2] of CASES) {
    // Select the words as a hold or drag would, then Look up from the selection menu.
    await page.evaluate(([id, w1, w2, top]) => {
      const row = document.querySelector(`.u-row[data-id="${id}"]`), t = row.querySelector('.u-text');
      const sc = row.closest('.u-timeline') || document.scrollingElement;
      row.scrollIntoView({block: top ? 'start' : 'end'}); if (top) sc.scrollTop -= 70; else sc.scrollTop += 4;
      const walk = document.createTreeWalker(t, NodeFilter.SHOW_TEXT); let n; while ((n = walk.nextNode()) && !(w1 === '*' || n.data.includes(w1)));
      const r = document.createRange(); let i = n.data.indexOf(w1), j = n.data.indexOf(w2, i) + w2.length;
      if (w1 === '*') { // a wrapped selection: two words before the message's first line break and two after it
        const ws = [...n.data.matchAll(/\S+/g)], top = k => { r.setStart(n, ws[k].index); r.setEnd(n, ws[k].index + ws[k][0].length); return Math.round(r.getBoundingClientRect().top); };
        const k = ws.findIndex((_, x) => x > 0 && top(x) !== top(0)); i = ws[k - 2].index; j = ws[k + 1].index + ws[k + 1][0].length;
      }
      r.setStart(n, i); r.setEnd(n, j);
      const s = getSelection(); s.removeAllRanges(); s.addRange(r);
    }, [id, w1, w2, name.startsWith('top') || name === 'wrapped']);
    await smenu.waitFor({timeout: 3000});
    await smenu.locator('[data-sm="lookup"]').click();
    await page.locator('.u-lookup[data-state="done"]').waitFor({timeout: 3000});
    await page.waitForTimeout(150);
    const m = await page.evaluate(() => {
      const el = document.querySelector('.u-lookup'), stem = el.querySelector('.lk-stem'), s = getSelection();
      const rects = s.rangeCount ? [...s.getRangeAt(0).getClientRects()].filter(q => q.width && q.height).map(q => ({top: q.top, bottom: q.bottom, left: q.left, right: q.right})) : [];
      const c = el.getBoundingClientRect(), st = stem && getComputedStyle(stem).display !== 'none' ? stem.getBoundingClientRect() : null;
      const cs = getComputedStyle(el);
      return {aim: el.classList.contains('aim'), side: el.dataset.side || '', card: {top: c.top, bottom: c.bottom, left: c.left, right: c.right}, stem: st && {top: st.top, bottom: st.bottom, left: st.left, right: st.right},
        rects, words: String(s), vw: innerWidth, vh: innerHeight, boxShadow: cs.boxShadow, filter: cs.filter, overflow: cs.overflowY,
        scrollOverflow: el.querySelector('.lk-scroll') ? getComputedStyle(el.querySelector('.lk-scroll')).overflowY : null, role: el.getAttribute('role'), label: el.getAttribute('aria-label'),
        source: el.querySelector('small')?.textContent};
    });
    const r = {name, side: m.side, words: m.words, card: m.card, stem: m.stem, lines: new Set(m.rects.map(q => Math.round(q.top))).size};
    if (name.startsWith('wrapped')) assert.ok(r.lines >= 2, `${tag}: the selection wraps`);
    assert.equal(m.role, 'dialog'); assert.equal(m.label, 'AI explanation'); assert.equal(m.source, 'AI explanation');
    const overlap = q => Math.min(q.bottom, m.card.bottom) - Math.max(q.top, m.card.top) > 1 && Math.min(q.right, m.card.right) - Math.max(q.left, m.card.left) > 1;
    if (ON) {
      assert.ok(m.aim && m.stem, `${tag}/${name}: aimed card with a stem`);
      assert.match(m.boxShadow, /^none$/); assert.match(m.filter, /drop-shadow/); assert.equal(m.overflow, 'visible'); assert.equal(m.scrollOverflow, 'auto');
      assert.ok(!m.rects.some(overlap), `${tag}/${name}: the card leaves the words visible ` + JSON.stringify(m));
      const ax = (m.stem.left + m.stem.right) / 2;
      // The apex on the line of the words nearest the card, right over them, and inside the window.
      const lines = m.rects.slice().sort((a, b) => a.top - b.top), line = m.side === 'below' ? lines[lines.length - 1] : lines[0];
      const near = m.rects.filter(q => Math.abs(q.top - line.top) < 3);
      const lx = Math.min(...near.map(q => q.left)), rx = Math.max(...near.map(q => q.right));
      assert.ok(ax >= lx - 2 && ax <= rx + 2, `${tag}/${name}: the stem aims at the words (${ax} in ${lx}..${rx})`);
      if (m.side === 'below') { assert.ok(m.stem.top >= line.bottom && m.stem.top - line.bottom < 8, `${tag}/${name}: stem just under the words`); assert.ok(m.card.top >= line.bottom + 8); }
      else { assert.equal(m.side, 'above'); assert.ok(m.stem.bottom <= line.top && line.top - m.stem.bottom < 8, `${tag}/${name}: stem just over the words`); assert.ok(m.card.bottom <= line.top - 8); }
      assert.ok(m.stem.left >= 0 && m.stem.right <= m.vw && m.stem.top >= 0 && m.stem.bottom <= m.vh, `${tag}/${name}: stem inside the window`);
      assert.ok(m.stem.left >= m.card.left + 10 && m.stem.right <= m.card.right - 10, `${tag}/${name}: stem inside the rounded corners`);
    } else {
      assert.ok(!m.aim && !m.stem && !m.side, 'switch off: no stem');
      assert.match(m.boxShadow, /0px 12px 34px/); assert.match(m.boxShadow, /0px 0px 0px 1px/); assert.equal(m.filter, 'none'); assert.equal(m.overflow, 'auto'); assert.equal(m.scrollOverflow, null);
    }
    await page.screenshot({path: path.join(out, `${tag}-${name}.png`)});
    if (name === 'top-left' || name === 'bottom-right') {
      const pad = 40, clip = {x: Math.max(0, m.card.left - pad), y: Math.max(0, Math.min(m.card.top, m.stem?.top ?? m.card.top) - pad)};
      clip.width = Math.min(m.vw, m.card.right + pad) - clip.x; clip.height = Math.min(m.vh, Math.max(m.card.bottom, m.stem?.bottom ?? 0) + pad) - clip.y;
      await page.screenshot({path: path.join(out, `${tag}-${name}-zoom.png`), clip});
    }
    // Back brings the selection menu again; an outside tap closes it all.
    await page.evaluate(() => document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))); await page.waitForTimeout(300);
    assert.equal(await pop.count(), 0, 'Back closes the card');
    assert.deepEqual(await page.evaluate(() => { const el = document.querySelector('.u-lookup'), r = el.getBoundingClientRect(); return [getComputedStyle(el).display, r.width, r.height]; }), ['none', 0, 0], 'a closed card leaves nothing on screen');
    await page.evaluate(() => getSelection().removeAllRanges()); await page.waitForTimeout(300);
    results.push(r);
  }
  assert.equal(lookups.length, CASES.length);
  assert.deepEqual(errors, []);
  await ctx.close();
  return {tag, results};
}

(async () => {
  const browser = await chromium.launch();
  const all = [];
  try {
    for (const c of [
      {width: 320, height: 640, mobile: true, light: false, tag: 'p320-dark'},
      {width: 393, height: 852, mobile: true, light: false, tag: 'p393-dark'},
      {width: 393, height: 852, mobile: true, light: true, tag: 'p393-light'},
      {width: 1280, height: 800, mobile: false, light: false, tag: 'desk-dark'},
      {width: 1280, height: 800, mobile: false, light: true, tag: 'desk-light'},
      {width: 900, height: 800, mobile: false, light: false, tag: 'desk900-dark'},
    ]) all.push(await run(browser, c));
  } finally { await browser.close(); }
  fs.writeFileSync(path.join(out, 'summary.json'), JSON.stringify(all, null, 2));
  console.log(JSON.stringify(all.map(a => ({tag: a.tag, sides: a.results.map(r => r.name + ':' + r.side)}))));
})().catch(e => { console.error(e); process.exit(1); });
