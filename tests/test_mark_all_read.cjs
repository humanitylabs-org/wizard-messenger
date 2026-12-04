const test = require('node:test');
const assert = require('node:assert/strict');
const {markAllPlan, markAllWords} = require('../static/unified.js');
// Issue 585 (switch mark-all-read): what Mark all read in the list's ⋯ menu clears.

const row = (id, unread, ts = 1000, extra = {}) => ({id, unread, last: {timestamp: ts}, ...extra});

test('counts every unread chat and group once, and nothing read', () => {
  const people = [row('a', 3, 1800000000000), row('b', 0), row('c', 1)], groups = [row('g', 18), row('a', 3)];
  const plan = markAllPlan([people, groups], [], 1700000000000);
  assert.equal(plan.count, 3);
  assert.deepEqual([...new Set(plan.rows.map(p => p.id))].sort(), ['a', 'c', 'g']);
  // The read position covers what the list showed even when this device's clock is behind (no 32-bit truncation).
  assert.equal(plan.stamp, 1800000000000);
});

test('the read position is now when that is later than every shown message', () => {
  assert.equal(markAllPlan([[row('a', 1, 5)]], [], 1796349714431).stamp, 1796349714431);
});

test('private Messenger chats count when they can be marked seen; invites stay', () => {
  const setRead = () => {};
  const natives = [{id: 'private:1', native: true, unread: 1, setRead}, {id: 'private:2', native: true, unread: 1, invite: true, setRead},
    {id: 'private:3', native: true, unread: 0, setRead}, {id: 'private:4', native: true, unread: 1}];
  const plan = markAllPlan([[row('a', 1)]], natives, 0);
  assert.equal(plan.count, 2);
  assert.deepEqual(plan.natives.map(p => p.id), ['private:1']);
  // A native twin shown in the unified list is never sent to the box.
  assert.equal(markAllPlan([[{id: 'private:1', native: true, unread: 1}]], [], 0).rows.length, 0);
});

test('nothing unread: nothing to offer', () => {
  assert.equal(markAllPlan([null, [row('a', 0)]], undefined, 0).count, 0);
});

test('the toast', () => {
  assert.equal(markAllWords(1), '1 chat marked read');
  assert.equal(markAllWords(6), '6 chats marked read');
});
