// Issue 769 (switch file-previews): which file bubbles ask the box for a small preview.
const assert = require('node:assert/strict');
const {test} = require('node:test');
const {filePreview} = require('../static/unified.js');

const file = (media, extra = {}) => ({id: 'm1', msgtype: 'm.file', media, ...extra});

test('switch off: no file asks for a preview', () => {
  assert.equal(filePreview(file({mime: 'application/pdf', filename: 'a.pdf'}), false), false);
  assert.equal(filePreview(file({mime: 'image/png', thumb: true}), false), false);
});

test('PDFs (by type or name), image files and files with a bridge thumbnail get one', () => {
  assert.equal(filePreview(file({mime: 'application/pdf', filename: 'Invoice.pdf'}), true), true);
  assert.equal(filePreview(file({mime: 'application/octet-stream', filename: 'Contract.PDF'}), true), true);
  assert.equal(filePreview(file({mime: 'image/jpeg', filename: 'scan.jpg'}), true), true);
  assert.equal(filePreview(file({mime: 'application/zip', filename: 'x.zip', thumb: true}), true), true);
});

test('other files, unsent files and other message kinds keep the paperclip', () => {
  assert.equal(filePreview(file({mime: 'application/zip', filename: 'photos.zip'}), true), false);
  assert.equal(filePreview(file({mime: 'application/pdf'}, {pending: true}), true), false);
  assert.equal(filePreview(file({mime: 'application/pdf'}, {failed: true}), true), false);
  assert.equal(filePreview(file({mime: 'application/pdf'}, {deleted: true}), true), false);
  assert.equal(filePreview({id: 'm2', msgtype: 'm.image', media: {mime: 'image/png'}}, true), false);
  assert.equal(filePreview(file(null), true), false);
});
