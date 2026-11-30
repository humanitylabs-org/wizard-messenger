// wizard-ux issue 2160: Messenger's twin header (no title of its own, AI chats' row) only while the Wizard around it has
// the switch wizard/twin-chats on (its html data-tweaks) AND Messenger sits in a Wizard window with its own bar, which
// then carries the title. Anything else reads as off. Browser proof: wizard-ux tests/qa-twin-chats.cjs.
const test = require('node:test');
const assert = require('node:assert/strict');
const {twinTweak} = require('../static/unified.js');

test('on only when the Wizard page lists the switch and Messenger is in a window with a bar', () => {
  assert.equal(twinTweak('wizard/twin-chats', true), true);
  assert.equal(twinTweak('wizard/ai-chats wizard/twin-chats wizard/matched-chats', true), true);
  assert.equal(twinTweak('  wizard/matched-chats\twizard/twin-chats ', true), true);
});

test('off without a window bar (a browser tab, a pinned page), for another switch or a look-alike id', () => {
  assert.equal(twinTweak('wizard/twin-chats', false), false, 'no window bar to carry the title');
  assert.equal(twinTweak('wizard/twin-chats', undefined), false);
  for (const t of [undefined, null, '', 'wizard/ai-chats wizard/matched-chats', 'wizard/twin-chats-old', 'x-wizard/twin-chats', 'wizard/twin']) assert.equal(twinTweak(t, true), false, String(t));
});
