// Issue 957: hold-menu peek card. node --test tests/test_peek_card.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const {peekSlice, grownTop} = require('../static/unified.js');

test('peekSlice keeps only the newest few, oldest first, never a deleted one', () => {
  const messages = [
    {id: '1', timestamp: 1},
    {id: '2', timestamp: 2, deleted: true},
    {id: '3', timestamp: 3},
    {id: '4', timestamp: 4},
    {id: '5', timestamp: 5},
  ];
  assert.deepEqual(peekSlice(messages, 3).map(m => m.id), ['3', '4', '5']);
  assert.deepEqual(peekSlice(messages, 1).map(m => m.id), ['5']);
});

test('peekSlice is safe with nothing to show', () => {
  assert.deepEqual(peekSlice(undefined, 3), []);
  assert.deepEqual(peekSlice([], 3), []);
  assert.deepEqual(peekSlice([null, {id: '1', deleted: true}], 3), []);
});

test('grownTop keeps the menu items where they are while the card above them grows', () => {
  assert.equal(grownTop(500, 200, 260, 900), 440, 'room above: the bottom edge stays put');
  assert.equal(grownTop(60, 200, 500, 900), 12, 'no room above: down from the top edge');
  assert.equal(grownTop(700, 300, 280, 900), 608, 'never past the bottom');
});
