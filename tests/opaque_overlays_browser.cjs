// James, 28 Oct 2026: an overlay that carries text is never see-through. Nothing behind a sheet, menu,
// toast, sticky label, the words' selection menu or Look up may show through it, in any skin, hosted in
// Wizard (transparent canvas) or standalone.
// Proof: paint each overlay twice, once over loud text and once over nothing, and require identical pixels.
// "hosted" is what Wizard's app client really hands Messenger: only its TOKENS list, set inline on <html>
// (wizard-ux web/core/app-client.js applyTheme), plus data-wz-hosted. Messenger loads no kit tokens file, so
// --wz-panel never arrives and --wz-surface-raised is near-transparent ink there (issue 660).
// Env: STATIC_DIR (Messenger static/), PLAYWRIGHT_MODULE,
//      TOKENS_CSS (wizard-ux web/kit/wizard-tokens.css: all five skins, each also checked with the kit file
//      loaded; without it the Nebula and Grove tokens below are used),
//      optional UNIFIED_CSS to test an older unified.css (the live image's) under the new app.css.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const dir = process.env.STATIC_DIR || path.join(__dirname, '..', 'static');
const css = [
  fs.readFileSync(path.join(dir, 'app.css'), 'utf8'),
  fs.readFileSync(process.env.UNIFIED_CSS || path.join(dir, 'unified.css'), 'utf8'),
].join('\n');
const kit = process.env.TOKENS_CSS ? fs.readFileSync(process.env.TOKENS_CSS, 'utf8') : '';
// The app client's token list (wizard-ux web/core/app-client.js TOKENS).
const TOKENS = ['canvas', 'base', 'chrome', 'overlay', 'surface', 'surface-raised', 'text', 'text-secondary', 'text-muted', 'border', 'accent', 'accent-soft', 'on-accent', 'reader-surface'];
// Nebula and Grove as wizard-ux kit/wizard-tokens.css defines them, with the hosted transparent canvas.
const FALLBACK = {
  nebula: {canvas: 'transparent', base: '#05030c', chrome: 'rgba(12,8,26,.82)', overlay: 'rgba(28,19,58,.72)', surface: 'color-mix(in srgb, #f3efff 6%, transparent)',
    'surface-raised': 'color-mix(in srgb, #f3efff 10%, transparent)', text: '#f3efff', 'text-secondary': '#b9b0d8', 'text-muted': '#7d74a3', border: 'rgba(205,190,255,.24)',
    accent: '#b99bff', 'accent-soft': 'color-mix(in srgb, #b99bff 16%, transparent)', 'on-accent': '#05030c', 'reader-surface': 'transparent'},
  grove: {canvas: 'transparent', base: '#050b07', chrome: 'rgba(8,15,10,.84)', overlay: 'rgba(16,32,22,.78)', surface: 'color-mix(in srgb, #eef5e9 6%, transparent)',
    'surface-raised': 'color-mix(in srgb, #eef5e9 10%, transparent)', text: '#eef5e9', 'text-secondary': '#b5cbb9', 'text-muted': '#7f9a86', border: 'rgba(207,232,200,.26)',
    accent: '#e6c66b', 'accent-soft': 'color-mix(in srgb, #e6c66b 16%, transparent)', 'on-accent': '#050b07', 'reader-surface': 'transparent'},
};
const loud = Array.from({length: 60}, (_, i) => `<p style="margin:0;font:700 28px sans-serif;color:${i % 2 ? '#fff' : '#ff0'}">BEHIND TEXT ${i} WWWWWWWWWWWWWW</p>`).join('');
const inline = tokens => Object.entries(tokens).map(([k, v]) => `--wz-${k}:${v}`).join(';');
const root = (mode, skin, tokens) => mode === 'standalone' ? '' : mode === 'hosted' ? `data-skin="${skin}" data-wz-hosted="" style="${inline(tokens)}"` : `data-skin="${skin}" data-wz-hosted=""`;
const html = (mode, skin, tokens) => `<!doctype html><html ${root(mode, skin, tokens)}><head><style>${mode === 'kit' ? kit : ''}\n${css}</style></head>
<body style="background:#000"><main id="messenger" style="position:relative;height:640px;overflow:hidden">
<div id="behind" style="position:absolute;inset:0">${loud}</div>
<div class="u-overlay" style="animation:none"><section class="u-sheet" style="animation:none;height:300px"><h2>Settings</h2><p class="helper">Connect an account</p></section></div>
<p class="u-toast" style="bottom:20px">Saved</p>
<div style="position:absolute;top:0;left:0;right:0;display:flex;flex-direction:column"><span class="u-day">Today</span></div>
<div class="sheet-layer" style="animation:none;inset:auto 0 0 0;height:120px;background:none"><section class="sheet" style="animation:none;height:100px">Marmot sheet</section></div>
<div class="selmenu two u-selmenu on" role="menu" style="left:16px;top:60px;transition:none"><div class="sm-top"><button data-sm="copy"><span>Copy</span></button><button data-sm="share"><span>Share</span></button><button data-sm="quote"><span>Quote</span></button><button data-sm="lookup"><span>Look up</span></button></div></div>
<div class="u-lookup" role="dialog" style="left:16px;top:150px;width:300px;transition:none"><div class="lk-scroll"><div class="lk-term">serendipity</div><p class="lk-body">Finding something good by chance.</p><small>AI explanation</small></div><span class="lk-stem" aria-hidden="true"></span></div>
<div style="position:absolute;inset:330px 0 auto 0;height:60px"><div class="u-find"><div class="u-find-row"><input class="u-find-input" value="pelican"></div></div></div>
<div style="position:absolute;inset:400px 0 auto 0;height:80px"><div class="u-find-list"><button class="u-person u-result"><span class="u-person-info"><strong>Mina</strong></span></button></div></div>
</main></body></html>`;
const regions = ['.u-find', '.u-find-list', '.u-overlay > .u-sheet', '.u-toast', '.u-day', '.sheet-layer > .sheet', '.u-selmenu', '.u-lookup'];

