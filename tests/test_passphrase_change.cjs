// Wizard-os issue 1680 (switch change-passphrase): Settings › Passphrase lock › Change passphrase checks the form
// before anything is sent: the current passphrase, a new one of 16+ characters typed twice, and not the same one.
const assert = require('node:assert/strict');
const test = require('node:test');
const {passphraseChangeProblem} = require('../static/unified.js');

const OLD = 'correct horse battery staple', NEW = 'a brand new passphrase for messages';

test('a filled-in form can be sent', () => {
  assert.equal(passphraseChangeProblem(OLD, NEW, NEW), '');
});

test('each problem says what to fix', () => {
  assert.equal(passphraseChangeProblem('', NEW, NEW), 'Type your current passphrase.');
  assert.equal(passphraseChangeProblem(OLD, 'too short', 'too short'), 'The new passphrase needs at least 16 characters.');
  assert.equal(passphraseChangeProblem(OLD, NEW, NEW + '!'), "The new passphrases don't match.");
  assert.equal(passphraseChangeProblem(OLD, OLD, OLD), 'That is your current passphrase. Choose a new one.');
});

test('characters are counted as people see them, not as code units', () => {
  assert.equal(passphraseChangeProblem(OLD, '🔑'.repeat(15), '🔑'.repeat(15)), 'The new passphrase needs at least 16 characters.');
  assert.equal(passphraseChangeProblem(OLD, '🔑'.repeat(16), '🔑'.repeat(16)), '');
});
