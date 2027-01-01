const test = require('node:test');
const assert = require('node:assert/strict');
const {listCheck} = require('../static/unified.js');
// Issue 978 (switch list-checks): the check beside a chat list row's time, for the message its preview shows.

const row = (last, a = {}, b = {}) => ({id: 'p1', peer_read_ts: Math.max(a.peer_read_ts || 0, b.peer_read_ts || 0),
  identities: [{id: 1, network: 'whatsapp', ...a}, {id: 2, network: 'signal', ...b}],
  last: {text: 'hi', outgoing: true, identity_id: 1, timestamp: 300, ...last}});

test('one check once sent, two once its own account was read up to it', () => {
  assert.equal(listCheck(row({}), false), 'sent');
  assert.equal(listCheck(row({}, {peer_read_ts: 299}), false), 'sent', 'they read an earlier message only');
  assert.equal(listCheck(row({}, {peer_read_ts: 300}), false), 'read');
});

test('another account of a merged chat never counts', () => {
  assert.equal(listCheck(row({}, {}, {peer_read_ts: 900, peer_delivered_ts: 900}), true), 'sent');
  assert.equal(listCheck(row({identity_id: 9}, {peer_read_ts: 900}), true), '', 'an account the row does not carry');
  assert.equal(listCheck(row({identity_id: undefined}, {peer_read_ts: 900}), true), '', 'a row from an older box');
  // app.js's own rows for Wizard chats: no account id, and no word on whether the line is still queued.
  const native = {id: 'private:g1', native: true, identities: [{network: 'private', kind: 'person'}], last: {text: 'hi', outgoing: true, timestamp: 300}};
  assert.equal(listCheck(native, true), '', 'a Wizard chat\'s own row');
});

test('delivered only with its switch on, and read wins', () => {
  assert.equal(listCheck(row({}, {peer_delivered_ts: 300}), false), 'sent');
  assert.equal(listCheck(row({}, {peer_delivered_ts: 300}), true), 'delivered');
  assert.equal(listCheck(row({}, {peer_delivered_ts: 300, peer_read_ts: 300}), true), 'read');
});

test('none for an incoming, pending or failed line, or an empty chat', () => {
  const read = {peer_read_ts: 900};
  assert.equal(listCheck(row({outgoing: false}, read), true), '');
  assert.equal(listCheck(row({sending: true}, read), true), '');
  assert.equal(listCheck(row({failed: 'no'}, read), true), '');
  assert.equal(listCheck({identities: []}, true), '');
  assert.equal(listCheck(null, true), '');
});
