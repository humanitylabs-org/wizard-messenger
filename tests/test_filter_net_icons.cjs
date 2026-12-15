// Issue 815: Messenger's own Filter ▴ (the desktop, outside Wizard) draws Networks as the phone's Messages-tile menu
// does (wizard-ux issue 2860/2874), from the same filterMenuItems items: the network's own mark, a skin-coloured mask
// when its colour would vanish on the skin, its first letter when it has none; ring when on, dimmed while another is on.
// node --test tests/test_filter_net_icons.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const {filterMenuItems, markFaint, netCellLook} = require('../static/unified.js');

const LISTS = {nets: [{value: 'whatsapp', label: 'WhatsApp', count: 3}, {value: 'twitter', label: 'X', count: 0}, {value: 'odd', label: 'Odd', count: 120}]};
const IMG = {whatsapp: 'data:image/svg+xml;base64,AA', twitter: 'data:image/svg+xml;base64,BB'};
const TINT = {whatsapp: '#25d366', twitter: '#000000'};
const opt = nets => ({nets, img: v => IMG[v] || '', tint: v => TINT[v] || ''});
const cells = (nets, light) => {
  const items = filterMenuItems({kind: 'all', value: ''}, LISTS, opt(nets)).items.filter(x => x.toggle), some = items.some(x => x.on);
  return items.map(x => netCellLook(x, some, light));
};

test('a mark that would vanish on the skin is judged as Wizard judges it (X black on dark, white on light)', () => {
  assert.equal(markFaint('#000000', false), true);
  assert.equal(markFaint('#000000', true), false);
  assert.equal(markFaint('#ffffff', true), true);
  assert.equal(markFaint('#25d366', false), false);
  assert.equal(markFaint('', false), false);
  assert.equal(markFaint('gray', false), false);
});

test('none on: every network its own mark, none dimmed, counts readable', () => {
  assert.deepEqual(cells([], false).map(c => [c.mark, c.state, c.count, c.label]), [
    ['img', '', '3', 'WhatsApp, 3 unread'], ['mono', '', '', 'X'], ['letter', '', '99+', 'Odd, 99+ unread'],
  ]);
  assert.deepEqual(cells([], true).map(c => c.mark), ['img', 'img', 'letter'], 'X keeps its black on a light skin');
  assert.equal(cells([], false)[2].letter, 'O');
});

test('several on at once: those ringed, the rest dimmed', () => {
  assert.deepEqual(cells(['whatsapp', 'twitter'], false).map(c => c.state), ['on', 'on', 'dim']);
  assert.match(cells(['whatsapp'], false)[0].label, /Tap again to turn it off$/);
});
