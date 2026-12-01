const test = require('node:test');
const assert = require('node:assert/strict');
const {networkDownText} = require('../static/unified.js');
// Issue 544 (switch network-warnings): the bar in an open chat whose network stopped working for the account.

const providers = [
  {network: 'instagram', label: 'Instagram DMs', state: 'degraded'},
  {network: 'telegram', label: 'Telegram', state: 'connected'},
  {network: 'facebook', label: 'Facebook Messenger', state: 'degraded'},
];
const name = n => ({instagram: 'Instagram', facebook: 'Facebook', telegram: 'Telegram'})[n];

test('a chat on a refused network says it in plain words', () => {
  assert.equal(networkDownText(['instagram'], providers, name), 'Instagram isn’t working right now, messages won’t be delivered');
});

test('a chat on a working network has no bar', () => {
  assert.equal(networkDownText(['telegram'], providers, name), '');
  assert.equal(networkDownText(['instagram'], null, name), '');
  assert.equal(networkDownText([], providers, name), '');
});

test('a merged chat names every network that stopped', () => {
  assert.equal(networkDownText(['instagram', 'telegram', 'facebook'], providers, name), 'Instagram and Facebook aren’t working right now, messages won’t be delivered');
});
