const test = require('node:test');
const assert = require('node:assert/strict');
const {peerDelivered, mergePeerRead} = require('../static/unified.js');
// Issue 721 (switch delivered-ticks): a sent line shows ✓✓ (faded) once it reached the contact's phone, from the
// account's own peer_delivered_ts, which the bridge's delivered_to_users answer moves on the box.

const mine = (identity_id, timestamp) => ({id: '$' + timestamp, outgoing: true, identity_id, timestamp});
const person = () => ({id: 'p1', identities: [{id: 1, network: 'whatsapp', peer_delivered_ts: 300}, {id: 2, network: 'telegram', peer_delivered_ts: 0}]});

test('a line is delivered once its own account was delivered up to it', () => {
  const p = person();
  assert.equal(peerDelivered(p, mine(1, 200)), true);
  assert.equal(peerDelivered(p, mine(1, 300)), true);
  assert.equal(peerDelivered(p, mine(1, 301)), false);
});

test('never another network\'s mark, never an incoming line, never a box without the mark', () => {
  assert.equal(peerDelivered(person(), mine(2, 100)), false, 'Telegram reports no delivery');
  assert.equal(peerDelivered(person(), {...mine(1, 100), outgoing: false}), false);
  assert.equal(peerDelivered({identities: [{id: 1}]}, mine(1, 100)), false, 'an older box sends no mark');
  assert.equal(peerDelivered({display_name: 'x'}, mine(9, 100)), false);
});

test('a live list row moves the open thread\'s delivered marks forward, never back', () => {
  const p = person();
  mergePeerRead(p, {identities: [{id: 1, peer_delivered_ts: 200}, {id: 2, peer_delivered_ts: 500}]});
  assert.deepEqual(p.identities.map(i => i.peer_delivered_ts), [300, 500]);
  assert.equal(peerDelivered(p, mine(2, 400)), true);
});
