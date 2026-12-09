const test = require('node:test');
const assert = require('node:assert/strict');
const {peerRead, mergePeerRead} = require('../static/unified.js');
// Issue 715: my sent messages never showed ✓✓ once read. The opened chat carried no read mark, so only a live update
// with the chat already open could show it; after the app opened again every line went back to ✓.

const mine = (identity_id, timestamp) => ({id: '$' + timestamp, outgoing: true, identity_id, timestamp});
const person = () => ({id: 'p1', peer_read_ts: 300, identities: [{id: 1, network: 'whatsapp', peer_read_ts: 300}, {id: 2, network: 'telegram', peer_read_ts: 0}]});

test('a line is read once its own account was read up to it', () => {
  const p = person();
  assert.equal(peerRead(p, mine(1, 200)), true);
  assert.equal(peerRead(p, mine(1, 300)), true);
  assert.equal(peerRead(p, mine(1, 301)), false);
});

test('a merged chat never borrows another network\'s read', () => {
  assert.equal(peerRead(person(), mine(2, 100)), false, 'Telegram was not read, WhatsApp was');
});

test('incoming lines and unknown marks are never read ticks', () => {
  assert.equal(peerRead(person(), {...mine(1, 100), outgoing: false}), false);
  assert.equal(peerRead({display_name: 'x'}, mine(9, 100)), false, 'a thread with no mark at all');
  assert.equal(peerRead({peer_read_ts: 150, identities: []}, mine(9, 100)), true, 'the chat-wide mark when the account is unknown');
});

test('a live list row moves the open thread\'s marks forward, never back', () => {
  const p = person();
  mergePeerRead(p, {peer_read_ts: 500, identities: [{id: 1, peer_read_ts: 200}, {id: 2, peer_read_ts: 500}]});
  assert.equal(p.peer_read_ts, 500);
  assert.deepEqual(p.identities.map(i => i.peer_read_ts), [300, 500]);
  assert.equal(peerRead(p, mine(2, 400)), true);
});
