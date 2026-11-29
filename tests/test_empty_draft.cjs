// Issue 505: a draft shows (chat-list "Draft:" line, compact chip, drafts-first order, stacked bubble) only while it
// holds words or an attachment.
const test = require('node:test');
const assert = require('node:assert/strict');
const {draftShows, chatOrder} = require('../static/unified.js');

test('words or an attachment make a draft worth showing', () => {
  assert.equal(draftShows({state: 'draft', text: 'Hi'}), true);
  assert.equal(draftShows({state: 'draft', text: '', attachments: [{id: 'a'}]}), true);
  assert.equal(draftShows({state: 'draft', text: 'Hi', attachments: []}), true);
});

test('an empty, blank or closed draft is not', () => {
  assert.equal(draftShows({state: 'draft', text: '', attachments: []}), false);
  assert.equal(draftShows({state: 'draft', text: ' \n\t '}), false);
  assert.equal(draftShows({state: 'draft'}), false);
  assert.equal(draftShows({state: 'sent', text: 'Hi'}), false);
  assert.equal(draftShows(null), false);
});

test('a chat whose only draft is empty is not pinned to the top', () => {
  const rows = [{id: 'fam', last: {timestamp: 1}}, {id: 'new', last: {timestamp: 9}}];
  const drafts = {fam: {state: 'draft', text: '', attachments: [], updated: 5}};
  const order = chatOrder(rows, {draftsFirst: true, draftOf: p => draftShows(drafts[p.id]) ? drafts[p.id] : null});
  assert.deepEqual(order.map(p => p.id), ['new', 'fam']);
});
