const test = require('node:test');
const assert = require('node:assert/strict');
const {firstFrameWanted, plainAfterStart, plainMediaLabel, PLAIN_MS} = require('../static/unified.js');
// Issue 598: opening a LINE chat restarted the Android phone app. LINE videos carry no thumbnail, so the phone app no
// longer decodes a first frame for them, and a chat that was open when the page went down reopens with plain
// placeholders for its media.
const APP = 'Mozilla/5.0 (Linux; Android 15; SM-S938B; wv) Chrome/131.0.0.0 Mobile Safari/537.36 WizardOS-Android/0.10.101';

test('first frame: drawn in browsers and for videos with a thumbnail, never for thumbless ones in the phone app', () => {
  assert.equal(firstFrameWanted(APP, ''), false);
  assert.equal(firstFrameWanted(APP, undefined), false);
  assert.equal(firstFrameWanted(APP, 'mxc://thumb'), true, 'a thumbnail is a picture, not a decode');
  assert.equal(firstFrameWanted('Mozilla/5.0 (Linux; Android 15) Chrome/131 Mobile Safari/537.36', ''), true, 'a phone browser keeps issue 443');
  assert.equal(firstFrameWanted('', ''), true);
});

test('a chat open when the page went down turns plain for a week; others and ended ones are dropped', () => {
  const now = 1_800_000_000_000;
  assert.deepEqual(plainAfterStart({id: '!line', at: now - 5000}, null, now), {'!line': now + PLAIN_MS});
  assert.deepEqual(plainAfterStart(null, {'!old': now - 1, '!kept': now + 10}, now), {'!kept': now + 10});
  assert.deepEqual(plainAfterStart({id: '!stale', at: now - PLAIN_MS - 1}, {}, now), {}, 'a mark from long ago is no evidence');
  for (const bad of [{id: ''}, {id: 5, at: now}, {at: now}, 'x', 7]) assert.deepEqual(plainAfterStart(bad, 'junk', now), {});
  assert.deepEqual(plainAfterStart(null, {'!x': 'soon'}, now), {}, 'a bad saved entry is dropped');
});

test('placeholders say what they hold', () => {
  assert.equal(plainMediaLabel({msgtype: 'm.image'}), '📷 Photo');
  assert.equal(plainMediaLabel({msgtype: 'm.video'}), '🎬 Video');
  assert.equal(plainMediaLabel({msgtype: 'm.video', media: {gif: true}}), 'GIF');
  assert.equal(plainMediaLabel({msgtype: 'm.sticker'}), 'Sticker');
  assert.equal(plainMediaLabel({msgtype: 'm.video', media: {sticker: true}}), 'Sticker');
  assert.equal(plainMediaLabel(null), '📷 Photo');
});
