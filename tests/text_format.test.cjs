// Issue 946: Telegram's formatting (italic, bold, spoilers...) showed as plain text. SYNTHETIC DOM only (the real bubble
// renderer richText from static/unified.js, fed the style ranges the box makes from formatted_body); the browser check
// is tests/text_format_stage.py + tests/text_format_browser.cjs.
const test = require('node:test'), assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const {makeDocument, browserContext} = require('./helpers/unified_browser_context.cjs');

function render(text, m) {
  const document = makeDocument(), root = document.createElement('main'); root.id = 'messenger'; document.body.append(root);
  const app = browserContext({document, overrides: {matchMedia: () => ({matches: false, addEventListener() {}}), ResizeObserver: class { observe() {} disconnect() {} }, navigator: {vibrate() {}}, getComputedStyle: () => ({})}});
  const source = fs.readFileSync(require.resolve('../static/unified.js'), 'utf8').replace('  window.MessengerUnified = {', '  window.__fmtQA = {richText};\n  window.MessengerUnified = {');
  vm.runInNewContext(source, app.context);
  const p = app.context.__fmtQA.richText('u-text', text, m);
  return {p, html: inner(p), text: p.textContent, dispose: () => app.dispose()};
}
// The fixture DOM has no innerHTML: write the tree out the same way (class first, then attributes by name).
const esc = t => t.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const inner = el => esc(el._text) + el.children.map(c => c.tagName === '#text' ? esc(c._text) :
  '<' + c.tagName + (c.className ? ' class="' + c.className + '"' : '') + Object.keys(c.attrs).filter(k => k !== 'class').sort().map(k => ' ' + k + '="' + c.attrs[k] + '"').join('') + '>' + inner(c) + '</' + c.tagName + '>').join('');
const f = (kind, start, end, href) => ({kind, start, end, ...(href ? {href} : {})});

test('the issue message: each style as its own element, words unchanged', () => {
  const text = 'This is italic, bold, gone, secret and run me now';
  const r = render(text, {format: [f('i', 8, 14), f('b', 16, 20), f('s', 22, 26), f('spoiler', 28, 34), f('code', 39, 45)]});
  assert.equal(r.text, text);
  assert.equal(r.html, 'This is <em>italic</em>, <strong>bold</strong>, <s>gone</s>, <span class="u-spoiler" aria-label="Spoiler, tap to show" role="button">secret</span> and <code class="u-code">run me</code> now');
  r.dispose();
});
test('a spoiler shows on tap and stays shown', () => {
  const r = render('a secret', {format: [f('spoiler', 2, 8)]}), s = r.p.querySelector('span');
  const tap = () => { const e = {type: 'click', stopped: false, preventDefault() { this.defaultPrevented = true; }, stopPropagation() { this.stopped = true; }}; s.dispatchEvent(e); return e; };
  assert.equal(s.classList.contains('u-spoiler'), true); assert.equal(s.classList.contains('shown'), false);
  assert.equal(tap().stopped, true, 'the first tap only reveals (no menu, no other tap action)');
  assert.equal(s.classList.contains('shown'), true); assert.equal(s.getAttribute('role'), null);
  assert.equal(tap().stopped, false, 'once shown, taps behave as before'); r.dispose();
});
test('nested and crossing styles, quotes and code blocks', () => {
  assert.equal(render('bold italic', {format: [f('b', 0, 11), f('i', 5, 11)]}).html, '<strong>bold <em>italic</em></strong>');
  assert.equal(render('abcdef', {format: [f('b', 0, 4), f('i', 2, 6)]}).html, '<strong>ab<em>cd</em></strong><em>ef</em>');
  assert.equal(render('Q:\nquoted\nx = 1', {format: [f('quote', 3, 9), f('pre', 10, 15)]}).html,
    'Q:\n<span class="u-fmt-quote u-fmt-block">quoted</span>\n<code class="u-code-block u-fmt-block">x = 1</code>');
  // Code keeps its characters: no marker or link styling inside it.
  assert.equal(render('run *a* https://x.org', {format: [f('code', 0, 21)]}).html, '<code class="u-code">run *a* https://x.org</code>');
});
test('links: the sender\'s own links open safely; other schemes are dropped; bare URLs still link', () => {
  const r = render('see the docs at https://aiwizards.com/mac', {format: [f('u', 4, 12), f('link', 8, 12, 'https://aiwizards.com/docs')]});
  const links = r.p.querySelectorAll('a').map(a => [a.textContent, a.href, a.target, a.rel]);
  assert.deepEqual(links, [['docs', 'https://aiwizards.com/docs', '_blank', 'noopener noreferrer'], ['https://aiwizards.com/mac', 'https://aiwizards.com/mac', '_blank', 'noopener noreferrer']]);
  assert.equal(r.p.querySelector('u').textContent, 'the docs');
  assert.equal(render('click', {format: [f('link', 0, 5, 'javascript:alert(1)')]}).html, 'click');
});
test('mention chips inside and next to formatting', () => {
  const r = render('Hi @Miguel, look', {mentions: [{text: '@Miguel', start: 3, end: 10, id: '@telegram_1:x'}], format: [f('b', 0, 10), f('i', 12, 16)]});
  assert.equal(r.text, 'Hi @Miguel, look');
  assert.equal(r.p.querySelector('strong .u-mention').textContent, '@Miguel');
  assert.equal(r.p.querySelector('em').textContent, 'look');
});
test('no ranges, bad ranges or a translation: the old marker rendering, never raw HTML', () => {
  assert.equal(render('An *important* _note_', {}).html, 'An <strong>important</strong> <em>note</em>');
  for (const bad of [[f('i', 5, 99)], [f('i', -1, 2)], [f('x', 0, 2)], [f('i', 3, 3)], [{kind: 'i', start: '0', end: 2}], [f('constructor', 0, 2)]])
    assert.equal(render('<b>hi</b> x', {format: bad}).html, '&lt;b&gt;hi&lt;/b&gt; x', JSON.stringify(bad));
  assert.equal(render('<b>hi</b>', {format: [f('i', 0, 9)]}).html, '<em>&lt;b&gt;hi&lt;/b&gt;</em>');
  assert.equal(render('plain', null).html, 'plain');
});
