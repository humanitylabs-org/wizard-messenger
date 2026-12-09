const test = require('node:test');
const assert = require('node:assert/strict');
const {fileOpen, fileItem, hostViewer} = require('../static/unified.js');
// Issue 713: a tapped file opens in Wizard's viewer (Markdown rendered, text, PDF inline, file card) when Wizard's
// viewer takes files (WizardApp.media.files === true); otherwise it downloads exactly as before.
const notes = fileItem('notes.md', 'text/markdown', 120, 'api/unified/media/%24md', 'api/unified/media/%24md?save=notes.md');
const spy = () => { const seen = []; const fn = item => seen.push(item); fn.seen = seen; return fn; };

test('the viewer item is a file with its name, type, size and the save address for Download', () => {
  assert.deepEqual(notes, {url: 'api/unified/media/%24md', kind: 'file', name: 'notes.md', mime: 'text/markdown', bytes: 120, download: 'api/unified/media/%24md?save=notes.md'});
  assert.deepEqual(fileItem('a.zip', '', 0, 'blob:x'), {url: 'blob:x', kind: 'file', name: 'a.zip'}, 'unknown type and size are left out');
});

test('Wizard shows files: the file opens in its viewer, no download', () => {
  const calls = [], save = spy();
  const media = {files: true, view: (list, at) => { calls.push([list, at]); return true; }};
  assert.equal(fileOpen(media, notes, save), 'wizard');
  assert.deepEqual(calls, [[[notes], 0]]);
  assert.deepEqual(save.seen, []);
});

test('an older Wizard (no media.files), no Wizard, or a viewer that says no: the tap downloads as before', () => {
  for (const media of [{view: () => true}, {files: false, view: () => true}, null, undefined, {files: true, view: () => false}, {files: true, view: () => { throw new Error('gone'); }}]) {
    const calls = [], save = spy();
    if (media?.view && !media.files) { const v = media.view; media.view = (...a) => { calls.push(a); return v(...a); }; }
    assert.equal(fileOpen(media, notes, save), 'messenger');
    assert.equal(save.seen.length, 1, 'downloaded once');
    assert.deepEqual(calls, [], 'an older shell is never handed a file it would show as a photo');
  }
});

test('on its own (not framed, no Wizard host) there is no viewer: it downloads', () => {
  const save = spy();
  assert.equal(fileOpen(hostViewer({media: {files: true, view: () => true}}, false), notes, save), 'messenger');
  assert.equal(save.seen.length, 1);
  assert.equal(fileOpen(hostViewer({media: {files: true, view: () => true}}, true), notes, spy()), 'wizard');
});
