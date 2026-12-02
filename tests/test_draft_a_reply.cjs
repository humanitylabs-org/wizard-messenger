// Issue 566 (switch draft-a-reply): the pure parts of the one-off Draft a reply.
const test = require('node:test');
const assert = require('node:assert/strict');
const {draftReplyItems, agentsCanDraft, draftPending} = require('../static/unified.js');

const p = {id: 'james', display_name: 'James'};
const asks = [];
const ask = (who, on) => asks.push([who.id, on]);

test('nothing with the switch off, for native chats or without a chat', () => {
  assert.deepEqual(draftReplyItems(p, {on: false, pending: false, can: true}, ask), []);
  assert.deepEqual(draftReplyItems({...p, native: true}, {on: true, pending: false, can: true}, ask), []);
  assert.deepEqual(draftReplyItems(null, {on: true}, ask), []);
});

test('one item that asks, cancels while pending, and is greyed with the reason without Draft-only', () => {
  const [item] = draftReplyItems(p, {on: true, pending: false, can: true}, ask);
  assert.equal(item.label, 'Draft a reply');
  assert.ok(!item.disabled);
  item.run();
  const [unknown] = draftReplyItems(p, {on: true, pending: false, can: null}, ask);
  assert.ok(!unknown.disabled, 'not known yet: still offered');
  const [cancel] = draftReplyItems(p, {on: true, pending: true, can: true}, ask);
  assert.equal(cancel.label, 'Cancel Draft a reply');
  cancel.run();
  assert.deepEqual(asks, [['james', true], ['james', false]]);
  const [grey] = draftReplyItems(p, {on: true, pending: false, can: false}, ask);
  assert.equal(grey.disabled, true);
  assert.equal(grey.hint, 'Give your agent Draft-only in Settings → Agent access');
});

test('agentsCanDraft reads every agent kind', () => {
  assert.equal(agentsCanDraft(null), null);
  assert.equal(agentsCanDraft({wizard_agents: [{level: 'read_only'}], agents: [], app_key: {level: 'no_access'}}), false);
  assert.equal(agentsCanDraft({wizard_agents: [{level: 'draft_only'}]}), true);
  assert.equal(agentsCanDraft({agents: [{level: 'draft_and_send'}]}), true);
  assert.equal(agentsCanDraft({app_key: {level: 'draft_only'}}), true);
});

test('draftPending honours the ttl', () => {
  assert.equal(draftPending({a: 1000}, 'a', 2000, 5000), 1000);
  assert.equal(draftPending({a: 1000}, 'a', 7000, 5000), 0);
  assert.equal(draftPending({}, 'a', 2000, 5000), 0);
  assert.equal(draftPending(null, 'a', 2000, 0), 0);
});
