// Issue 598 (reopened 4 Dec): an open chat draws a bounded window of its posts (threadWindow / threadShift).
const test = require('node:test');
const assert = require('node:assert/strict');
const {threadWindow, threadShift, THREAD_SHOWN} = require('../static/unified.js');

const keys = n => [...Array(n).keys()].map(i => 'm' + i);

test('a chat opens on its newest page, and a short chat is drawn whole', () => {
  assert.deepEqual(threadWindow(keys(400), {}), [340, 399]);
  assert.deepEqual(threadWindow(keys(20), {}), [0, 19]);
  assert.deepEqual(threadWindow([], {}), [0, -1]);
});

test('a pinned top keeps new arrivals drawn, but never more than max posts', () => {
  const k = keys(400);
  assert.deepEqual(threadWindow(k, {start: 'm300'}), [300, 399]);
  assert.deepEqual(threadWindow(k, {start: 'm100'}), [200, 399]);
  assert.equal(THREAD_SHOWN.max, 200);
});

test('scrolling up draws a page of older posts and lets the newest go past max', () => {
  const k = keys(400);
  let win = threadShift(k, [340, 399], 'up');
  assert.deepEqual(win, {start: 'm280', end: null});
  win = threadShift(k, threadWindow(k, win), 'up');
  assert.deepEqual(win, {start: 'm220', end: null});
  win = threadShift(k, threadWindow(k, win), 'up');
  assert.deepEqual(win, {start: 'm160', end: 'm359'});
  assert.deepEqual(threadWindow(k, win), [160, 359]);
  assert.deepEqual(threadShift(k, [10, 209], 'up'), {start: 'm0', end: 'm199'});
});

test('scrolling down draws newer posts again until the newest, letting the oldest go', () => {
  const k = keys(400);
  assert.deepEqual(threadShift(k, [100, 299], 'down'), {start: 'm160', end: 'm359'});
  assert.deepEqual(threadShift(k, [160, 359], 'down'), {start: 'm200', end: null});
});

test('a jump or the unread divider outside the window is drawn with the posts around it', () => {
  const k = keys(400);
  assert.deepEqual(threadWindow(k, {}, 'm20'), [10, 209]);
  assert.deepEqual(threadWindow(k, {}, 'm250'), [240, 399]); // 150 unread: every one drawn, the divider 10 below the top
  assert.deepEqual(threadWindow(k, {}, 'm100'), [90, 289]);
  assert.deepEqual(threadWindow(k, {whole: true}, 'm100'), [90, 399]); // the unread run is drawn whole
  assert.deepEqual(threadWindow(k, {start: 'm90', whole: true}), [90, 399]);
  assert.deepEqual(threadWindow(k, {}, 'm398'), [340, 399]);
  // A window grown past max around a post that must show: it keeps its top, the newest beyond max wait below.
  assert.deepEqual(threadWindow(k, {start: 'm100'}, 'm200'), [100, 299]);
  assert.deepEqual(threadWindow(k, {start: 'm0'}, 'm300'), [290, 399]);
  // Unknown keys (a message that left the store) fall back to the newest page.
  assert.deepEqual(threadWindow(k, {start: 'gone', end: 'gone'}, 'gone'), [340, 399]);
});
