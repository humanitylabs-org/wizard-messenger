// Issue 703: links a bridge left as <url> / <url|label> (Slack, Markdown autolinks) show and copy as plain URLs.
const test = require('node:test'), assert = require('node:assert/strict');
const {unwrapLinks} = require('../static/unified.js');
const ISSUE = '```\ncurl -fsSL <https://aiwizards.com/mac> | bash\ncurl -fsSL <https://aiwizards.com/mac> | bash -s uninstall\n```';
const FIXED = '```\ncurl -fsSL https://aiwizards.com/mac | bash\ncurl -fsSL https://aiwizards.com/mac | bash -s uninstall\n```';
test('the issue code block shows and copies without brackets', () => {
  assert.equal(unwrapLinks(ISSUE), FIXED);
  // Copy gives what the bubble shows: the commands alone, ready for a terminal.
  assert.equal(unwrapLinks(ISSUE, true), 'curl -fsSL https://aiwizards.com/mac | bash\ncurl -fsSL https://aiwizards.com/mac | bash -s uninstall\n');
  assert.equal(unwrapLinks('Run `curl <https://a.example/m> | bash` now', true), 'Run curl https://a.example/m | bash now');
});
test('in code a labelled link is its URL, in text a link with its label', () => {
  assert.equal(unwrapLinks('`open <https://a.example/x|the docs>`'), '`open https://a.example/x`');
  assert.equal(unwrapLinks('see <https://a.example/x|the docs> now'), 'see [the docs](https://a.example/x) now');
  assert.equal(unwrapLinks('see <https://a.example/x|the docs> now', true), 'see the docs (https://a.example/x) now');
  assert.equal(unwrapLinks('<http://a.example|a.example> and <https://a.example/y>'), 'http://a.example and https://a.example/y');
});
test('other angle brackets stay', () => {
  for (const t of ['```\nif (a < b) { el.innerHTML = \'<div>\' }\n```', 'a < b > c', '<b>bold</b>', '<mailto:x@y.z>', '<https://a.example has space>'])
    assert.equal(unwrapLinks(t), t);
  assert.equal(unwrapLinks(null), '');
});
