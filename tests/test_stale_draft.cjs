// Issue 651: this device's kept draft is dropped once the box draft it copies is gone (sent, discarded, deleted by the
// agent); words that never reached the box are kept.
const test = require('node:test');
const assert = require('node:assert/strict');
const {staleDraftCopy} = require('../static/unified.js');

const row = (id, person_id, state = 'draft') => ({id, person_id, state, text: 'x'});

test('a copy of a box draft that is gone is stale', () => {
  const kept = {text: 'Here is the PDF', at: 1, box: 'd1'};
  assert.equal(staleDraftCopy(kept, 'Here is the PDF', 'marco', []), true);
  assert.equal(staleDraftCopy(kept, 'Here is the PDF', 'marco', [row('d1', 'marco', 'sent')]), true);
  assert.equal(staleDraftCopy(kept, 'Here is the PDF', 'marco', [row('d2', 'marco')]), true, 'another draft in the chat is not this one');
});

test('a copy of a box draft that still waits is kept', () => {
  assert.equal(staleDraftCopy({text: 'Hi', at: 1, box: 'd1'}, 'Hi', 'marco', [row('d1', 'marco')]), false);
});

test('words that never reached the box are kept', () => {
  assert.equal(staleDraftCopy({text: 'Running late', at: 1, box: null}, 'Running late', 'james', []), false);
});

test('words changed since the copy are the owner\'s, not the copy', () => {
  assert.equal(staleDraftCopy({text: 'Hi', at: 1, box: 'd1'}, 'Hi there', 'marco', []), false);
  assert.equal(staleDraftCopy(undefined, 'Hi', 'marco', []), false);
  assert.equal(staleDraftCopy({text: '', at: 1, box: 'd1'}, '', 'marco', []), false);
});

test('a draft an older version kept goes only when the chat has no box draft', () => {
  const legacy = {text: 'Happy birthday', at: 1};
  assert.equal(staleDraftCopy(legacy, 'Happy birthday', 'sunny', [row('d9', 'kenji')]), true);
  assert.equal(staleDraftCopy(legacy, 'Happy birthday', 'sunny', [row('d9', 'sunny')]), false);
});
