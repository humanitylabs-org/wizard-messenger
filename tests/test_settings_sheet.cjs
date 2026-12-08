// Issue 559 (approved, always on): the pure parts of Settings as one list. node --test tests/test_settings_sheet.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const {sheetSwipe} = require('../static/unified.js');

test('a swipe down closes the sheet when it is far or quick, only from the top of the list', () => {
  assert.equal(sheetSwipe(120, 400), true, 'far enough');
  assert.equal(sheetSwipe(60, 80), true, 'a quick flick');
  assert.equal(sheetSwipe(60, 400), false, 'short and slow springs back');
  assert.equal(sheetSwipe(20, 10), false, 'too short even when quick');
  assert.equal(sheetSwipe(-200, 100), false, 'upward never closes');
  assert.equal(sheetSwipe(200, 100, false), false, 'a scrolled list scrolls instead');
});
