// Issue 886: a Wizard-chat attachment the media server deleted (after 30 days) names what it was in its line.
// The browser half (drawn at once, a voice note turning into the line on Play) is tests/expired_media_browser.cjs.
const test = require('node:test');
const assert = require('node:assert/strict');
const {expiredLabel} = require('../static/unified.js');

test('each kind of deleted attachment says what it was', () => {
  assert.equal(expiredLabel({msgtype: 'm.image', media: {}}), '📷 No longer available');
  assert.equal(expiredLabel({msgtype: 'm.sticker', media: {}}), '📷 No longer available');
  assert.equal(expiredLabel({msgtype: 'm.video', media: {}}), '🎬 No longer available');
  assert.equal(expiredLabel({msgtype: 'm.audio', media: {}}), '🎤 No longer available');
  assert.equal(expiredLabel({msgtype: 'm.file', media: {voice: true}}), '🎤 No longer available');
  assert.equal(expiredLabel({msgtype: 'm.file', media: {filename: 'plan.pdf'}}), '📎 No longer available');
  assert.equal(expiredLabel(null), '📎 No longer available');
});