// The tokens the shell hands over for each skin, read from the kit file the way a browser resolves them.
async function skinTokens(page) {
  if (!kit) return FALLBACK;
  const out = {};
  for (const skin of ['nebula', 'grove', 'tide', 'ember', 'signal']) {
    await page.setContent(`<!doctype html><html data-skin="${skin}" data-wz-hosted=""><head><style>${kit}</style></head><body></body></html>`);
    out[skin] = await page.evaluate(list => Object.fromEntries(list.map(k => [k, getComputedStyle(document.documentElement).getPropertyValue('--wz-' + k).trim()])), TOKENS);
  }
  return out;
}

(async () => {
  const browser = await chromium.launch({headless: true, args: ['--no-sandbox']});
  const page = await browser.newPage({viewport: {width: 360, height: 640}, deviceScaleFactor: 1});
  const cases = [];
  for (const [skin, tokens] of Object.entries(await skinTokens(page))) {
    cases.push(['hosted', skin, tokens]);
    if (kit) cases.push(['kit', skin, null]);
  }
  cases.push(['standalone', 'standalone', null]);
  assert(cases.filter(c => c[0] === 'hosted').length >= 2, 'at least two hosted skins');
  const results = [];
  for (const [mode, skin, tokens] of cases) {
    await page.setContent(html(mode, skin, tokens));
    for (const sel of regions) {
      const el = page.locator(sel);
      // Clip inside the rounded corners so only the panel fill is compared.
      const b = await el.boundingBox(); assert(b && b.width > 20 && b.height > 10, `${sel} rendered`);
      const clip = {x: b.x + 12, y: b.y + 4, width: b.width - 24, height: b.height - 8};
      await page.evaluate(() => { document.getElementById('behind').style.visibility = 'visible'; });
      const over = await page.screenshot({clip});
      await page.evaluate(() => { document.getElementById('behind').style.visibility = 'hidden'; });
      const bare = await page.screenshot({clip});
      results.push({mode, skin, sel, opaque: over.equals(bare), bg: await el.evaluate(e => getComputedStyle(e).backgroundColor)});
    }
  }
  await browser.close();
  const bad = results.filter(r => !r.opaque);
  console.log(JSON.stringify({checked: results.length, cases: cases.map(c => c[0] + ':' + c[1]), see_through: bad}, null, 1));
  assert.equal(bad.length, 0, 'text overlays must be fully opaque');
  console.log('PASS opaque overlays');
})().catch(e => { console.error(e); process.exit(1); });
