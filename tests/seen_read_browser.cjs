// Issue 928 (James, 20 Dec 2026): "the ones that I've seen are immediately marked as read as soon as the pixels have
// touched my screen when I open the chat." Telegram's rule: open a chat, glance, Back, and what was on screen is read;
// what is below the screen stays unread and counted; scrolling reads on; a read made offline goes out on reconnect.
// Stage: tests/unread_divider_stage.py (Lena: 25 unread after 30 read, parks at the divider).
// AGENT_STAGE_DIR=<dir> python3 tests/unread_divider_stage.py <port> &  then  node tests/seen_read_browser.cjs [outdir]
// Fresh stage per run (reads are answered here, so the stage itself stays unread). Phone, desktop wide and narrow.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const dir = process.env.AGENT_STAGE_DIR; if (!dir) throw new Error('set AGENT_STAGE_DIR to the stage folder');
const st = JSON.parse(fs.readFileSync(path.join(dir, 'state.json')));
const OUT = path.resolve(process.argv[2] || process.env.EVIDENCE_DIR || dir); fs.mkdirSync(OUT, {recursive: true});
const WEB = process.env.WIZARD_WEB_DIR;
const DARK = {scheme: 'dark', bg: '#000000', ink: '#f7f7f7', ink2: '#c4c4c4', ink3: '#8a8a8a', line2: 'rgba(255,255,255,.26)', accent: '#ffffff', on: '#000000', glass: '#000000'};
const tokens = p => ({canvas: 'transparent', base: p.bg, surface: `color-mix(in srgb, ${p.ink} 6%, transparent)`, 'surface-raised': `color-mix(in srgb, ${p.ink} 10%, transparent)`,
  text: p.ink, 'text-secondary': p.ink2, 'text-muted': p.ink3, border: p.line2, accent: p.accent, 'accent-soft': `color-mix(in srgb, ${p.accent} 16%, transparent)`, 'on-accent': p.on});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.json': 'application/json', '.png': 'image/png'};
const ok = body => ({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result: body})});

