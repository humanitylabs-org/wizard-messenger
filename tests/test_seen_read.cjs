// Issue 928 (James, 20 Dec 2026): seen messages count as read the moment they are on screen, like Telegram. Open a
// chat, glance, Back: what was on screen is read (on the box and the network), what is below the screen stays unread,
// and a read that can't reach the box yet is kept on the device and sent later.
// Browser proof: tests/seen_read_browser.cjs on tests/unread_divider_stage.py.
const test = require('node:test'), assert = require('node:assert/strict'), vm = require('node:vm'), fs = require('node:fs');
const {seenUpTo, unreadAfter, rowSeen, readsMerge, readKept, copyBehind} = require('../static/unified.js');
const src = fs.readFileSync(require('node:path').join(__dirname, '../static/unified.js'), 'utf8');
const fn = name => { const a = src.indexOf('  function ' + name + '('); assert(a > 0, name); const b = src.indexOf('\n  }\n', a); return src.slice(a, b + 4); };

const msg = (id, ts, extra = {}) => ({id, timestamp: ts, outgoing: false, ...extra});

test('the read point is the newest incoming message on screen, never one below it', () => {
  const ms = [msg('a', 1), msg('b', 2), msg('mine', 3, {outgoing: true}), msg('c', 4), msg('d', 5)];
  assert.equal(seenUpTo(ms, ['a', 'b', 'mine']), 2, 'own messages are no read point');
  assert.equal(seenUpTo(ms, ['c', 'b']), 4);
  assert.equal(seenUpTo(ms, []), 0);
  assert.equal(seenUpTo(ms, ['nope']), 0);
  assert.equal(seenUpTo([msg('p', 9, {pending: true}), msg('l', 8, {local: true})], ['p', 'l']), 0, 'nothing the box has not got');
  assert.equal(seenUpTo(null, ['a']), 0);
});

test('photos of one album count with the album bubble on screen', () => {
  const ms = [msg('x', 1), msg('p1', 2, {album: 'al'}), msg('p2', 3, {album: 'al'}), msg('p3', 4, {album: 'al'}), msg('y', 5)];
  assert.equal(seenUpTo(ms, ['x', 'p1']), 4);
  assert.equal(seenUpTo(ms, ['x']), 1);
});

test('what stays unread after the read point is counted', () => {
  const ms = [msg('a', 1), msg('b', 2), msg('c', 3, {deleted: true}), msg('d', 4, {outgoing: true}), msg('e', 5), msg('f', 6, {pending: true})];
  assert.equal(unreadAfter(ms, 2), 1);
  assert.equal(unreadAfter(ms, 0), 3);
  assert.equal(unreadAfter(ms, 5), 0);
  assert.equal(unreadAfter(undefined, 0), 0);
});

test('a row is seen when half of it is on screen, or it fills half the screen', () => {
  assert.equal(rowSeen(0, 100, 0, 800), true);
  assert.equal(rowSeen(-40, 60, 0, 800), true, 'more than half shows');
  assert.equal(rowSeen(-60, 40, 0, 800), false, 'less than half shows');
  assert.equal(rowSeen(780, 880, 0, 800), false, 'peeks in at the bottom');
  assert.equal(rowSeen(900, 1000, 0, 800), false, 'below the screen');
  assert.equal(rowSeen(-2000, 2000, 0, 800), true, 'taller than the screen and covering it');
  assert.equal(rowSeen(-2000, 300, 0, 800), false, 'a tall row showing only a little');
});

test('waiting reads only move forward and ignore bad input', () => {
  let due = readsMerge({}, 'a', 5);
  due = readsMerge(due, 'a', 3);
  assert.deepEqual(due, {a: 5});
  due = readsMerge(due, 'b', 0);
  assert.deepEqual(due, {a: 5, b: 0}, 'a read of a reaction only (no incoming message) still goes');
  assert.deepEqual(readsMerge(due, '', 9), due);
  assert.deepEqual(readsMerge(due, 'c', NaN), due);
  assert.deepEqual(readsMerge(due, 'c', -1), due);
  assert.deepEqual(readsMerge(due, 'c', '7'), due);
});

