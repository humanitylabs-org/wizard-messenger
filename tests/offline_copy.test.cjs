// Issue 912: which chats this device keeps a copy of, and which it downloads ahead so opening one shows its new
// messages at once (keptThreadIds, threadsAhead in static/unified.js).
const {test} = require('node:test'), assert = require('node:assert/strict');
const {keptThreadIds, threadsAhead, saveShrinking, aheadJoins, aheadRefused, feedMore, caughtUpCopies} = require('../static/unified.js');

const row = (id, ts) => ({id, last: {timestamp: ts}});
const thread = (...ts) => ({messages: ts.map((t, i) => ({id: 'm' + i, timestamp: t}))});

test('the copy keeps chats opened lately first, then the newest in the list, up to the limit', () => {
  const rows = [row('a', 10), row('b', 40), row('c', 30), row('d', 20)];
  const threads = {a: thread(10), b: thread(40), c: thread(30), d: thread(20)};
  assert.deepEqual(keptThreadIds(['a'], rows, threads, 3), ['a', 'b', 'c']);
  assert.deepEqual(keptThreadIds(['d', 'a', 'd'], rows, threads, 10), ['d', 'a', 'b', 'c'], 'each chat once');
});

test('a chat with nothing downloaded is never in the copy', () => {
  assert.deepEqual(keptThreadIds(['x', 'a'], [row('a', 1), row('y', 9)], {a: thread(1)}, 5), ['a']);
});

test('chats with no copy, or a newer message than their copy, are downloaded ahead; current ones are not', () => {
  const rows = [row('fresh', 50), row('behind', 40), row('missing', 30), row('current', 20)];
  const threads = {fresh: thread(10, 50), behind: thread(10, 35), current: thread(20)};
  assert.deepEqual(threadsAhead(rows, threads, new Map(), 10).map(p => p.id), ['behind', 'missing']);
});

test('only the newest n chats are downloaded ahead', () => {
  const rows = [row('old', 1), row('new', 9), row('mid', 5)];
  assert.deepEqual(threadsAhead(rows, {}, new Map(), 2).map(p => p.id), ['new', 'mid']);
});

test('a chat already fetched for that newest message is not fetched again, a newer one is', () => {
  const rows = [row('a', 40)], threads = {a: thread(30)};
  assert.deepEqual(threadsAhead(rows, threads, new Map([['a', 40]]), 5), []);
  assert.deepEqual(threadsAhead(rows, threads, new Map([['a', 35]]), 5).map(p => p.id), ['a']);
});

test('a saved copy counts from what it had when saved, so a gap the change feed cannot fill is still downloaded', () => {
  // Restored copy had up to 10; the feed then merged the newest (40) only: 20 and 30 are missing in between.
  const threads = {a: {stale: true, saved_ts: 10, messages: thread(10, 40).messages}};
  assert.deepEqual(threadsAhead([row('a', 40)], threads, new Map(), 5).map(p => p.id), ['a']);
  // Opened (or downloaded) since: no longer a saved copy, it is current.
  assert.deepEqual(threadsAhead([row('a', 40)], {a: thread(10, 40)}, new Map(), 5), []);
});

test('a message still being sent does not make the copy look current', () => {
  const threads = {a: {messages: [{id: 'm0', timestamp: 10}, {pending: true, timestamp: 99}]}};
  assert.deepEqual(threadsAhead([row('a', 40)], threads, new Map(), 5).map(p => p.id), ['a']);
});

test('a full storage keeps fewer messages per chat, then only the list, rather than nothing', () => {
  const many = n => Array.from({length: n}, (_, i) => ({id: 'm' + i, timestamp: i}));
  const threads = {a: {messages: many(100)}, b: {messages: many(30)}};
  const sizes = [];
  const write = t => { const n = JSON.stringify(t).length; sizes.push(n); if (n > 1200) throw new Error('QuotaExceededError'); };
  assert.equal(saveShrinking(write, threads, [100, 50, 20, 0]), 20);
  assert.deepEqual([threads.a.messages.length, threads.b.messages.length], [20, 20]);
  assert.equal(threads.a.messages.at(-1).id, 'm99', 'the newest messages are the ones kept');
  assert.equal(sizes.length, 3);
  const none = {a: {messages: many(5)}};
  assert.equal(saveShrinking(t => { if (Object.keys(t).length) throw new Error('full'); }, none, [100, 0]), 0);
  assert.deepEqual(none, {}, 'at last only the list is saved');
  assert.equal(saveShrinking(() => { throw new Error('blocked'); }, {a: {messages: many(2)}}, [100, 0]), -1);
});

test('a download that reaches back into the saved copy joins it; one with a gap replaces it', () => {
  const copy = {messages: [{id: 'a', timestamp: 10}, {id: 'b', timestamp: 20}, {id: 'p', pending: true, timestamp: 99}]};
  assert.equal(aheadJoins(copy, [{id: 'b', timestamp: 20}, {id: 'c', timestamp: 30}]), true, 'shares a message');
  assert.equal(aheadJoins(copy, [{id: 'x', timestamp: 15}, {id: 'c', timestamp: 30}]), true, 'starts before the newest kept');
  assert.equal(aheadJoins(copy, [{id: 'c', timestamp: 30}, {id: 'd', timestamp: 40}]), false, 'a gap after the copy (a sending bubble does not count)');
  assert.equal(aheadJoins({messages: []}, [{id: 'c', timestamp: 30}]), false, 'nothing to join');
  assert.equal(aheadJoins(copy, []), false);
});

test('a chat the box refuses is skipped; no connection or a restarting box stops the downloads ahead', () => {
  for (const status of [403, 404, 410]) assert.equal(aheadRefused({status}), true, String(status));
  for (const e of [new TypeError('Failed to fetch'), {status: 500}, {status: 503}, {status: 408}, {status: 429}, null]) assert.equal(aheadRefused(e), false, JSON.stringify(e));
});

test('a catch-up keeps asking only while the feed answer is at its 400-row limit', () => {
  const rows = n => Array.from({length: n}, (_, i) => ({id: 'm' + i}));
  assert.equal(feedMore({messages: {a: rows(250), b: rows(150)}}), true);
  assert.equal(feedMore({messages: {a: rows(399)}}), false);
  assert.equal(feedMore({seq: 7, reset: true}), false);
  assert.equal(feedMore(null), false);
});

test('after a catch-up a saved chat counts as current; one already behind its list row keeps its gap marked', () => {
  const saved = (savedTs, ...ts) => ({...thread(...ts), stale: true, saved_ts: savedTs});
  const threads = {current: saved(20, 10, 20, 60), behind: saved(20, 10, 20, 60), live: {...thread(5, 70)}, pend: saved(20, 20, 30)};
  threads.pend.messages.push({id: 'p', timestamp: 99, pending: true});
  // Before the answer, current's row knew 20 (its copy), behind's row already knew 40 (a gap the copy never filled).
  caughtUpCopies(new Map([['current', 20], ['behind', 40], ['pend', 20]]), threads, ['current', 'behind', 'live', 'pend', 'gone']);
  assert.equal(threads.current.saved_ts, 60);
  assert.equal(threads.behind.saved_ts, 20, 'still downloaded ahead');
  assert.equal(threads.live.saved_ts, undefined, 'a chat loaded this session is left alone');
  assert.equal(threads.pend.saved_ts, 30, 'a send still waiting is not a received message');
  const behind = threadsAhead([row('current', 60), row('behind', 60)], threads, new Map(), 10).map(p => p.id);
  assert.deepEqual(behind, ['behind']);
});
