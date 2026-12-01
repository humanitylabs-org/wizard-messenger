// wizard-os issue 1205: under Wizard's one app header (its switch wizard/app-header, read from the page around
// Messenger) Messenger draws no title of its own and its header buttons are Search and ⋯. On only on Wizard's phone:
// the desktop shell, a browser tab, another switch or a look-alike id read as off. Browser proof: wizard-ux
// tests/qa-app-header.cjs with QA_MESSENGER=<this checkout>.
const test = require('node:test');
const assert = require('node:assert/strict');
const {appHeaderTweak, appHeaderTools} = require('../static/unified.js');

test('on when the phone Wizard around Messenger lists the switch', () => {
  assert.equal(appHeaderTweak('wizard/app-header', 'phone', false), true);
  assert.equal(appHeaderTweak('wizard/unified-inbox wizard/app-header wizard/phone-chat-bar', 'phone', false), true);
  assert.equal(appHeaderTweak('  wizard/twin-chats\twizard/app-header ', undefined, false), true, 'a pinned home-screen page has no data-shell');
});

test('off on the desktop shell, for another switch or a look-alike id', () => {
  assert.equal(appHeaderTweak('wizard/app-header', 'desktop', false), false);
  assert.equal(appHeaderTweak('wizard/app-header', 'phone', true), false, 'Messenger itself knows it is on the desktop');
  for (const t of [undefined, null, '', 'wizard/twin-chats', 'wizard/app-header-old', 'x-wizard/app-header', 'wizard/app']) assert.equal(appHeaderTweak(t, 'phone', false), false, String(t));
});

test('the header gets two buttons, Search and ⋯, and ⋯ carries the reconnect dot', () => {
  assert.deepEqual(appHeaderTools(false).map(t => [t.id, t.icon, t.kind]), [['search', 'search', 'button'], ['more', 'more', 'button']]);
  assert.equal(appHeaderTools(false)[1].dot, undefined);
  assert.equal(appHeaderTools(true)[1].dot, true);
  for (const t of appHeaderTools(true)) assert.ok(t.label && t.text, 'each has a name and a fallback word for an older Wizard without the icon');
});
