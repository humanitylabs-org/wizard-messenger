const test = require('node:test');
const assert = require('node:assert/strict');
const {accountTrouble, accountsTroubleText} = require('../static/unified.js');
// Issue 562: an account that isn't working says what it really is, from the bridge's own state.

test('each bridge state has its own words', () => {
  assert.equal(accountTrouble({connection: 'signin'}), 'needs sign-in');
  assert.equal(accountTrouble({connection: 'reconnecting'}), 'is reconnecting');
  assert.equal(accountTrouble({connection: 'not_receiving'}), 'isn’t receiving messages');
  assert.equal(accountTrouble({connection: 'not_receiving'}, true), 'not receiving');
  assert.equal(accountTrouble({connection: 'reconnecting'}, true), 'reconnecting');
});

test('a box without the state (or a refused account) keeps Needs reconnecting', () => {
  assert.equal(accountTrouble({state: 'degraded'}), 'needs reconnecting');
  assert.equal(accountTrouble(null), 'needs reconnecting');
});

test('several accounts are each named with their own trouble', () => {
  assert.equal(accountsTroubleText([{label: 'Slack', connection: 'not_receiving'}, {label: 'Instagram DMs'}]),
    'Slack isn’t receiving messages, Instagram DMs needs reconnecting');
  assert.equal(accountsTroubleText([]), '');
});