async function setup(browser, p, viewport) {
  const phone = viewport.width < 640;
  const ctx = await browser.newContext({viewport, deviceScaleFactor: 2, colorScheme: p.scheme, ...(phone ? {isMobile: true, hasTouch: true} : {})});
  await ctx.addCookies([{name: 'wizard_messenger_session', value: st.cookie, url: st.origin}]);
  await ctx.route('**/wizard-os-home/**', r => {
    const u = new URL(r.request().url());
    if (!WEB) return r.continue({url: 'http://127.0.0.1:8796' + u.pathname});
    const f = path.join(WEB, u.pathname.replace(/^\/wizard-os-home\//, ''));
    if (!fs.existsSync(f)) return r.fulfill({status: 404, body: ''});
    return r.fulfill({status: 200, contentType: TYPES[path.extname(f)] || 'application/octet-stream', body: fs.readFileSync(f)});
  });
  const t = {reads: [], unreads: [], inject: []};
  await ctx.route(/\/api\/unified\/people\/[^/]+\/(read|unread)$/, r => {
    if (r.request().method() !== 'POST') return r.continue();
    const u = new URL(r.request().url()), id = decodeURIComponent(u.pathname.split('/').slice(-2)[0]);
    (u.pathname.endsWith('/unread') ? t.unreads : t.reads).push({id, body: r.request().postDataJSON(), at: Date.now()});
    return r.fulfill(ok({ok: true}));
  });
  // The feed: answered here (quiet, once a second) so nothing on the stage changes and a test can push a message.
  await ctx.route(/\/api\/unified\/updates/, async r => {
    if (!t.inject.length) await new Promise(res => setTimeout(res, 800));
    return r.fulfill(ok(t.inject.shift() || {seq: 0}));
  });
  await ctx.addInitScript(([scheme, tk, glass]) => {
    const mark = () => {
      const r = document.documentElement; if (!r) return false;
      r.dataset.wzHosted = ''; r.dataset.colorScheme = scheme; r.style.colorScheme = scheme;
      for (const [k, v] of Object.entries(tk)) r.style.setProperty('--wz-' + k, v);
      r.style.background = glass; return true;
    };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
  }, [p.scheme, tokens(p), p.glass]);
  const page = await ctx.newPage(), errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(st.origin + '/');
  await page.locator('.u-person').first().waitFor({timeout: 20000});
  return Object.assign(t, {ctx, page, errors, phone});
}
async function open(t, name, settle = 1200) {
  const row = t.page.locator('.u-person', {hasText: name}).first();
  if (t.phone) await row.tap(); else await row.click();
  await t.page.locator('.u-thread-body .u-row').first().waitFor();
  await t.page.waitForTimeout(settle);
}
async function leave(t) {
  if (t.phone) await t.page.locator('.u-back').first().click();
  else { await t.page.keyboard.press('Escape'); await t.page.locator('#unified-inbox[data-detail=none]').waitFor({timeout: 5000}); }
  await t.page.waitForTimeout(500);
}

// What is on screen right now: the incoming rows at least half inside the timeline, measured the test's own way.
const onScreen = page => page.evaluate(() => {
  const sc = document.querySelector('.u-timeline'), box = sc.getBoundingClientRect();
  return [...sc.querySelectorAll('.u-row.incoming[data-id]')].filter(e => {
    const r = e.getBoundingClientRect(), shown = Math.min(r.bottom, box.bottom) - Math.max(r.top, box.top);
    return shown > 0 && shown >= r.height / 2;
  }).map(e => e.dataset.id);
});
const thread = (page, id) => page.evaluate(async id => (await (await fetch('api/unified/people/' + id + '?limit=200')).json()).result, id);
const badge = (page, name) => page.evaluate(n => {
  const r = [...document.querySelectorAll('.u-person')].find(e => e.textContent.includes(n)); if (!r) return null;
  const b = r.querySelector('.u-badge, .u-unread, [class*=unread]'); return b ? b.textContent.trim() : '';
}, name);
const readsFor = (t, id) => t.reads.filter(r => r.id === id).map(r => r.body.timestamp);
const scrollBy = async (page, f) => { await page.evaluate(f => { const sc = document.querySelector('.u-timeline'); sc.scrollTop += sc.clientHeight * f; }, f); await page.waitForTimeout(150); };

async function scenario(browser, viewport) {
  const tag = viewport.width + 'x' + viewport.height, t = await setup(browser, DARK, viewport), {page} = t, done = [];
  const th = await thread(page, st.lena), incoming = th.messages.filter(m => !m.outgoing);
  const tsOf = id => th.messages.find(m => m.id === id)?.timestamp, newest = incoming[incoming.length - 1].timestamp;
  const unreadIds = incoming.slice(-25).map(m => m.id);
  // 1. Open, glance (well under a second), Back: what was on screen is read, the rest stays counted.
  assert.equal(await badge(page, 'Lena'), '25', tag + ' Lena starts with 25 unread');
  await open(t, 'Lena', 250);
  const seen = await onScreen(page), point = Math.max(...seen.map(tsOf));
  assert.ok(seen.length > 2 && point < newest, tag + ' some, not all, on screen: ' + seen.length);
  await leave(t);
  const r1 = readsFor(t, st.lena);
  assert.deepEqual(r1, [point], tag + ' one read, at the newest message that was on screen');
  const left = unreadIds.filter(id => tsOf(id) > point).length;
  assert.ok(left > 0 && left < 25, tag + ' left unread ' + left);
  assert.equal(await badge(page, 'Lena'), String(left), tag + ' the list counts the ones below the screen');
  done.push('glance + Back under 1 s: read up to what was on screen (' + (25 - left) + '), ' + left + ' stay unread');
  // 2. Dan (150 unread, opens parked on the divider): scrolling reads on, never past the screen; the bottom reads all.
  const dan = await thread(page, st.dan), danTs = id => dan.messages.find(m => m.id === id)?.timestamp;
  const danNewest = dan.messages.filter(m => !m.outgoing).slice(-1)[0].timestamp;
  await open(t, 'Dan', 3000);
  const d1 = Math.max(...(await onScreen(page)).map(danTs));
  await scrollBy(page, 0.5); await page.waitForTimeout(700);
  const d2 = Math.max(...(await onScreen(page)).map(danTs)), r2 = readsFor(t, st.dan);
  assert.ok(d2 > d1 && d2 < danNewest, tag + ' scrolled half a screen: ' + JSON.stringify({d1, d2, danNewest, r2}));
  assert.equal(r2[r2.length - 1], d2, tag + ' read moves to the newest message now on screen');
  assert.ok(r2.every(x => x <= d2), tag + ' never past the screen');
  await page.evaluate(() => { const sc = document.querySelector('.u-timeline'); sc.scrollTop = sc.scrollHeight; }); await page.waitForTimeout(900);
  assert.equal(readsFor(t, st.dan).slice(-1)[0], danNewest, tag + ' the bottom reads all');
  await leave(t);
  assert.equal(await badge(page, 'Dan'), '', tag + ' no unread left');
  done.push('scroll: read follows the screen; bottom: all read');
  // 3. Offline: a chat opened from the copy saved on this device; the read waits on the device and goes out on reconnect.
  await t.ctx.setOffline(true);
  const reads0 = t.reads.length;
  await open(t, 'Family', 300); // saved on this device by the list's read-ahead
  await leave(t);
  assert.equal(t.reads.length, reads0, tag + ' offline: nothing sent yet');
  const kept = JSON.parse(await page.evaluate(() => localStorage.getItem('messenger-read-due-v1')) || '{}');
  assert.ok(kept[st.family] > 0, tag + ' offline: the read is kept on this device');
  await t.ctx.setOffline(false); await page.evaluate(() => dispatchEvent(new Event('online')));
  await page.waitForTimeout(1200);
  assert.deepEqual(readsFor(t, st.family), [kept[st.family]], tag + ' back online: the kept read went out');
  assert.equal(await page.evaluate(() => localStorage.getItem('messenger-read-due-v1')), null, tag + ' and is no longer kept');
  done.push('offline open from the saved copy + Back: read kept, sent on reconnect');
  assert.deepEqual(t.errors, [], tag + ' page errors');
  await t.ctx.close();
  return {tag, done};
}

// 4. A notification tap opens the page straight on the chat (#chat=<id>, nothing saved yet); Back within a second.
async function fromNotification(browser) {
  const t = await setup(browser, DARK, {width: 390, height: 844}), {page} = t;
  await page.evaluate(() => localStorage.clear());
  await page.goto(st.origin + '/#chat=' + st.bram);
  await page.locator('.u-thread-body .u-row').first().waitFor({timeout: 15000});
  const t0 = Date.now(); await page.waitForTimeout(300);
  await page.locator('.u-back').first().click();
  await page.waitForTimeout(600);
  const r = readsFor(t, st.bram);
  assert.equal(r.length, 1, 'notification open + Back: one read');
  assert.ok(Date.now() - t0 < 1500, 'within about a second');
  assert.deepEqual(t.errors, [], 'page errors');
  await t.ctx.close();
  return {tag: 'notification', done: ['open from #chat= link, Back after 0.3 s: read sent at once']};
}

(async () => {
  const browser = await chromium.launch(), out = [];
  for (const viewport of [{width: 390, height: 844}, {width: 1440, height: 900}, {width: 900, height: 800}]) out.push(await scenario(browser, viewport));
  out.push(await fromNotification(browser));
  await browser.close();
  for (const r of out) for (const d of r.done) console.log('ok', r.tag, d);
  fs.writeFileSync(path.join(OUT, 'seen-read.json'), JSON.stringify(out, null, 2));
})().catch(e => { console.error(e); process.exit(1); });
