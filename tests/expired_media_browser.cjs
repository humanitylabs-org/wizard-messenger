// Issue 886: a Wizard-chat photo, voice note or file the media server deleted (after 30 days) says "No longer
// available (over 30 days old)" in its bubble: drawn that way at once when the box already knows (media.expired),
// and a voice note found gone on Play turns into that line in place, never a red error line. Other networks' notes
// that fail keep their error. Phone (412x860) and desktop (1440x900).
// Synthetic API only: PLAYWRIGHT_MODULE=... node tests/expired_media_browser.cjs [shots dir]
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const root = path.resolve(process.env.STATIC_DIR || path.join(__dirname, '../static')), out = process.argv[2] ? path.resolve(process.argv[2]) : null;
if (out) fs.mkdirSync(out, {recursive: true});
const TYPES = {'.js': 'application/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml'};
const now = Date.now();
const ident = {id: 'bo-i', network: 'messenger', kind: 'person', label: 'Bo', can_post: true};
const PERSON = {id: 'bo', display_name: 'Bo', avatar: null, identities: [ident], labels: [], unread: 0, muted: false, low_priority: false,
  last: {text: '', timestamp: now - 60e3, outgoing: false}, language: '', peer_read_ts: 0};
const msg = (id, msgtype, media, t) => ({id, identity_id: 'bo-i', network: 'messenger', sender: 'Bo', outgoing: false, original: '', translated: null,
  msgtype, media, timestamp: now - t, reactions: [], mentions: []});
const MESSAGES = [
  msg('messenger:photo', 'm.image', {mime: 'image/png', thumb: true, w: 400, h: 300, expired: true}, 5e5),
  msg('messenger:file', 'm.file', {mime: 'application/pdf', filename: 'plan.pdf', size: 2048, expired: true}, 4e5),
  msg('messenger:voice', 'm.audio', {mime: 'audio/ogg', voice: true, duration: 4000}, 3e5),
  {...msg('telegram:voice', 'm.audio', {mime: 'audio/ogg', voice: true, duration: 4000}, 2e5), network: 'telegram', identity_id: 'bo-t'},
];
const GONE = {ok: false, error: {code: 'media_expired', message: 'No longer available (over 30 days old)'}};

