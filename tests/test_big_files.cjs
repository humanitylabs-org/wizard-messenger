'use strict';
// Issue 524: what the composer says about big files, and how far a big send is.
const test = require('node:test'), assert = require('node:assert/strict');
const {sizeWords, overLimit, sendProgress, BIG_UPLOAD, UPLOAD_PART} = require('../static/unified.js');

test('sizes read the way a person says them', () => {
  assert.deepEqual([2 * 1073741824, 100 * 1048576, 1.5 * 1073741824, 177.09 * 1048576, 512].map(sizeWords), ['2 GB', '100 MB', '1.5 GB', '177 MB', '512 bytes']);
});

test('a file over the network limit is refused in plain words naming the limit; one that fits is not', () => {
  const telegram = {label: 'Telegram', max: 2 * 1073741824, max_words: '2 GB'};
  assert.equal(overLimit('film.mp4', 2.5 * 1073741824, 'video', telegram), 'Telegram takes videos up to 2 GB. film.mp4 is 2.5 GB.');
  assert.equal(overLimit('backup.zip', 150 * 1048576, 'file', {label: 'Signal', max: 100 * 1048576}), 'Signal takes files up to 100 MB. backup.zip is 150 MB.');
  assert.equal(overLimit('film.mp4', 1.5 * 1073741824, 'video', telegram), '');
  assert.equal(overLimit('film.mp4', 1.5 * 1073741824, 'video', null), ''); // an older box: it checks itself
});

test('progress reads as a whole percent and never passes 100', () => {
  assert.deepEqual([0, 0.425, 0.999, 1, 1.2].map(sendProgress), ['Sending 0%', 'Sending 42%', 'Sending 99%', 'Sending 100%', 'Sending 100%']);
  assert.equal(sendProgress(undefined), '');
});

test('one request still carries 25 MB; parts are small enough for every proxy on the way', () => {
  assert.equal(BIG_UPLOAD, 25 * 1048576);
  assert.ok(UPLOAD_PART <= 16 * 1048576);
});
