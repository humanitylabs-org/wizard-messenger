const test = require('node:test');
const assert = require('node:assert/strict');
const {networkDownText, identityNetwork} = require('../static/unified.js');
// Issue 544: when a network stops working for the owner's account, that network's open chats show a bar.

const providers = [
  {network: 'instagram', label: 'Instagram DMs', state: 'degraded'},
  {network: 'telegram', label: 'Telegram', state: 'connected'},
  {network: 'facebook', label: 'Facebook Messenger', state: 'degraded'},
];
const name = n => ({instagram: 'Instagram', facebook: 'Facebook', telegram: 'Telegram'})[n];

test('a chat on a refused network says it in plain words', () => {
  assert.deepEqual(networkDownText(['instagram'], providers, name), {text: 'Instagram isn’t working right now, messages won’t be delivered', quiet: false});
  assert.deepEqual(networkDownText(['instagram'], providers, name, 'instagram'), {text: 'Instagram isn’t working right now, messages won’t be delivered', quiet: false});
});

test('a chat on a working network has no bar', () => {
  const none = {text: '', quiet: false};
  assert.deepEqual(networkDownText(['telegram'], providers, name, 'telegram'), none);
  assert.deepEqual(networkDownText(['instagram'], null, name), none);
  assert.deepEqual(networkDownText([], providers, name), none);
});

test('a merged chat with no known reply network names every network that stopped', () => {
  assert.deepEqual(networkDownText(['instagram', 'telegram', 'facebook'], providers, name), {text: 'Instagram and Facebook aren’t working right now, messages won’t be delivered', quiet: false});
});

// Issue 945: only the network the reply goes out on is a warning.
test('a merged chat replying on a working network gets a quiet line, not the warning', () => {
  assert.deepEqual(networkDownText(['telegram', 'instagram'], providers, name, 'telegram'), {text: 'Instagram isn’t working right now · replies go by Telegram', quiet: true});
  assert.deepEqual(networkDownText(['instagram', 'telegram', 'facebook'], providers, name, 'telegram'), {text: 'Instagram and Facebook aren’t working right now · replies go by Telegram', quiet: true});
});

test('a merged chat replying on the broken network warns about that network only', () => {
  assert.deepEqual(networkDownText(['telegram', 'instagram'], providers, name, 'instagram'), {text: 'Instagram isn’t working right now, messages won’t be delivered', quiet: false});
  assert.deepEqual(networkDownText(['instagram', 'telegram', 'facebook'], providers, name, 'facebook'), {text: 'Facebook isn’t working right now, messages won’t be delivered', quiet: false});
});

test('the reply network is the network of the identity the composer shows', () => {
  const rob = {identities: [{id: 'i-ig', network: 'instagram'}, {id: 'i-tg', network: 'telegram'}]};
  assert.equal(identityNetwork(rob, 'i-tg'), 'telegram');
  assert.equal(identityNetwork(rob, 'i-ig'), 'instagram');
  assert.equal(identityNetwork(rob, 'gone'), '');
  assert.equal(identityNetwork({}, 'i-tg'), '');
  assert.equal(identityNetwork(null, ''), '');
});
