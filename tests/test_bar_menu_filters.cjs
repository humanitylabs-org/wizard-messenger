// wizard-ux issue 2854 (Wizard's switch wizard/messages-filters, off by default): the items Messenger hands Wizard's
// Messages-tile menu (WizardApp.menu): All, Unread, then the Filter list, the chosen one marked, each with the choice a
// pick makes (applied as Messenger's own Filter menu applies it). node --test tests/test_bar_menu_filters.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const {filterMenuItems, choiceState} = require('../static/unified.js');

const LISTS = {
  unread: 3,
  labels: [{value: 'Family & friends', label: 'Family & friends', count: 2}, {value: 'Work', label: 'Work', count: 0}],
  nets: [{value: 'whatsapp', label: 'WhatsApp', count: 1}, {value: 'private', label: 'Wizard', count: 0}],
  priority: [{value: 'medium', label: 'Medium', count: 0}, {value: 'low', label: 'Low', count: 5}],
  types: [{value: 'direct', label: 'Direct', count: 2}, {value: 'groups', label: 'Groups', count: 1}],
};

test('All and Unread first, then labels, networks, priority and type, each group named', () => {
  const {items} = filterMenuItems({kind: 'all', value: ''}, LISTS);
  assert.deepEqual(items.map(x => [x.id, x.label, x.group || '', x.icon]), [
    ['all', 'All', '', 'all'], ['unread', 'Unread', '', 'unread'],
    ['label-0', 'Family & friends', 'Labels', 'label'], ['label-1', 'Work', 'Labels', 'label'],
    ['net-0', 'WhatsApp', 'Networks', 'network'], ['net-1', 'Wizard', 'Networks', 'network'],
    ['priority-medium', 'Medium', 'Priority', 'priority'], ['priority-low', 'Low', 'Priority', 'low'],
    ['type-direct', 'Direct', 'Type', 'person'], ['type-groups', 'Groups', 'Type', 'group'],
  ]);
  assert.deepEqual(items.filter(x => x.on).map(x => x.id), ['all']);
  assert.deepEqual(items.filter(x => x.count).map(x => [x.id, x.count]), [['unread', 3], ['label-0', 2], ['net-0', 1], ['priority-low', 5], ['type-direct', 2], ['type-groups', 1]], 'zero counts are left out');
  // Ids Wizard accepts (letters, digits, . _ : -, up to 64), whatever a label is called.
  for (const x of items) assert.match(x.id, /^[A-Za-z0-9._:-]{1,64}$/);
});

test('the chosen filter is the one marked, and every pick is the choice Messenger applies', () => {
  for (const [c, id] of [[{kind: 'unread', value: ''}, 'unread'], [{kind: 'label', value: 'Work'}, 'label-1'], [{kind: 'net', value: 'private'}, 'net-1'], [{kind: 'priority', value: 'low'}, 'priority-low'], [{kind: 'type', value: 'groups'}, 'type-groups']]) {
    const {items, picks} = filterMenuItems(c, LISTS);
    assert.deepEqual(items.filter(x => x.on).map(x => x.id), [id]);
    assert.deepEqual(picks[id], c);
  }
  const {picks} = filterMenuItems({kind: 'all', value: ''}, LISTS);
  assert.deepEqual(choiceState(picks['label-0'].kind, picks['label-0'].value), {seg: 'all', net: '', type: 'all', label: 'Family & friends'});
  assert.deepEqual(choiceState(picks.unread.kind, picks.unread.value), {seg: 'unread', net: '', type: 'all', label: ''});
});

test('no labels or networks yet: All, Unread and the fixed groups only', () => {
  const {items} = filterMenuItems({kind: 'all', value: ''}, {unread: 0, priority: LISTS.priority, types: LISTS.types});
  assert.deepEqual(items.map(x => x.id), ['all', 'unread', 'priority-medium', 'priority-low', 'type-direct', 'type-groups']);
});

test('a pick from the tile first leaves what hides the list: a Wizard chat, a chat in one pane, a search', () => {
  const {menuPickLeaves} = require('../static/unified.js');
  assert.equal(menuPickLeaves({native: true, person: 'maya', search: null}, false), 'native');
  assert.equal(menuPickLeaves({native: true, person: null, search: null}, true), 'native', 'a Wizard chat beside the list too');
  assert.equal(menuPickLeaves({person: 'maya', search: null}, false), 'chat');
  assert.equal(menuPickLeaves({person: 'maya', search: null}, true), '', 'the split keeps the chat beside the list');
  assert.equal(menuPickLeaves({person: null, search: 'ma'}, false), 'search');
  assert.equal(menuPickLeaves({person: null, search: null}, false), '');
});