test('a read the box refused is dropped; one that never arrived is kept', () => {
  assert.equal(readKept({status: 404}), false);
  assert.equal(readKept({status: 400}), false);
  assert.equal(readKept({status: 502}), true);
  assert.equal(readKept(new TypeError('Failed to fetch')), true);
  assert.equal(readKept(undefined), true);
});

// The page side, sliced out of unified.js and run with stand-ins for the page.
function page(over = {}) {
  const calls = [], stored = {};
  const env = {calls, stored, readsDue: {}, readsTimer: 0, READ_SETTLE_MS: 400, READS_KEY: 'k', s: {ready: true, tab: 'people'},
    navigator: {onLine: true}, split: {on: false}, unreadById: {}, readsMerge, readKept, unreadAfter, syncBadge() {}, drawList() {}, markLocal() {},
    localStorage: {setItem: (k, v) => { stored[k] = v; }, removeItem: k => { delete stored[k]; }},
    setTimeout: f => { env.timer = f; return 1; }, clearTimeout() {},
    call: (p, b) => { calls.push([p, b.timestamp]); return env.answer ? env.answer(p) : Promise.resolve(); },
    store: {lists: {people: [{id: 'a', unread: 3, last_read_ts: 1}]}, threads: {}}, listKey: () => 'people', ...over};
  vm.createContext(env);
  vm.runInContext([fn('saveReads'), fn('queueRead'), fn('flushReads'), fn('readUpTo')].join('\n'), env);
  return env;
}

test('reading short of the bottom marks the chat read up to there on the device and sends it after a moment', () => {
  const env = page(), t = {person: {id: 'a', last_read_ts: 1}, messages: [msg('m1', 2), msg('m2', 3), msg('m3', 4)]};
  vm.runInContext('readUpTo("a", t, 3)', Object.assign(env, {t}));
  assert.equal(env.store.lists.people[0].unread, 1, 'one stays unread');
  assert.equal(env.unreadById.a, 1);
  assert.equal(t.person.last_read_ts, 3);
  assert.deepEqual(env.calls, [], 'not yet: the owner may still be scrolling');
  assert.equal(env.stored.k, '{"a":3}', 'kept on the device until it is sent');
  env.timer();
  assert.deepEqual(env.calls, [['people/a/read', 3]]);
  assert.equal(env.stored.k, undefined);
  vm.runInContext('readUpTo("a", t, 2); readUpTo("a", t, 3); readUpTo("a", t, 0)', env);
  env.timer();
  assert.deepEqual(env.calls, [['people/a/read', 3]], 'never backwards, never twice');
});

test('a merged chat reads on even when another account is read past the screen', () => {
  const env = page({store: {lists: {people: [{id: 'a', unread: 3, last_read_ts: 9}]}, threads: {}}});
  const t = {person: {id: 'a', last_read_ts: 9}, messages: [msg('w1', 2), msg('w2', 3), msg('w3', 4)]};
  vm.runInContext('readUpTo("a", t, 3)', Object.assign(env, {t}));
  env.timer();
  assert.deepEqual(env.calls, [['people/a/read', 3]], 'goes out: it leaves fewer unread');
  assert.equal(env.store.lists.people[0].unread, 1);
  assert.equal(env.store.lists.people[0].last_read_ts, 9, 'the read mark never moves back');
});

test('with no list row, the read mark decides', () => {
  const env = page({store: {lists: {people: []}, threads: {}}});
  const t = {person: {id: 'z', last_read_ts: 3}, messages: [msg('m1', 2), msg('m2', 3), msg('m3', 4)]};
  vm.runInContext('readUpTo("z", t, 3); readUpTo("z", t, 4)', Object.assign(env, {t}));
  env.timer();
  assert.deepEqual(env.calls, [['people/z/read', 4]]);
  assert.equal(env.unreadById.z, 0);
});

