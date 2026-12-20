'use strict';
// Issue 931: picked photos and videos show in the box at once, each chip shows its upload progress, and a send that
// waits for draft uploads shows how far they are on its bubble.
const test = require('node:test'), assert = require('node:assert/strict'), fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const {trayChip, draftProgress} = require('../static/unified.js');
const SRC = fs.readFileSync(path.join(__dirname, '../static/unified.js'), 'utf8');
// One top-level function of unified.js, by name, as source.
function fn(name) {
  const at = SRC.indexOf('  function ' + name + '(') >= 0 ? SRC.indexOf('  function ' + name + '(') : SRC.indexOf('  async function ' + name + '(');
  assert.ok(at >= 0, name + ' exists');
  const end = SRC.indexOf('\n  }\n', at);
  return SRC.slice(at, end + 4);
}

test('a video without its first frame yet is a named chip with its size, never an empty square', () => {
  const c = trayChip({video: true, preparing: true, url: '', key: 'a1', name: 'IMG_0042.MOV', bytes: 52428800}, 'blank:');
  assert.equal(c.kind, 'file'); assert.equal(c.preview, ''); assert.equal(c.name, 'IMG_0042.MOV'); assert.equal(c.bytes, 52428800);
  const drawn = trayChip({video: true, url: 'blob:frame', key: 'a1', name: 'IMG_0042.MOV', bytes: 1});
  assert.equal(drawn.kind, 'image'); assert.equal(drawn.preview, 'blob:frame');
});

test('a photo still being prepared keeps its placeholder picture; a file stays a file', () => {
  assert.deepEqual([trayChip({preparing: true, url: '', key: 'p'}, 'blank:').preview, trayChip({preparing: true, url: '', key: 'p'}, 'blank:').kind], ['blank:', 'image']);
  assert.equal(trayChip({file: true, blob: {}, key: 'f', name: 'a.pdf', bytes: 5}).kind, 'file');
  assert.equal(trayChip({key: 'p'}).name, 'Photo');
});

test('an upload under way paints its progress; a saved one or a waiting retry does not look stuck', () => {
  const up = trayChip({uploading: true, sent: 512, total: 2048, key: 'v', video: true, url: 'blob:x'});
  assert.deepEqual([up.uploading, up.sent, up.total, up.state], [true, 512, 2048, undefined]);
  assert.equal(trayChip({uploading: true, sid: 'abc', key: 'v'}).uploading, false, 'saved to the draft: no progress any more');
  assert.equal(trayChip({uploading: true, waiting: true, key: 'v'}).state, 'reconnecting');
  assert.equal(trayChip({key: 'v'}).uploading, false);
});

test('a send waiting for its draft copies shows how far they are, counting saved ones as done', () => {
  const MB = 1048576;
  assert.equal(draftProgress([{uploading: true, sent: 5 * MB, total: 10 * MB}]), 0.5);
  assert.equal(draftProgress([{sid: 'aa', bytes: 10 * MB}, {uploading: true, sent: 0, total: 10 * MB}]), 0.5);
  assert.equal(draftProgress([{uploading: true, sent: 30 * MB, total: 10 * MB}]), 1, 'never past 100%');
  assert.equal(draftProgress([{sid: 'aa', bytes: 1}]), null, 'nothing going up: nothing to show');
  assert.equal(draftProgress([{big: true, bytes: 40 * MB}]), null, 'a big file goes up with the send, which shows its own progress');
  assert.equal(draftProgress([]), null); assert.equal(draftProgress(null), null);
});

// A stand-in XMLHttpRequest: records what was sent and lets the test drive progress, the answer or a dropped line.
function fakeXhr() {
  const made = [];
  class X {
    constructor() { this.headers = {}; this.upload = {}; made.push(this); }
    open(method, url) { this.method = method; this.url = url; }
    setRequestHeader(k, v) { this.headers[k] = v; }
    send(body) { this.body = body; }
  }
  return {X, made};
}
function draftSandbox(X, fetchCalls) {
  const box = {XMLHttpRequest: X, URLSearchParams, csrf: () => 'tok', fetch: async (...a) => { fetchCalls.push(a); return {ok: true, status: 200, json: async () => ({ok: true, result: {via: 'fetch'}})}; }};
  vm.createContext(box);
  vm.runInContext(fn('xhrSend') + '\n' + fn('draftRaw') + '\nthis.draftRaw = draftRaw;', box);
  return box;
}

