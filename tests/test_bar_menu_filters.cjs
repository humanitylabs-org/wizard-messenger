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
  for (const [c, id] of [[{kind: 'unread', value: ''}, 'unread'], [{kind: 'label', value: 'Work'}, 'label-1'], [{kind: 'priority', value: 'low'}, 'priority-low'], [{kind: 'type', value: 'groups'}, 'type-groups']]) {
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

// wizard-ux issue 2860 (on for everyone since wizard-ux issue 2874): Networks as one row of the networks' own icons that
// toggle, combined with the one other filter; All clears both; "Settings and more" ends the list.
const {netSet, toggleNet, keptNets, otherChoice, netChoiceName, filterChoice} = require('../static/unified.js');
test('issue 2860: networks are a set that toggles', () => {
  assert.deepEqual(netSet(''), []); assert.deepEqual(netSet('whatsapp,line'), ['whatsapp', 'line']);
  assert.equal(toggleNet('', 'whatsapp'), 'whatsapp');
  assert.equal(toggleNet('whatsapp', 'line'), 'whatsapp,line');
  assert.equal(toggleNet('whatsapp,line', 'whatsapp'), 'line', 'a second tap takes it away');
  assert.equal(toggleNet('line', 'line'), '', 'none on: every network');
  const name = v => ({whatsapp: 'WhatsApp', line: 'LINE', signal: 'Signal'})[v];
  assert.equal(netChoiceName('line', name), 'LINE'); assert.equal(netChoiceName('whatsapp,line', name), 'WhatsApp + LINE');
  assert.equal(netChoiceName('whatsapp,line,signal', name), '3 networks');
});
test('issue 2860: networks combine with the other filter; All clears them', () => {
  assert.deepEqual(choiceState('unread', '', 'whatsapp,line'), {seg: 'unread', net: 'whatsapp,line', type: 'all', label: ''}, 'Unread with WhatsApp and LINE');
  assert.deepEqual(choiceState('label', 'Work', 'line'), {seg: 'all', net: 'line', type: 'all', label: 'Work'});
  assert.deepEqual(choiceState('all', '', 'whatsapp,line'), {seg: 'all', net: '', type: 'all', label: ''}, 'All clears the networks too');
  assert.deepEqual(choiceState('none', '', 'line'), {seg: 'all', net: 'line', type: 'all', label: ''}, 'the other filter off, networks kept');
  assert.deepEqual(choiceState('unread', ''), {seg: 'unread', net: '', type: 'all', label: ''}, 'no networks on: Unread alone');
  assert.deepEqual(otherChoice('unread', {net: 'whatsapp,line', type: 'all', label: ''}), {kind: 'unread', value: ''});
  assert.deepEqual(filterChoice('unread', {net: 'line', type: 'all', label: ''}), {kind: 'unread', value: ''}, 'the other filter comes first');
  assert.deepEqual(filterChoice('all', {net: 'whatsapp,line', type: 'all', label: ''}), {kind: 'net', value: 'whatsapp,line'}, 'networks only');
});
test('issue 2860: the menu draws Networks as icon toggles, marks each that is on, and ends with Settings and more', () => {
  const img = v => 'data:image/svg+xml;base64,' + Buffer.from(v).toString('base64');
  const {items, picks} = filterMenuItems({kind: 'unread', value: ''}, LISTS, {nets: ['whatsapp'], img, more: 'Settings and more'});
  const nets = items.filter(x => x.group === 'Networks');
  assert.deepEqual(nets.map(x => [x.id, x.label, x.toggle, x.on, x.img]), [['net-0', 'WhatsApp', true, true, img('whatsapp')], ['net-1', 'Wizard', true, false, img('private')]]);
  assert.deepEqual(picks['net-0'], {kind: 'net', value: 'whatsapp', toggle: true});
  assert.deepEqual(items.filter(x => x.on).map(x => x.id), ['unread', 'net-0'], 'Unread and WhatsApp on together');
  assert.deepEqual(items.at(-1), {id: 'more', label: 'Settings and more', icon: 'settings', group: 'More', on: false}); assert.equal(picks.more.kind, 'more');
  const none = filterMenuItems({kind: 'all', value: ''}, LISTS, {nets: [], img});
  assert.deepEqual(none.items.filter(x => x.on).map(x => x.id), ['all'], 'nothing on: All');
  assert.equal(filterMenuItems({kind: 'all', value: ''}, LISTS, {nets: ['whatsapp'], img}).items[0].on, false, 'a network on: All is not');
  const bare = filterMenuItems({kind: 'all', value: ''}, LISTS);
  assert.ok(bare.items.filter(x => x.group === 'Networks').every(x => x.toggle && !x.img), 'no pictures (outside Wizard): toggles with no img');
  assert.ok(bare.items.every(x => x.id !== 'more'), 'no Settings and more unless asked');
});
test('issue 2874: each network icon carries its own colour as a contrast hint, and only beside a picture', () => {
  const img = v => v === 'private' ? '' : 'data:image/svg+xml;base64,' + Buffer.from(v).toString('base64');
  const tint = v => ({whatsapp: '#25d366', private: '#123456'})[v];
  const nets = filterMenuItems({kind: 'all', value: ''}, LISTS, {nets: [], img, tint}).items.filter(x => x.group === 'Networks');
  assert.deepEqual(nets.map(x => [x.id, x.tint]), [['net-0', '#25d366'], ['net-1', undefined]], 'no picture, no tint');
  const broken = filterMenuItems({kind: 'all', value: ''}, LISTS, {nets: [], img: () => { throw new Error('x'); }}).items.filter(x => x.group === 'Networks');
  assert.ok(broken.every(x => !x.img && !x.tint), 'a failing picture: the item without one');
});

test('issue 2860: a network no longer there drops from the set on a list paint', () => {
  const nets = ['line', 'signal', 'whatsapp'];
  assert.equal(keptNets('whatsapp,line', nets), 'whatsapp,line', 'both kept');
  assert.equal(keptNets('whatsapp,telegram', nets), 'whatsapp', 'a network no longer there drops');
  assert.equal(keptNets('', nets), '');
});
test('issue 2860, 2874: a network\'s mark as a safe data image (brand glyph with no disc, or its letter), escaped', () => {
  const vm = require('node:vm'), fs = require('node:fs'), path = require('node:path');
  const window = {btoa: s => Buffer.from(s, 'binary').toString('base64'), document: {}};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../static/connectors.js'), 'utf8'), {window, unescape, encodeURIComponent, console});
  const svg = net => { const u = window.MessengerConnectors.badgeImage(net); assert.match(u, /^data:image\/svg\+xml;base64,[A-Za-z0-9+/]+={0,2}$/); return Buffer.from(u.split(',')[1], 'base64').toString('utf8'); };
  const wa = svg('whatsapp');
  assert.match(wa, /^<svg xmlns="http:\/\/www.w3.org\/2000\/svg" viewBox="0 0 24 24"><path fill="#25D366" d="M17\.472[^"]*"\/><\/svg>$/, 'the glyph alone, full size, in its brand colour');
  for (const net of ['whatsapp', 'telegram', 'line', 'signal', 'twitter', 'slack', 'private']) assert.doesNotMatch(svg(net), /<circle|fill="white"/, net + ': no white disc behind it');
  assert.match(svg('linkedin'), /<circle cx="12" cy="12" r="12" fill="#0A66C2"\/><text [^>]*fill="white">in<\/text>/, 'no glyph: its text mark on a small brand disc');
  const T = window.MessengerConnectors.badgeTint;
  assert.equal(T('twitter'), '#000000'); assert.equal(T('whatsapp'), '#25d366'); assert.equal(T('slack'), '#4a154b');
  assert.equal(T('linkedin'), '', 'a text mark on its disc needs no hint'); assert.equal(T('private'), '', 'no plain colour: no hint'); assert.equal(T('<x>'), '');
  const odd = svg('<x>"&');
  assert.match(odd, /<text [^>]*>&lt;<\/text>/, 'no glyph: its first letter, escaped');
  assert.doesNotMatch(odd, /<x>|"&"/, 'nothing unescaped from the name');
  assert.match(odd, /fill="gray"/, 'an unknown network: a plain colour');
});

// wizard-ux issue 2923 (Wizard's switch wizard/tile-menu-hint): the words Wizard's Messages tile shows after its name.
test('issue 2923: the tile label names what is on, nothing for All', () => {
  const {menuTileLabel} = require('../static/unified.js');
  const name = {choice: c => ({label: c.value, priority: 'Low', type: 'Groups'})[c.kind] || '', net: v => ({whatsapp: 'WhatsApp', signal: 'Signal', telegram: 'Telegram'})[v] || v};
  assert.equal(menuTileLabel({kind: 'all', value: ''}, '', name), '');
  assert.equal(menuTileLabel({kind: 'unread', value: ''}, '', name), 'Unread');
  assert.equal(menuTileLabel({kind: 'label', value: 'Family'}, '', name), 'Family');
  assert.equal(menuTileLabel({kind: 'priority', value: 'low'}, '', name), 'Low');
  assert.equal(menuTileLabel({kind: 'all', value: ''}, 'whatsapp', name), 'WhatsApp');
  assert.equal(menuTileLabel({kind: 'unread', value: ''}, 'whatsapp,signal', name), 'Unread · WhatsApp + Signal');
  assert.equal(menuTileLabel({kind: 'type', value: 'groups'}, 'whatsapp,signal,telegram', name), 'Groups · 3 networks');
});