test('offline or before the box is there, reads are kept and go out on the next flush', async () => {
  const env = page({navigator: {onLine: false}});
  vm.runInContext('queueRead("a", 7, true); flushReads()', env);
  assert.deepEqual(env.calls, []);
  assert.equal(env.stored.k, '{"a":7}');
  env.navigator.onLine = true; env.s.ready = false;
  vm.runInContext('flushReads()', env);
  assert.deepEqual(env.calls, []);
  env.s.ready = true;
  vm.runInContext('flushReads()', env);
  assert.deepEqual(env.calls, [['people/a/read', 7]]);
  assert.equal(env.stored.k, undefined);
});

test('a send that fails is kept for later, one the box refuses is dropped', async () => {
  const env = page({answer: p => Promise.reject(p.includes('/gone/') ? {status: 404} : new TypeError('Failed to fetch'))});
  vm.runInContext('queueRead("a", 7, true); queueRead("gone", 9, true); flushReads()', env);
  await new Promise(r => setImmediate(r));
  assert.deepEqual(JSON.parse(env.stored.k), {a: 7});
  env.answer = null;
  vm.runInContext('flushReads()', env);
  assert.deepEqual(env.calls.slice(-1), [['people/a/read', 7]]);
});

test('leaving the chat, hiding the page and coming back online flush the waiting reads', () => {
  assert.match(src, /function inChat\(on\) \{ if \(typeof flushReads === 'function'\) flushReads\(\);/);
  assert.match(src, /else flushReads\(\); \}\);\n  addEventListener\('pagehide', \(\) => flushReads\(\)\);/);
  assert.match(fn('wake'), /flushReads\(\);/);
  assert.match(src, /outboxReplay\(\); flushReads\(\);/);
  assert.match(fn('paintThread'), /seenSoon\(\);/);
});

test('a whole chat read clears its notes on the phone at once, through the phone app\'s own call', () => {
  const got = [];
  const env = {URL, location: {href: 'https://box.example.ts.net/messenger/index.html?x=1#chat=old'}, window: {WizardOSNative: {clearThread: l => { got.push(l); return 1; }}}};
  env.window.parent = env.window;
  vm.createContext(env);
  vm.runInContext(fn('clearPhoneNotes') + '; clearPhoneNotes("abc")', env);
  assert.deepEqual(got, ['https://box.example.ts.net/messenger/#chat=abc'], 'the link the box gives the note');
  const none = {URL, location: {href: 'https://box/messenger/'}, window: {}}; none.window.parent = {get WizardOSNative() { throw new Error('cross-origin'); }};
  vm.createContext(none);
  assert.doesNotThrow(() => vm.runInContext(fn('clearPhoneNotes') + '; clearPhoneNotes("abc")', none), 'a browser without the phone app');
  assert.match(fn('markRead'), /clearPhoneNotes\(view\.id\)/);
});

// Issue 928 reopened (James, 23 Dec 2026): a chat opened from the copy saved on the phone waited for the box before it
// settled where reading starts, and nothing is read before that, so a glance and Back read nothing. A copy that holds
// the first unread now settles at once, with no call to the box.
const afn = name => { const a = src.indexOf('  async function ' + name + '('); assert(a > 0, name); return src.slice(a, src.indexOf('\n  }\n', a) + 4); };
function openCopy({stale = true, ready = true, count = 2, has_more = false, settled = false, rowLast = 4, row = true} = {}) {
  const painted = [], calls = [];
  const t = {stale, has_more, next_cursor: has_more ? 'c' : null, person: {last_read_ts: 1}, messages: [msg('m1', 1), msg('m2', 2), msg('mine', 3, {outgoing: true}), msg('m3', 4)]};
  const lists = {people: row ? [{id: 'a', unread: count, last: {timestamp: rowLast}}] : [], groups: []};
  const env = {painted, calls, s: {ready}, copyBehind, store: {threads: {a: t}, lists}, view: {id: 'a', unread: {count, ts: 1, settled, parked: false, from: null, n: 0}},
    paintThread: b => painted.push(b), deviceQuery: () => '', UNREAD_PAGES: 5,
    call: p => { calls.push(p); return Promise.reject(new Error('offline')); }, fetchOlder: async () => { calls.push('older'); return false; }};
  vm.createContext(env);
  vm.runInContext([fn('firstUnread'), afn('landUnread'), fn('settleFromCopy')].join('\n'), env);
  return env;
}

