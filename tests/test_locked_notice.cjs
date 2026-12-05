// Issue 637: LINE's "[Unable to decrypt LINE message.]" says LINE needs a sign-in (and offers it) only while the LINE
// account really needs one; otherwise it is a quiet locked placeholder.
const assert = require('node:assert/strict');
const test = require('node:test');
const {lockedNotice} = require('../static/unified.js');

const SIGNIN = {network: 'line', label: 'LINE', state: 'degraded', connection: 'signin'};

test('while LINE needs a sign-in the message says so and offers it', () => {
  assert.deepEqual(lockedNotice('line', [{network: 'whatsapp', state: 'connected'}, SIGNIN], 'LINE'),
    {text: '🔒 LINE needs you to sign in again', action: 'Sign in to LINE', signin: true});
});

test('connected again, reconnecting by itself, or not known yet: a quiet placeholder, no sign-in', () => {
  const quiet = {text: '🔒 LINE couldn’t unlock this message', hint: '(on LINE)', signin: false};
  for (const providers of [[{network: 'line', state: 'connected'}], [{network: 'line', state: 'degraded', connection: 'reconnecting'}], [], null]) {
    assert.deepEqual(lockedNotice('line', providers, 'LINE'), quiet);
  }
});
