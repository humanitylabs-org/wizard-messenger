const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
// Issue 923: a box translation is kept by message id, so it lands on whichever object the thread holds when the
// answer arrives (or is painted), never only on the object captured at tap time.
const src = fs.readFileSync(path.join(__dirname, '../static/unified.js'), 'utf8');
const start = src.indexOf('  const boxTranslated = new Map();');
const end = src.indexOf('\n', src.indexOf('  function adoptEverywhere(id)'));
assert.ok(start > 0 && end > start, 'translation-by-id block found in unified.js');

function load(threads) {
  const ctx = {store: {threads}};
  vm.runInNewContext(src.slice(start, end) + '\nthis.api = {keepTranslation, adoptTranslation, boxTranslated};', ctx);
  return ctx.api;
}

test('the answer reaches the object that replaced the tapped one', () => {
  const tapped = {id: '$a', original: 'สวัสดี'}, fresh = {id: '$a', original: 'สวัสดี'};
  const {keepTranslation} = load({ann: {messages: [fresh]}});
  keepTranslation(tapped, 'Hello');
  assert.equal(tapped.translated, 'Hello');
  assert.equal(fresh.translated, 'Hello');
});

test('a later copy of the message is given the kept translation when painted', () => {
  const {keepTranslation, adoptTranslation} = load({});
  keepTranslation({id: '$a', original: 'สวัสดี'}, 'Hello');
  assert.equal(adoptTranslation({id: '$a', original: 'สวัสดี'}).translated, 'Hello');
});

test('an edited message (new text) does not show the old translation', () => {
  const {keepTranslation, adoptTranslation} = load({});
  keepTranslation({id: '$a', original: 'สวัสดี'}, 'Hello');
  assert.equal(adoptTranslation({id: '$a', original: 'ขอบคุณ'}).translated, undefined);
});

test('a translation the box already sent is kept as it is', () => {
  const {keepTranslation, adoptTranslation} = load({});
  keepTranslation({id: '$a', original: 'สวัสดี'}, 'Hello');
  assert.equal(adoptTranslation({id: '$a', original: 'สวัสดี', translated: 'Hi there'}).translated, 'Hi there');
});