test('a saved copy holding the first unread settles at once, without the box', () => {
  const env = openCopy();
  assert.equal(vm.runInContext('settleFromCopy("a")', env), true);
  assert.equal(env.view.unread.settled, true);
  assert.equal(env.view.unread.from, 'm2', 'the divider sits on the first of the 2 unread');
  assert.equal(env.view.unread.n, 2);
  assert.deepEqual(env.painted, [true], 'painted parked on the divider');
  assert.deepEqual(env.calls, [], 'no wait on the box');
  assert.equal(vm.runInContext('settleFromCopy("a")', env), false, 'once');
});

test('a copy too short for the first unread, a fresh copy, another chat or no box yet are left as before', () => {
  const short = openCopy({count: 9, has_more: true});
  assert.equal(vm.runInContext('settleFromCopy("a")', short), false, 'older messages are needed: it waits for the box');
  assert.equal(short.view.unread.settled, false);
  assert.deepEqual(short.calls, []);
  assert.equal(vm.runInContext('settleFromCopy("a")', openCopy({stale: false})), false, 'a fresh copy settles on its own path');
  assert.equal(vm.runInContext('settleFromCopy("a")', openCopy({ready: false})), false, 'before the box is there, the saved-copy path settles it');
  const other = openCopy(); other.view.id = 'b';
  assert.equal(vm.runInContext('settleFromCopy("a")', other), false);
  const behind = openCopy({rowLast: 9});
  assert.equal(vm.runInContext('settleFromCopy("a")', behind), false, 'a message came after the copy: the count would land on read ones, wait');
  assert.equal(behind.view.unread.settled, false);
  assert.equal(vm.runInContext('settleFromCopy("a")', openCopy({row: false})), false, 'no list row to check the copy against: wait');
  const none = openCopy({count: 0});
  assert.equal(vm.runInContext('settleFromCopy("a")', none), true, 'nothing unread: settled with no divider');
  assert.equal(none.view.unread.from, null);
});

test('openPerson settles a saved copy right after painting it, before asking the box', () => {
  const open = afn('openPerson'), at = open.indexOf('settleFromCopy(id)');
  assert.ok(at > open.indexOf('paintThread(true)'), 'after the copy is painted');
  assert.ok(at < open.indexOf("call('people/' + id"), 'before the box call');
});

test('a copy is behind its list row when the row knows a newer message', () => {
  const t = {messages: [msg('a', 1), msg('b', 5), msg('p', 9, {pending: true})]};
  assert.equal(copyBehind({last: {timestamp: 5}}, t), false);
  assert.equal(copyBehind({last: {timestamp: 4}}, t), false);
  assert.equal(copyBehind({last: {timestamp: 6}}, t), true, 'a pending send of mine is not the box\'s newest');
  assert.equal(copyBehind({}, t), false);
  assert.equal(copyBehind({last: {timestamp: 1}}, {}), true);
});

test('a reaction the box answer knows but the list row does not yet still reads, once', () => {
  const calls = [], at = 1793980000000;
  const env = {calls, document: {hidden: false}, split: {on: false}, s: {tab: 'groups'}, unreadById: {}, syncBadge() {}, drawList() {},
    listKey: () => 'groups', nearBottom: () => true, queueRead: (id, ts) => { calls.push([id, ts]); }};
  env.store = {threads: {g: {person: {id: 'g', last_read_ts: at, identities: [{id: 'g-i', read_due: '$react'}]}, messages: [msg('in', at)]}},
    lists: {groups: [{id: 'g', unread: 0, last_read_ts: at, identities: [{id: 'g-i', read_due: null}]}]}};
  env.view = {id: 'g', scroll: {}, unread: {settled: true}};
  vm.runInNewContext(fn('markRead') + '; markRead(); store.lists.groups[0].identities[0].read_due = "$react"; markRead();', env);
  assert.equal(JSON.stringify(calls), JSON.stringify([['g', at]]), 'one read for the reaction; the row catching up later sends no second');
  assert.equal(env.store.threads.g.person.identities[0].read_due, null);
});