test('a draft upload with a progress callback reports each step of the upload and returns the answer', async () => {
  const {X, made} = fakeXhr(), fetchCalls = [], box = draftSandbox(X, fetchCalls), steps = [];
  const blob = {type: 'video/webm', size: 4};
  const done = box.draftRaw('api/drafts/d1/attachments', 'PUT', blob, {name: 'v.webm', append: 1}, (sent, total) => steps.push([sent, total]));
  const x = made[0];
  assert.equal(x.method, 'PUT'); assert.match(x.url, /^api\/drafts\/d1\/attachments\?name=v.webm&append=1$/); assert.equal(x.body, blob);
  assert.equal(x.withCredentials, true); assert.equal(x.headers['X-Messenger-CSRF'], 'tok'); assert.equal(x.headers['Content-Type'], 'video/webm');
  x.upload.onprogress({lengthComputable: true, loaded: 1, total: 4}); x.upload.onprogress({lengthComputable: false, loaded: 2}); x.upload.onprogress({lengthComputable: true, loaded: 4, total: 4});
  x.status = 200; x.responseText = JSON.stringify({ok: true, result: {draft: {id: 'd1'}}}); x.onload();
  assert.equal(JSON.stringify(await done), '{"draft":{"id":"d1"}}'); // parsed in the sandbox's realm
  assert.deepEqual(steps, [[1, 4], [4, 4]]);
  assert.equal(fetchCalls.length, 0);
});

test('a dropped connection or a gateway answer is passing trouble; a refusal from Messenger is not', async () => {
  const {X, made} = fakeXhr(), box = draftSandbox(X, []);
  const dropped = box.draftRaw('p', 'PUT', {type: ''}, {}, () => {}); made[0].onerror();
  await assert.rejects(dropped, e => e.transient === true);
  const gateway = box.draftRaw('p', 'PUT', {type: ''}, {}, () => {}); Object.assign(made[1], {status: 502, responseText: '<html>bad gateway</html>'}); made[1].onload();
  await assert.rejects(gateway, e => e.transient === true);
  const refused = box.draftRaw('p', 'PUT', {type: ''}, {}, () => {}); Object.assign(made[2], {status: 409, responseText: JSON.stringify({ok: false, error: {code: 'draft_changed', message: 'Changed elsewhere'}})}); made[2].onload();
  await assert.rejects(refused, e => e.transient === false && e.code === 'draft_changed' && e.message === 'Changed elsewhere');
});

test('without a progress callback the draft upload stays a plain fetch', async () => {
  const {X, made} = fakeXhr(), fetchCalls = [], box = draftSandbox(X, fetchCalls);
  assert.deepEqual(await box.draftRaw('p', 'PUT', {type: ''}, {a: 1}), {via: 'fetch'});
  assert.equal(made.length, 0); assert.equal(fetchCalls.length, 1);
});

test('the picker stages videos before reading them, and the draft upload reports progress to the chip', () => {
  const add = SRC.slice(SRC.indexOf('const addFiles = '), SRC.indexOf('// Issue 524: what this chat\'s network takes'));
  assert.ok(add.length > 100);
  assert.doesNotMatch(add, /await prepareVideo|await uploadLimit/, 'nothing waits before the items are in the box');
  assert.match(add, /pickedVideo\(f, big\)/);
  const attach = SRC.slice(SRC.indexOf('    function attach(items) {'), SRC.indexOf('    function detach(it) {'));
  assert.match(attach, /if \(it\.ready && !it\.video && !await it\.ready\) return;/, 'a video goes up without waiting for its first frame');
  assert.match(attach, /draftRaw\([^;]*, moved\);/, 'the draft upload reports progress');
  assert.match(attach, /finally \{ going\(false\); \}/, 'the chip leaves its uploading state however the upload ends');
});
