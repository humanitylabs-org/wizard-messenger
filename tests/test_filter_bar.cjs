// Issue 547 (app switch filter-bar): the pure parts of the one filter bar. node --test tests/test_filter_bar.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const {filterBarWanted, filterChoice, choiceState, labelTones} = require('../static/unified.js');

test('the bar is for phone widths with the box switch on, never the desktop shell', () => {
  assert.equal(filterBarWanted(true, false, 390), true);
  assert.equal(filterBarWanted(true, false, 599), true);
  assert.equal(filterBarWanted(true, false, 600), false, 'a wide window keeps the rows');
  assert.equal(filterBarWanted(true, true, 390), false, 'the desktop shell is never touched');
  assert.equal(filterBarWanted(false, false, 390), false, 'switch off: nothing changes');
  assert.equal(filterBarWanted(undefined, false, 390), false);
  assert.equal(filterBarWanted(true, false, 0), false, 'no width yet: off');
});

test('one choice from the list state: the narrowest filter wins a mix left from the two rows', () => {
  assert.deepEqual(filterChoice('all', {net: '', type: 'all', label: ''}), {kind: 'all', value: ''});
  assert.deepEqual(filterChoice('unread', {}), {kind: 'unread', value: ''});
  assert.deepEqual(filterChoice('medium', {}), {kind: 'priority', value: 'medium'});
  assert.deepEqual(filterChoice('low', {type: 'all'}), {kind: 'priority', value: 'low'});
  assert.deepEqual(filterChoice('all', {type: 'groups'}), {kind: 'type', value: 'groups'});
  assert.deepEqual(filterChoice('unread', {net: 'telegram'}), {kind: 'net', value: 'telegram'});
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
