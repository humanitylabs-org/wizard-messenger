const test = require('node:test');
const assert = require('node:assert/strict');
const {attachChoices, aimPicker} = require('../static/unified.js');
// Issue 285: + opens Camera (touch screens only), Photo or video, and File, each with its own picker settings,
// because one bare file input made an Android WebView jump straight to the photo gallery.

test('a chat offers photo or video, camera, and any file on a touch screen (issue 582: photos first, like Chats)', () => {
  assert.deepEqual(attachChoices(true).map(c => [c.id, c.label, c.accept, c.capture || '', c.multiple]), [
    ['photo', 'Photo or video', 'image/*,video/*', '', true],
    ['camera', 'Camera', 'image/*', 'environment', false],
    ['file', 'File', '*/*', '', true],
  ]);
});

test('no camera item without a touch screen', () => {
  assert.deepEqual(attachChoices(false).map(c => c.id), ['photo', 'file']);
});

test('files already on this Wizard come last, only while Wizard offers its picker (wizard-os issue 1856)', () => {
  assert.deepEqual(attachChoices(true, true).map(c => [c.id, c.label, c.from || '']), [
    ['photo', 'Photo or video', ''], ['camera', 'Camera', ''], ['file', 'File', ''],
    ['chats', 'From AI chats', 'chats'], ['wizard-files', 'From Wizard Files', 'files'],
  ]);
});

test('aimPicker sets the one input for the choice and clears a stale capture', () => {
  const attrs = {}, input = {clicks: 0, setAttribute: (k, v) => { attrs[k] = v; }, removeAttribute: k => { delete attrs[k]; }, click() { this.clicks++; }};
  const [photo, camera] = attachChoices(true);
  aimPicker(input, camera);
  assert.equal(input.accept, 'image/*'); assert.equal(input.multiple, false); assert.equal(attrs.capture, 'environment'); assert.equal(input.clicks, 1);
  aimPicker(input, photo);
  assert.equal(input.accept, 'image/*,video/*'); assert.equal(input.multiple, true); assert.equal('capture' in attrs, false); assert.equal(input.clicks, 2);
});
