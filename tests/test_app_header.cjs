// wizard-os issue 1205 (on for everyone; Wizard's switch wizard/app-header is gone): under Wizard's one app header
// Messenger draws no title of its own. On whenever Messenger sits in a Wizard page (a window or a home-screen icon);
// issue 711: phone and desktop alike (one UI at every size). A plain browser tab reads as off.
const test = require('node:test');
const assert = require('node:assert/strict');
const {appHeaderWanted} = require('../static/unified.js');

test('on in any Wizard page, with no switch, shell or width to read', () => {
  assert.equal(appHeaderWanted(true), true);
  assert.equal(appHeaderWanted.length, 1, 'issue 711: no shell or desktop argument');
});

test('off in a plain browser tab', () => {
  assert.equal(appHeaderWanted(false), false, 'a browser tab has no Wizard page around it');
});
