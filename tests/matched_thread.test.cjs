// wizard-ux issue 2088: Chats and Messenger as a matched pair is on for everyone (9 Dec 2026). Messenger's thread
// wears Chats' thread for every owner: skin-coloured bubbles, TG sizes, the 53 px header with 36 px actions.
const {test} = require('node:test'), assert = require('node:assert/strict');
const css = require('node:fs').readFileSync(require('node:path').join(__dirname, '../static/unified.css'), 'utf8');
const block = css.slice(css.indexOf('---- Chats and Messenger as a matched pair'));

test('the pair is not behind a switch any more: nothing reads wizard/matched-chats', () => {
  assert.ok(block.length < css.length, 'the matched thread block is in unified.css');
  assert.doesNotMatch(css, /data-matched-chats/);
  assert.doesNotMatch(require('node:fs').readFileSync(require('node:path').join(__dirname, '../static/unified.js'), 'utf8'), /matched-chats/);
});

test('own bubbles follow the skin (accent into the canvas), theirs are the raised surface, never the fixed blue', () => {
  assert.match(block, /html:root \{ --bubble-out: color-mix\(in srgb, var\(--accent\) 40%, var\(--wz-base, var\(--bg\)\)\);[^}]*--bubble-in: var\(--wz-surface-raised, var\(--raised\)\);/);
  assert.match(block, /html:root\[data-color-scheme=light\] \{ --bubble-out: color-mix\(in srgb, var\(--accent\) 22%/);
  assert.doesNotMatch(block, /#2c6bed/i);
});

test('Chats\' TG sizes: 15.5 px text, 15 px corners, a 4 px tail corner; stickers, albums and bare media keep their own box', () => {
  assert.match(block, /\.u-row \.u-message p \{ font-size: \.96875rem;/);
  assert.match(block, /\.u-row \.u-message:not\(\.sticker-only\):not\(#_\) \{ border-radius: \.9375rem; \}/);
  assert.match(block, /\.u-row\.outgoing \.u-message:not\(#_\) \{[^}]*border-bottom-right-radius: \.25rem;/);
  assert.match(block, /\.u-row\.incoming \.u-message:not\(#_\) \{[^}]*border-bottom-left-radius: \.25rem;/);
  assert.match(block, /\.u-row \.u-message:not\(\.has-album, \.bare, \.sticker-only\):not\(#_\) \{ padding:/);
});

test('the thread header: 53 px, its actions 36 px buttons at the top right', () => {
  assert.match(block, /\.u-thread-head:not\(#_\) \{ height: calc\(3\.3125rem \+ env\(safe-area-inset-top, 0px\)\);/, 'the notch inset sits on top of the 53 px');
  assert.match(block, /\.u-thread-head \.u-who \{ margin-right: auto; \}/);
  assert.match(block, /\.u-thread-head > \.icon-button:not\(#_\) \{ width: 2\.25rem; height: 2\.25rem;/);
});
