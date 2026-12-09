const test = require('node:test');
const assert = require('node:assert/strict');
const {bottomTabsWanted} = require('../static/unified.js');
// Issue 528: the All / Unread / Medium / Low tabs sit at the bottom on a phone while Messenger's own switch
// (bottom-tabs) or Wizard's AI chats half (wizard/phone-bottom-tabs, wizard-ux issue 2220) is on. Issue 711: one list
// UI at every size, so neither the width nor the desktop shell decides it; nothing changes with both off.

test('on with the box switch or Wizard\'s own switch, at phone width', () => {
  assert.equal(bottomTabsWanted(true, ''), true);
  assert.equal(bottomTabsWanted(false, 'wizard/phone-chat-bar wizard/phone-bottom-tabs'), true);
  assert.equal(bottomTabsWanted(true, 'wizard/phone-bottom-tabs'), true);
});

test('off: both switches off, another shell switch only, or a near-miss id', () => {
  assert.equal(bottomTabsWanted(false, ''), false);
  assert.equal(bottomTabsWanted(false, 'wizard/phone-chat-bar wizard/twin-chats'), false);
  assert.equal(bottomTabsWanted(false, 'wizard/phone-bottom-tabs-x'), false);
  assert.equal(bottomTabsWanted('yes', undefined), false, 'only a real true from the box counts');
});

test('issue 711: the same answer at every width and in the desktop shell (no width or shell argument)', () => {
  assert.equal(bottomTabsWanted.length, 2);
  assert.equal(bottomTabsWanted(true, 'wizard/phone-bottom-tabs'), true);
});
