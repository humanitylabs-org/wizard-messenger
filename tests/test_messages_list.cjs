// Issue 640 (approved, always on): the pure parts of the Messages list in AI chats' look.
// node --test tests/test_messages_list.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const {messagesListWanted, messagesTab, ML_TABS, messagesTabFor, ML_FILTER_TABS, chatDot, foldedCounts, filterChoice} = require('../static/unified.js');

const person = extra => ({identities: [{network: 'whatsapp', kind: 'person'}], unread: 0, ...extra});
const group = extra => ({identities: [{network: 'telegram', kind: 'group'}], unread: 0, ...extra});

test('on at phone width, never the desktop shell', () => {
  assert.equal(messagesListWanted(false, 393), true);
  assert.equal(messagesListWanted(false, 320), true);
  assert.equal(messagesListWanted(false, 600), false, 'a wide window keeps today\'s list');
  assert.equal(messagesListWanted(true, 393), false, 'the desktop shell is never touched');
});

test('the four tabs are the filter bar\'s choices; a label, network or type lights no tab', () => {
  assert.deepEqual(ML_TABS.map(t => t[1]), ['All', 'Unread', 'Medium', 'Low']);
  assert.equal(messagesTab(filterChoice('all', {})), 'all');
  assert.equal(messagesTab(filterChoice('unread', {})), 'unread');
  assert.equal(messagesTab(filterChoice('medium', {})), 'medium');
  assert.equal(messagesTab(filterChoice('low', {})), 'low');
  assert.equal(messagesTab(filterChoice('all', {label: 'Family'})), '');
  assert.equal(messagesTab(filterChoice('all', {net: 'line'})), '');
  assert.equal(messagesTab(filterChoice('all', {type: 'groups'})), '');
});

test('issue 646 (switch bottom-filter): All, Unread, Filter; any other one filter lights Filter', () => {
  assert.deepEqual(ML_FILTER_TABS.map(t => t[1]), ['All', 'Unread', 'Filter']);
  assert.equal(messagesTabFor(filterChoice('all', {}), true), 'all');
  assert.equal(messagesTabFor(filterChoice('unread', {}), true), 'unread');
  assert.equal(messagesTabFor(filterChoice('medium', {}), true), 'filter', 'Medium lives in Filter');
  assert.equal(messagesTabFor(filterChoice('low', {}), true), 'filter', 'Low lives in Filter');
  assert.equal(messagesTabFor(filterChoice('all', {label: 'Family'}), true), 'filter');
  assert.equal(messagesTabFor(filterChoice('all', {net: 'line'}), true), 'filter');
  assert.equal(messagesTabFor(null, true), 'all');
  // Off: the four tabs of issue 640, unchanged.
  assert.equal(messagesTabFor(filterChoice('medium', {}), false), 'medium');
  assert.equal(messagesTabFor(filterChoice('all', {label: 'Family'}), false), '');
});

test('amber when an unread chat needs you, green when it is new, nothing once read', () => {
  assert.equal(chatDot(person({unread: 2})), 'needs', 'a person wrote to you');
  assert.equal(chatDot(group({unread: 1, unread_mentions: 1})), 'needs', 'a group mentions you');
  assert.equal(chatDot(group({unread: 3})), 'new', 'a group without a mention');
  assert.equal(chatDot(person({unread: 1, muted: true})), 'new', 'muted never needs you');
  assert.equal(chatDot(person({unread: 1, medium_priority: true})), 'new');
  assert.equal(chatDot(person({unread: 1, low_priority: true})), 'new');
  assert.equal(chatDot(person({unread: 0})), '', 'read: no mark');
  assert.equal(chatDot(null), '');
});

test('folded rows count snoozed and archived chats; zero hides them', () => {
  assert.deepEqual(foldedCounts([person({}), group({})]), {snoozed: 0, archived: 0});
  assert.deepEqual(foldedCounts([person({snoozed: true}), person({archived: true}), person({archived: true, snoozed: true})]), {snoozed: 1, archived: 2});
  assert.deepEqual(foldedCounts(null), {snoozed: 0, archived: 0});
});