async function open(browser, {w, h}) {
  const mobile = w < 600;
  const ctx = await browser.newContext({viewport: {width: w, height: h}, deviceScaleFactor: 1, isMobile: mobile, hasTouch: mobile});
  await ctx.addInitScript(() => {
    if (window === top) return; // the stand-in Wizard page
    const noop = () => {};
    window.WizardApp = {ready: noop, update: {hold: () => ({release: noop})}, back: {register: noop}, on: noop, nav: {}, toast: noop, badge: {set: noop},
      titlebar: {set: () => Promise.resolve(false)}};
    const mark = () => { const r = document.documentElement; if (!r) return false; r.dataset.wzHosted = ''; return true; };
    if (!mark()) new MutationObserver((_, o) => { if (mark()) o.disconnect(); }).observe(document, {childList: true});
  });
  const page = await ctx.newPage(), errors = [], asked = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.route('https://messenger.test/**', async route => {
    const url = new URL(route.request().url()), p = url.pathname.slice(1);
    const ok = result => route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({ok: true, result})});
    if (p === 'wizard.html') return route.fulfill({status: 200, contentType: 'text/html', body: `<!doctype html><html><meta name="viewport" content="width=device-width,initial-scale=1"><body style="margin:0"><iframe id="app" src="/" style="display:block;border:0;width:${w}px;height:${h}px"></iframe></body></html>`});
    if (p === 'api/view/session') return ok({authenticated: true, csrf_token: 'fixture'});
    if (p === 'api/view/switches') return route.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify({contract: 'wizard.app-switches/1', switches: []})});
    if (p === 'api/status') return ok({state: 'ready', account_configured: true});
    if (p === 'api/identity') return ok({identity: {account_id: '11'.repeat(32), npub: '', display_name: 'Owner'}});
    if (p === 'api/contacts') return ok({contacts: []});
    if (p === 'api/invites') return ok({invites: []});
    if (p === 'api/dms') return ok({dms: []});
    if (p === 'api/unified/connectors') return ok({providers: []});
    if (p === 'api/unified/labels') return ok({labels: [], rev: 1});
    if (p === 'api/view/agents') return ok({wizard_agents: [], wizard_levels: [], gateway_connected: true, agents: [], levels: [], log: []});
    if (p.startsWith('api/unified/media/')) {
      const id = decodeURIComponent(p.slice('api/unified/media/'.length)); asked.push(id);
      // Both voice notes are gone from where they lived; only the Wizard-chat one is the media server's 30 days.
      if (id === 'messenger:voice') return route.fulfill({status: 410, contentType: 'application/json', body: JSON.stringify(GONE)});
      return route.fulfill({status: 404, contentType: 'application/json', body: JSON.stringify({ok: false, error: {code: 'not_found', message: 'That voice note is not on Telegram any more'}})});
    }
    if (p === 'api/unified/people') return ok({people: [PERSON], seq: 5});
    if (p === 'api/unified/groups') return ok({groups: [], seq: 5});
    if (p === 'api/unified/people/bo') return ok({person: PERSON, messages: MESSAGES, has_more: false, next_cursor: null, typing: [], notices: []});
    if (p.startsWith('api/unified/updates')) { await new Promise(r => setTimeout(r, 20000)); return ok({seq: 5}); }
    if (p.startsWith('api/')) return ok({});
    const file = path.join(root, p || 'index.html');
    if (!file.startsWith(root) || !fs.existsSync(file)) return route.fulfill({status: 404, body: ''});
    return route.fulfill({status: 200, contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
  });
  await page.goto('https://messenger.test/wizard.html');
  const app = page.frameLocator('#app');
  await app.locator('.u-person', {hasText: 'Bo'}).first().click({timeout: 20000});
  await app.locator('.u-row[data-id="messenger:voice"]').waitFor({timeout: 10000});
  return {ctx, page, app, errors, asked};
}

const said = row => row.locator('.u-expired').evaluate(n => n.textContent.replace(/\s+/g, ' ').trim());

(async () => {
  const browser = await chromium.launch();
  try {
    for (const [w, h] of [[412, 860], [1440, 900]]) {
      const {ctx, page, app, errors, asked} = await open(browser, {w, h});
      // Known gone: drawn as the line at once, nothing asked of the box for them.
      assert.equal(await said(app.locator('.u-row[data-id="messenger:photo"]')), '📷 No longer available(over 30 days old)');
      assert.equal(await said(app.locator('.u-row[data-id="messenger:file"]')), '📎 No longer available(over 30 days old)');
      assert.equal(await app.locator('.u-row[data-id="messenger:photo"] img').count(), 0);
      assert.ok(!asked.includes('messenger:photo') && !asked.includes('messenger:file'), 'no fetch for media the box knows is gone');
      // Found gone on Play: the bubble says so in place; no red error line.
      const voice = app.locator('.u-row[data-id="messenger:voice"]');
      await voice.locator('.u-vplay').click();
      await voice.locator('.u-expired').waitFor({timeout: 8000});
      assert.equal(await said(voice), '🎤 No longer available(over 30 days old)');
      assert.equal(await voice.locator('.u-vplay').count(), 0, 'no play button on a deleted note');
      const red = await app.locator('#u-error').evaluateAll(els => els.map(e => e.textContent.trim()).filter(Boolean));
      assert.deepEqual(red, [], 'no error line for a deleted Wizard-chat note');
      if (out) await page.screenshot({path: path.join(out, `${w}-expired.png`)});
      // Another network's failing note still says why (unchanged).
      const other = app.locator('.u-row[data-id="telegram:voice"]');
      await other.locator('.u-vplay').click();
      await page.waitForTimeout(1500);
      assert.equal(await other.locator('.u-expired').count(), 0);
      assert.equal(await other.locator('.u-vplay').count(), 1);
      assert.deepEqual(errors, []);
      console.log(`expired media ${w}x${h}: ok`);
      await ctx.close();
    }
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
