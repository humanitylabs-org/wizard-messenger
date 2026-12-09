// Issue 720: an email the bridge handed over as [a@b.com](mailto:a@b.com) showed as raw Markdown in the bubble.
// SYNTHETIC DOM only (the real bubble renderer richText from static/unified.js); the browser check is
// tests/mail_links_stage.py + tests/mail_links_browser.cjs.
const test = require('node:test'), assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const {unwrapLinks} = require('../static/unified.js');
const {makeDocument, browserContext} = require('./helpers/unified_browser_context.cjs');

function bubble(text) {
  const document = makeDocument(), root = document.createElement('main'); root.id = 'messenger'; document.body.append(root);
  const app = browserContext({document, overrides: {matchMedia: () => ({matches: false, addEventListener() {}}), ResizeObserver: class { observe() {} disconnect() {} }, navigator: {vibrate() {}}, getComputedStyle: () => ({})}});
  const source = fs.readFileSync(require.resolve('../static/unified.js'), 'utf8').replace('  window.MessengerUnified = {', '  window.__mailQA = {richText};\n  window.MessengerUnified = {');
  vm.runInNewContext(source, app.context);
  const p = app.context.__mailQA.richText('u-text', text, {});
  const out = {text: p.textContent, links: [...p.querySelectorAll('a')].map(a => [a.textContent, a.href, a.target || ''])};
  app.dispose(); return out;
}

test('the issue message shows the address as one mailto link, opened in place', () => {
  assert.deepEqual(bubble('[djcoffeepot@gmail.com](mailto:djcoffeepot@gmail.com)'),
    {text: 'djcoffeepot@gmail.com', links: [['djcoffeepot@gmail.com', 'mailto:djcoffeepot@gmail.com', '']]});
});
test('tel: links show their label; bare emails link; an @ inside a web link stays that link', () => {
  const b = bubble('Write to jan.m+wiz@example.org, call [+1 555 0100](tel:+15550100) or see https://aiwizards.com/a@b');
  assert.equal(b.text, 'Write to jan.m+wiz@example.org, call +1 555 0100 or see https://aiwizards.com/a@b');
  assert.deepEqual(b.links, [['jan.m+wiz@example.org', 'mailto:jan.m+wiz@example.org', ''], ['+1 555 0100', 'tel:+15550100', ''],
    ['https://aiwizards.com/a@b', 'https://aiwizards.com/a@b', '_blank']]);
});
test('other schemes and look-alikes stay plain text', () => {
  for (const t of ['[x](javascript:alert(1))', '[y](data:text/html,hi)', 'user@localhost', 'a@b.c', '`a@b.com`'])
    assert.deepEqual(bubble(t).links, [], t);
  assert.equal(bubble('[x](javascript:alert(1))').text, '[x](javascript:alert(1))');
  assert.equal(bubble('Mail me at a@b.com.').links[0][1], 'mailto:a@b.com');
});
test('copy gives the words the bubble shows; the shown text keeps the Markdown for the renderer', () => {
  assert.equal(unwrapLinks('[djcoffeepot@gmail.com](mailto:djcoffeepot@gmail.com)', true), 'djcoffeepot@gmail.com');
  assert.equal(unwrapLinks('[Jan](mailto:jan@example.org)', true), 'Jan (jan@example.org)');
  assert.equal(unwrapLinks('[+1 555 0100](tel:+15550100)', true), '+1 555 0100 (+15550100)');
  assert.equal(unwrapLinks('[a@b.com](mailto:a@b.com)'), '[a@b.com](mailto:a@b.com)');
  assert.equal(unwrapLinks('`[a@b.com](mailto:a@b.com)`', true), '[a@b.com](mailto:a@b.com)');
});
