'use strict';
// Shared photos from another Wizard app are staged in a chat's photo tray and never sent.
// Runs the real receiveShare / stageFiles / newChat source against synthetic stand-ins (no browser, no account).
const test = require('node:test'), assert = require('node:assert/strict');
const fs = require('node:fs'), vm = require('node:vm');
const source = fs.readFileSync(require.resolve('../static/unified.js'), 'utf8');

function slice(from, to) {
  const a = source.indexOf(from), b = source.indexOf(to, a);
  assert.ok(a >= 0 && b > a, 'source marker missing: ' + from);
  return source.slice(a, b);
}

function fixture({locked = false, canAttach = true, count = 0} = {}) {
  const s = {ready: !locked, person: null, tab: 'people', search: null, epoch: 0, drafts: {}, overlay: null};
  const calls = [], tray = [];
  const view = {id: null, attach: Array.from({length: count}, (_, i) => ({url: 'blob:' + i})), edit: null,
    draft: {value: '', focus() {}}, grow() {}};
  const context = {s, view, store: {threads: {p1: {}}}, calls, tray, File, Blob, console,
    form: {isConnected: true}, canAttach, id: 'p1', PHOTO: /^image\/(jpeg|png|gif|webp)$/,
    toast: t => calls.push(['toast', t]), error: e => calls.push(['error', e.message]),
    closeOverlay() {}, switchTab() {}, inChat() {}, renderList() {}, saveDrafts() {}, hold() {}, newChat: null,
    openPerson: async id => { s.person = id; view.id = id; },
    counted: [], uid: () => 'share-id', call: async path => { context.counted.push(path); },
  };
  // addFiles stand-in: the real one prepares photos and fills view.attach; the staging contract is "tray grew".
  context.addFiles = async picked => { await context.gate; for (const f of picked) view.attach.push({blob: f, name: f.name}); tray.push(...picked); };
  context.gate = Promise.resolve();
  vm.createContext(context);
  vm.runInContext(slice('    const stageFiles = async picked => {', '    // Ctrl|Cmd+Enter') + '\nthis.stageFiles = stageFiles;', context);
  view.stageFiles = context.stageFiles;
  vm.runInContext(slice('  function sharedText(item)', '  function listenForShares()') + '\nthis.receive = receiveShare;', context);
  return {context, s, view, calls, tray};
}
const photo = extra => ({id: 'share-1', kind: 'image', file: new File(['photo'], 'one.png', {type: 'image/png'}), target: 'p1', ...extra});

test('an image share opens the target chat, stages it in the tray and never sends', async () => {
  const f = fixture();
  assert.equal(await f.context.receive(photo()), true);
  assert.equal(f.s.person, 'p1'); assert.equal(f.tray.length, 1); assert.equal(f.view.attach[0].blob.type, 'image/png');
  assert.equal(f.calls.length, 0); assert.deepEqual(f.context.counted, ['people/p1/shared']); // issue 990: counts for the suggestions
});

test('a locked Messenger leaves the image pending, then stages it once after unlock', async () => {
  const f = fixture({locked: true}), item = photo();
  assert.equal(await f.context.receive(item), false); assert.equal(f.s.person, null); assert.equal(f.tray.length, 0);
  f.s.ready = true;
  assert.equal(await f.context.receive(item), true); assert.equal(f.tray.length, 1);
});

test('the caption goes into the composer after the photo, appended to an existing draft', async () => {
  const f = fixture({count: 2}); f.s.person = f.view.id = 'p1'; f.s.drafts.p1 = 'old draft';
  assert.equal(await f.context.receive(photo({text: 'caption'})), true);
  assert.equal(f.view.attach.length, 3); assert.equal(f.view.draft.value, 'old draft\n\ncaption');
});

test('chats that cannot take photos, a full tray, a file with no data and a mid-stage chat change are never acknowledged', async () => {
  for (const opts of [{canAttach: false}, {count: 10}]) {
    const f = fixture(opts); assert.equal(await f.context.receive(photo()), false); assert.equal(f.tray.length, 0);
  }
  const g = fixture(); assert.equal(await g.context.receive(photo({kind: 'file', file: null})), false); assert.equal(g.tray.length, 0);
  const h = fixture(); let release; h.context.gate = new Promise(r => { release = r; });
  const pending = h.context.receive(photo());
  await new Promise(setImmediate); h.s.person = 'p2'; release();
  assert.equal(await pending, false);
});

