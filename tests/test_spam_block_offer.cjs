// Issue 511 (switch spam-block): what a one-to-one chat's menu offers to block it, per network (the box's
// spam_block.offer is the same rule).
const test = require('node:test');
const assert = require('node:assert');
const {blockOffer} = require('../static/unified.js');

test('Telegram and Signal report spam and block', () => {
  assert.deepStrictEqual(blockOffer(['telegram']), {label: 'Report spam & block', report: true});
  assert.deepStrictEqual(blockOffer(['signal']), {label: 'Report spam & block', report: true});
});

test('WhatsApp, Instagram and Facebook only block', () => {
  for (const n of ['whatsapp', 'instagram', 'facebook']) assert.deepStrictEqual(blockOffer([n]), {label: 'Block & delete', report: false});
  assert.deepStrictEqual(blockOffer(['telegram', 'whatsapp']), {label: 'Block & delete', report: false});
});

test('nothing where a bridge cannot block', () => {
  for (const n of [[], null, ['line'], ['telegram', 'line'], ['private'], ['slack'], ['toString'], ['constructor']]) assert.strictEqual(blockOffer(n), null);
});
