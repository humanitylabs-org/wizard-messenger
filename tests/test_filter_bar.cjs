// Issue 547 (on for everyone): the pure parts of the one filter bar. node --test tests/test_filter_bar.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const U = require('../static/unified.js');
const {filterChoice, choiceState, labelTones} = U;

test('issue 711: the bar has no width or desktop-shell condition left (one list UI at every size)', () => {
  assert.equal(U.filterBarWanted, undefined);
  assert.equal(U.messagesListWanted, undefined);
});

test('one choice from the list state: the narrowest filter wins a mix left from the two rows', () => {
  assert.deepEqual(filterChoice('all', {net: '', type: 'all', label: ''}), {kind: 'all', value: ''});
  assert.deepEqual(filterChoice('unread', {}), {kind: 'unread', value: ''});
  assert.deepEqual(filterChoice('medium', {}), {kind: 'priority', value: 'medium'});
  assert.deepEqual(filterChoice('low', {type: 'all'}), {kind: 'priority', value: 'low'});
  assert.deepEqual(filterChoice('all', {type: 'groups'}), {kind: 'type', value: 'groups'});
  // (wizard-ux issue 2874: networks are a set beside the other filter for everyone, so Unread stays the choice)
  assert.deepEqual(filterChoice('unread', {net: 'telegram'}), {kind: 'unread', value: ''});
  assert.deepEqual(filterChoice('all', {net: 'telegram'}), {kind: 'net', value: 'telegram'});
  assert.deepEqual(filterChoice('unread', {net: 'telegram', label: 'Family', type: 'direct'}), {kind: 'label', value: 'Family'});
  assert.deepEqual(filterChoice(undefined, undefined), {kind: 'all', value: ''});
});

test('a choice turns every other filter off', () => {
  const none = {seg: 'all', net: '', type: 'all', label: ''};
  assert.deepEqual(choiceState('all'), none);
  assert.deepEqual(choiceState('unread'), {...none, seg: 'unread'});
  assert.deepEqual(choiceState('label', 'Family'), {...none, label: 'Family'});
  assert.deepEqual(choiceState('net', 'line'), {...none, net: 'line'});
  assert.deepEqual(choiceState('priority', 'low'), {...none, seg: 'low'});
  assert.deepEqual(choiceState('priority', 'medium'), {...none, seg: 'medium'});
  assert.deepEqual(choiceState('priority', 'high'), none, 'an unknown priority is All');
  assert.deepEqual(choiceState('type', 'direct'), {...none, type: 'direct'});
  assert.deepEqual(choiceState('label', ''), none);
  for (const c of [{kind: 'label', value: 'Work'}, {kind: 'net', value: 'signal'}, {kind: 'priority', value: 'low'}, {kind: 'type', value: 'groups'}, {kind: 'unread', value: ''}, {kind: 'all', value: ''}]) {
    const st = choiceState(c.kind, c.value);
    assert.deepEqual(filterChoice(st.seg, st), c, 'round trip ' + JSON.stringify(c));
  }
});

test('each label gets its own colour dot, the same one for the same name', () => {
  const names = ['Family', 'Friends', 'Work', 'VIP'];
  const a = labelTones(names), b = labelTones(names);
  assert.deepEqual([...a], [...b], 'stable');
  assert.equal(new Set(a.values()).size, names.length, 'different tones while there are tones left');
  for (const t of a.values()) assert.ok(Number.isInteger(t) && t >= 0 && t < 12);
  const many = labelTones(Array.from({length: 14}, (_, i) => 'L' + i));
  assert.equal(many.size, 14, 'more labels than tones still get one each');
  assert.equal(labelTones([]).size, 0);
});

test('issue 952: the + opens New tab on a saved tab while there is room, keeps the limit and the shortcut', () => {
  const {plusAction} = U;
  assert.equal(plusAction(1, 3, true, true), 'menu', 'Direct on screen and already a tab: the choices open');
  assert.equal(plusAction(1, 3, false, true), 'save', 'an unsaved filter is saved at once');
  assert.equal(plusAction(0, 3, false, false), 'menu', 'only All or Unread on: the choices open');
  assert.equal(plusAction(3, 3, true, true), 'limit', 'at the limit, also on a saved tab');
  assert.equal(plusAction(3, 3, false, true), 'limit');
  assert.equal(plusAction(3, 3, false, false), 'limit');
});
