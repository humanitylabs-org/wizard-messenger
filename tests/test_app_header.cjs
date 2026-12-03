// wizard-os issue 1205 (on for everyone; Wizard's switch wizard/app-header is gone): under Wizard's one app header
// Messenger draws no title of its own and its header buttons are Search and ⋯. On whenever Messenger sits in Wizard's
// phone (a window or a home-screen icon); the desktop shell and a plain browser tab read as off. Browser proof: wizard-ux
// tests/qa-app-header.cjs with QA_MESSENGER=<this checkout>.
const test = require('node:test');
const assert = require('node:assert/strict');
const {appHeaderWanted, appHeaderTools} = require('../static/unified.js');

test('on in Wizard\'s phone, with no switch to read', () => {
  assert.equal(appHeaderWanted(true, 'phone', false), true);
  assert.equal(appHeaderWanted(true, undefined, false), true, 'a pinned home-screen page has no data-shell');
});

test('off on the desktop shell and in a plain browser tab', () => {
  assert.equal(appHeaderWanted(true, 'desktop', false), false);
  assert.equal(appHeaderWanted(true, 'phone', true), false, 'Messenger itself knows it is on the desktop');
  assert.equal(appHeaderWanted(false, undefined, false), false, 'a browser tab has no Wizard page around it');
});

test('the header gets two buttons, Search and ⋯, and ⋯ carries the reconnect dot', () => {
  assert.deepEqual(appHeaderTools(false).map(t => [t.id, t.icon, t.kind]), [['search', 'search', 'button'], ['more', 'more', 'button']]);
  assert.equal(appHeaderTools(false)[1].dot, undefined);
  assert.equal(appHeaderTools(true)[1].dot, true);
  for (const t of appHeaderTools(true)) assert.ok(t.label && t.text, 'each has a name and a fallback word for an older Wizard without the icon');
});
