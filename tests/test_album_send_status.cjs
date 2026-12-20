// Wizard-os issue 1769: an album sent to a bridge without albums is one message per photo, so the bubble shows as
// sent only when every photo went out, and a refused photo shows as not delivered with Retry for just those photos.
const test = require('node:test'), assert = require('node:assert/strict'), fs = require('node:fs');
const src = fs.readFileSync(__dirname + '/../static/unified.js', 'utf8');
const a = src.indexOf('  function albumPosts('), z = src.indexOf('  function nearBottom(', a);
assert(a >= 0 && z > a);
const {albumPosts, albumStatus} = new Function(src.slice(a, z) + '; return {albumPosts, albumStatus};')();
const part = (i, extra = {}) => ({id: '$p' + i, album: 'whatsapp:4242', identity_id: 'wa-1', network: 'whatsapp', sender: '@me',
  outgoing: true, timestamp: i, msgtype: 'm.image', original: i ? '' : 'Our trip', media: {album_index: i, album_count: 8}, reactions: [], ...extra});

test('eight photos sent to WhatsApp are one album, in order, sent once all went out', () => {
  const posts = albumPosts([7, 6, 5, 4, 3, 2, 1, 0].map(i => part(i)));
  assert.equal(posts.length, 1);
  assert.deepEqual(posts[0].photos.map(p => p.id), [0, 1, 2, 3, 4, 5, 6, 7].map(i => '$p' + i));
  assert.equal(posts[0].failed, null);
  assert.equal(posts[0].sending, false);
});
test('the album keeps its clock while any photo waits for WhatsApp', () => {
  const posts = albumPosts([part(0), part(1), part(2, {sending: true})]);
  assert.equal(posts[0].sending, true);
});
test('refused photos make the album not delivered, with Retry for those photos only', () => {
  const posts = albumPosts([0, 1, 2, 3, 4, 5, 6, 7].map(i => part(i, i === 2 || i === 5 ? {failed: 'WhatsApp did not accept it'} : {})));
  assert.equal(posts[0].failed, '2 of 8 photos · WhatsApp did not accept it');
  assert.deepEqual(posts[0].resendParts, ['$p2', '$p5']);
});
test('every photo refused reads as the album refused; deleted photos do not count', () => {
  const all = albumStatus([part(0, {failed: 'no answer from WhatsApp'}), part(1, {failed: 'no answer from WhatsApp'})]);
  assert.equal(all.failed, 'no answer from WhatsApp');
  assert.deepEqual(all.resendParts, ['$p0', '$p1']);
  assert.equal(albumStatus([part(0), part(1, {failed: 'x', deleted: true})]).failed, null);
});
test('a gallery album (one transport event for all tiles) is retried once, not once per tile', () => {
  const tile = i => part(i, {id: i ? '$al#photo:0' + i : '$al', source_event: '$al', album: 'matrix:$al', network: 'telegram', failed: 'Telegram did not accept it'});
  const s = albumStatus([tile(0), tile(1), tile(2)]);
  assert.deepEqual(s.resendParts, ['$al']);
  assert.equal(s.failed, 'Telegram did not accept it');
  const mixed = albumStatus([part(0, {source_event: '$p0', failed: 'x'}), part(1, {failed: 'x'})]);
  assert.deepEqual(mixed.resendParts, ['$p0', '$p1']);
});
test('a resend goes through each refused photo', () => {
  const r = src.slice(src.indexOf('  async function resend('), src.indexOf('  async function del('));
  assert.match(r, /for \(const part of m\.resendParts \|\| \[m\.id\]\)/);
});
