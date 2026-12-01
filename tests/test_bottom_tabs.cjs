const test = require('node:test');
const assert = require('node:assert/strict');
const {bottomTabsWanted} = require('../static/unified.js');
// Issue 528: the All / Unread / Medium / Low tabs sit at the bottom on a phone while Messenger's own switch
// (bottom-tabs) or Wizard's AI chats half (wizard/phone-bottom-tabs, wizard-ux issue 2220) is on. Phone width only,
// never in the desktop shell, and nothing changes with both off.

test('on with the box switch or Wizard\'s own switch, at phone width', () => {
  assert.equal(bottomTabsWanted(true, '', false, 412), true);
  assert.equal(bottomTabsWanted(false, 'wizard/phone-chat-bar wizard/phone-bottom-tabs', false, 360), true);
  assert.equal(bottomTabsWanted(true, 'wizard/phone-bottom-tabs', false, 280), true);
});

test('off: both switches off, another shell switch only, or a near-miss id', () => {
  assert.equal(bottomTabsWanted(false, '', false, 412), false);
  assert.equal(bottomTabsWanted(false, 'wizard/phone-chat-bar wizard/twin-chats', false, 412), false);
  assert.equal(bottomTabsWanted(false, 'wizard/phone-bottom-tabs-x', false, 412), false);
  assert.equal(bottomTabsWanted('yes', undefined, false, 412), false, 'only a real true from the box counts');
});

test('phone only: the desktop shell, a wide window or an unmeasured one stay as they are', () => {
  assert.equal(bottomTabsWanted(true, 'wizard/phone-bottom-tabs', true, 412), false);
  assert.equal(bottomTabsWanted(true, '', false, 600), false);
  assert.equal(bottomTabsWanted(true, '', false, 1280), false);
  assert.equal(bottomTabsWanted(true, '', false, 0), false);
  assert.equal(bottomTabsWanted(true, '', false, 599), true);
});
