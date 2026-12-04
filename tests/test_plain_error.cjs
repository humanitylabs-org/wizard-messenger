// Issue 624: no raw browser exception reaches the owner. A DOMException (createImageBitmap's "The source image could
// not be decoded.") reads as a plain sentence; Messenger's own errors keep their words.
const test = require('node:test'), assert = require('node:assert/strict');
const {plainError, UNDRAWN_PHOTO} = require('../static/unified.js');

test('a decode DOMException is a plain sentence', () => {
  const said = plainError(new DOMException('The source image could not be decoded.', 'InvalidStateError'));
  assert.equal(said, 'This photo can\u2019t be shown here.');
  assert.doesNotMatch(said, /decoded|InvalidState|DOMException/);
  assert.equal(plainError(new DOMException('x', 'EncodingError')), said);
});

test('other DOMExceptions are plain too, never their raw text', () => {
  for (const name of ['NotAllowedError', 'NotReadableError', 'AbortError', 'NotSupportedError', 'QuotaExceededError', 'SyntaxError']) {
    const said = plainError(new DOMException('Raw engine words ' + name, name));
    assert.ok(said && !said.includes('Raw engine words'), name + ': ' + said);
  }
});

test('Messenger and network errors keep their own words', () => {
  assert.equal(plainError(new Error('Photos up to 25 MB can be sent')), null);
  assert.equal(plainError(Object.assign(new Error('Restarting'), {code: 'server_restarting', name: 'AbortError'})), null);
  assert.equal(plainError(new TypeError('Failed to fetch')), null);
  assert.equal(plainError(null), null);
});

test('the undrawn-photo sentence says it goes as a file', () => {
  assert.match(UNDRAWN_PHOTO, /can\u2019t be shown here; it will be sent as a file/);
});
