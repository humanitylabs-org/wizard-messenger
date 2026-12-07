// Issue 689: inside Wizard's phone shell Messenger's frame ends above the phone bar, so the screen's safe area never
// reaches it; frameGap() is how far the frame's bottom sits above the screen's bottom (0 on its own or when unreadable).
const {test} = require('node:test'), assert = require('node:assert/strict');
const {frameGap} = require('../static/unified.js');

const framed = (bottom, topHeight) => { const top = {innerHeight: topHeight}; return {top, frameElement: {getBoundingClientRect: () => ({bottom})}}; };

test('a frame that ends above the phone bar is that far from the screen bottom', () => {
  assert.equal(frameGap(framed(742, 852)), 110);
  assert.equal(frameGap(framed(741.6, 852)), 110, 'rounded to whole pixels');
});

test('a frame down to the screen bottom (or past it) leaves the whole inset to Messenger', () => {
  assert.equal(frameGap(framed(852, 852)), 0);
  assert.equal(frameGap(framed(900, 852)), 0);
});

test('Messenger on its own, or framed by another origin, keeps the inset as before', () => {
  const own = {frameElement: null}; own.top = own;
  assert.equal(frameGap(own), 0);
  assert.equal(frameGap({get frameElement() { throw new Error('cross-origin'); }, top: {}}), 0);
});
