// Issue 769: which file bubbles show a small preview.
const assert = require('node:assert/strict');
const {test} = require('node:test');
const {filePreview} = require('../static/unified.js');

const file = (media, extra = {}) => ({id: 'm1', msgtype: 'm.file', media, ...extra});

test('PDFs (by type or name), image files and files with a bridge thumbnail get one', () => {
  assert.equal(filePreview(file({mime: 'application/pdf', filename: 'Invoice.pdf'})), true);
  assert.equal(filePreview(file({mime: 'application/octet-stream', filename: 'Contract.PDF'})), true);
  assert.equal(filePreview(file({mime: 'image/jpeg', filename: 'scan.jpg'})), true);
  assert.equal(filePreview(file({mime: 'application/zip', filename: 'x.zip', thumb: true})), true);
});

test('other files, unsent files and other message kinds keep the paperclip', () => {
  assert.equal(filePreview(file({mime: 'application/zip', filename: 'photos.zip'})), false);
  assert.equal(filePreview(file({mime: 'application/pdf'}, {pending: true})), false);
  assert.equal(filePreview(file({mime: 'application/pdf'}, {failed: true})), false);
  assert.equal(filePreview(file({mime: 'application/pdf'}, {deleted: true})), false);
  assert.equal(filePreview({id: 'm2', msgtype: 'm.image', media: {mime: 'image/png'}}), false);
  assert.equal(filePreview(file(null)), false);
});
