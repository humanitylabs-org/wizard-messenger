// wizard-ux issue 2088: Messenger takes Chats' look only while the Wizard around it has the switch
// wizard/matched-chats on (its html data-tweaks). Anything else reads as off.
const test = require('node:test');
const assert = require('node:assert/strict');
const {matchedTweak} = require('../static/unified.js');

test('the switch is on only when the Wizard page lists it', () => {
  assert.equal(matchedTweak('wizard/matched-chats'), true);
  assert.equal(matchedTweak('wizard/tg-sizing wizard/matched-chats wizard/top-tabs'), true);
  assert.equal(matchedTweak('  wizard/top-tabs\twizard/matched-chats '), true);
});

test('off for an empty list, another switch or a look-alike id', () => {
  for (const t of [undefined, null, '', 'wizard/tg-sizing wizard/top-tabs', 'wizard/matched-chats-old', 'x-wizard/matched-chats', 'wizard/matched']) assert.equal(matchedTweak(t), false, String(t));
});