test('an image without a target uses the existing recipient picker; only a staged choice acknowledges', async () => {
  const f = fixture(); let pick;
  f.context.newChat = (text, place) => { pick = place; return Promise.resolve(false); };
  assert.equal(await f.context.receive(photo({target: null})), false);
  assert.equal(f.tray.length, 0); assert.equal(await pick('p1'), true); assert.equal(f.tray.length, 1);
});

test('Messenger registers images and files with the share sheet and newChat settles only on a staged photo', () => {
  assert.match(source, /const SHARE_KINDS = \['text', 'url', 'image', 'file'\]/);
  assert.match(source, /receive\?\.\(\{accepts, receive: receiveShare\}\)/);
  assert.doesNotMatch(source, /share-files|shareFilesOn/, 'issue 314: the share-files switch is gone, files are always taken');
  assert.match(source, /s\.answer = result => resolve\(placeShare \? result === true : true\)/);
  assert.match(source, /Object\.assign\(view, \{draft, grow, paintBar, paintRecording, paintRecordingTick, stageFiles\}\)/);
});

// Issue 314 (on for everyone): a shared file (not a photo) goes into the same tray, never sent.
const doc = extra => ({id: 'share-2', kind: 'file', file: new Blob(['# notes'], {type: 'text/markdown'}), name: 'notes.md', mime: 'text/markdown', size: 7, target: 'p1', ...extra});

test('a shared file opens the chat and sits in the tray as a named file, never sent', async () => {
  const f = fixture();
  assert.equal(await f.context.receive(doc({text: 'from James'})), true);
  assert.equal(f.s.person, 'p1'); assert.equal(f.tray.length, 1);
  const staged = f.tray[0];
  assert.ok(staged instanceof File); assert.equal(staged.name, 'notes.md'); assert.equal(staged.type, 'text/markdown');
  assert.equal(await staged.text(), '# notes'); assert.equal(f.view.draft.value, 'from James');
  assert.equal(f.calls.length, 0);
});

test('a shared file without a person goes through the Send to picker; only a staged choice acknowledges', async () => {
  const f = fixture(); let pick;
  f.context.newChat = (text, place) => { pick = place; return Promise.resolve(false); };
  assert.equal(await f.context.receive(doc({target: null})), false); assert.equal(f.tray.length, 0);
  assert.equal(await pick('p1'), true); assert.equal(f.tray[0].name, 'notes.md');
});

test('a shared file over 4 GB is answered with too big and never staged', async () => {
  // Issue 524: below that, the chosen chat's own network limit applies when it is staged (addFiles).
  const f = fixture(), big = new File(['x'], 'notes.md', {type: 'text/markdown'});
  Object.defineProperty(big, 'size', {value: 4 * 1073741824 + 1});
  assert.equal(await f.context.receive(doc({file: big, size: big.size})), true);
  assert.equal(f.tray.length, 0); assert.equal(f.s.person, null);
  assert.match(f.calls[0][1], /notes\.md is too big to send \(over 4 GB\)/);
});

test('a shared 30 MB file is staged (issue 524: no 25 MB cap on files any more)', async () => {
  const f = fixture(), big = new File(['x'], 'notes.md', {type: 'text/markdown'});
  Object.defineProperty(big, 'size', {value: 30 * 1048576});
  assert.equal(await f.context.receive(doc({file: big, size: big.size})), true);
  assert.equal(f.tray.length, 1);
});

test('a shared file in a chat that cannot carry files says why and is not acknowledged; a locked one waits', async () => {
  const f = fixture({canAttach: false});
  assert.equal(await f.context.receive(doc()), false); assert.equal(f.tray.length, 0);
  assert.match(f.calls.map(c => c[1]).join(), /Files can be sent in/);
  const g = fixture({locked: true});
  assert.equal(await g.context.receive(doc()), false); assert.equal(g.tray.length, 0);
  const h = fixture({canAttach: false}); assert.equal(await h.context.receive(photo()), false); assert.equal(h.calls.length, 0);
});
