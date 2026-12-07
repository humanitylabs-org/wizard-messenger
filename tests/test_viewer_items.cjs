const test = require('node:test');
const assert = require('node:assert/strict');
const {viewerItems} = require('../static/unified.js');
// Issue 170: with "Photos ready in Wizard's viewer" on, each still photo handed to Wizard's shared viewer carries a
// placeholder (the view copy this phone already has, else the thumbnail), while url stays the original.
const url = (id, kind) => 'api/unified/media/' + encodeURIComponent(id) + (kind ? '?kind=' + kind : '');
const who = x => x.outgoing ? 'You' : 'Ann';
const list = [
  {id: '$a', msgtype: 'm.image', media: {mime: 'image/jpeg'}},
  {id: '$b', msgtype: 'm.image', media: {mime: 'image/jpeg'}, outgoing: true},
  {id: '$g', msgtype: 'm.image', media: {mime: 'image/gif'}},
  {id: '$v', msgtype: 'm.video', media: {mime: 'video/mp4'}},
  {id: '$l', msgtype: 'm.image', local: 'blob:http://x/1', media: {mime: 'image/png'}},
];

test('off: the items are exactly as before, no placeholder (plus the original as download)', () => {
  assert.deepEqual(viewerItems(list, {url, who}), [
    {url: url('$a'), kind: 'image', name: 'Ann', download: url('$a')}, {url: url('$b'), kind: 'image', name: 'You', download: url('$b')},
    {url: url('$g'), kind: 'image', name: 'Ann', download: url('$g')}, {url: url('$v'), kind: 'video', name: 'Ann', download: url('$v')}, {url: url('$l'), kind: 'image', name: 'Ann'}]);
});

// wizard-ux issue 2519 / issue 666: Save on the Android app opened the share sheet and kept the 1600 px screen copy,
// because the items carried only the view copy (often a blob: URL). Each sent item now carries the original's own
// address as download; url and placeholder stay as they are, so photos still open instantly.
test('every sent photo and video carries the original as download, also with sharp blob copies', () => {
  const blobs = {[url('$a', 'view')]: 'blob:http://x/view-a', [url('$a', 'thumb')]: 'blob:http://x/thumb-a'};
  const items = viewerItems(list, {placeholder: true, sharp: true, url, who, blobs});
  assert.equal(items[0].url, 'blob:http://x/view-a', 'the viewer still shows the phone\'s view copy');
  assert.equal(items[0].placeholder, 'blob:http://x/thumb-a');
  assert.deepEqual(items.map(x => x.download), [url('$a'), url('$b'), url('$g'), url('$v'), undefined], 'Save gets the original; an unsent photo has none');
});

test('on: still photos get the thumbnail as placeholder; GIFs, videos and unsent photos get none', () => {
  const items = viewerItems(list, {placeholder: true, url, who});
  assert.deepEqual(items.map(x => x.placeholder), [url('$a', 'thumb'), url('$b', 'thumb'), undefined, undefined, undefined]);
  assert.deepEqual(items.map(x => x.url), list.map(x => url(x.id)), 'Save and Share keep the original');
});

test('on: a view copy this phone already downloaded wins over the thumbnail', () => {
  const items = viewerItems(list, {placeholder: true, url, who, blobs: {[url('$b', 'view')]: 'blob:http://x/view-b'}});
  assert.equal(items[0].placeholder, url('$a', 'thumb'));
  assert.equal(items[1].placeholder, 'blob:http://x/view-b');
  assert.equal(items[1].url, url('$b'));
});

// Issue 392: with "Photos open instantly" on (sharp), Wizard's viewer loads the screen copy, not the several-MB
// original (its loading wheel showed until the original was in: 5-10 s on mobile data), from this phone when kept.
test('sharp: still photos load the screen copy; the stand-in is the thumbnail, the phone\'s own when kept', () => {
  const blobs = {[url('$b', 'view')]: 'blob:http://x/view-b', [url('$b', 'thumb')]: 'blob:http://x/thumb-b'};
  const items = viewerItems(list, {placeholder: true, sharp: true, url, who, blobs});
  assert.deepEqual(items.map(x => x.url), [url('$a', 'view'), 'blob:http://x/view-b', url('$g'), url('$v'), url('$l')]);
  assert.deepEqual(items.map(x => x.placeholder), [url('$a', 'thumb'), 'blob:http://x/thumb-b', undefined, undefined, undefined]);
});

test('sharp without viewer-placeholder still loads the screen copy', () => {
  const items = viewerItems(list, {sharp: true, url, who});
  assert.equal(items[0].url, url('$a', 'view'));
  assert.equal(items[0].placeholder, url('$a', 'thumb'));
  assert.equal(items[3].url, url('$v'), 'videos are unchanged');
});
