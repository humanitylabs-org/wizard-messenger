// Issue 937: Messages showed two headers on the phone (Wizard's, with no Search or New message, and Messenger's own
// top bar under it). On a reopen Messenger paints this device's saved copy of the list (issue 912) before the box
// answers; the list's hand-off to Wizard's header waited for the box, and the box's answer never re-ran it. Runs the
// real header hand-off from static/unified.js (onBarTool .. syncBar) in a vm with a stand-in Wizard title bar.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const SRC = fs.readFileSync(path.join(__dirname, '..', 'static', 'unified.js'), 'utf8');
const slice = (from, to) => {
  const a = SRC.indexOf(from), b = SRC.indexOf(to, a);
  assert.ok(a >= 0 && b > a, `slice ${from}`);
  return SRC.slice(a, b);
};
const HAND_OFF = slice('  function onBarTool(', '  function closeOverlay(');
const HOST_READY = slice('    hostReady()', '\n');

function stage({ready = false, saved = false, framed = true, shown = true} = {}) {
  const attrs = new Set(framed ? ['data-wz-frame'] : []);
  const root = {
    get dataset() { return framed ? {wzFrame: ''} : {}; },
    hasAttribute: n => attrs.has(n),
    toggleAttribute(n, on) { if (on) attrs.add(n); else attrs.delete(n); return on; },
  };
  const calls = [];
  const inbox = {hidden: false, dataset: {view: 'list'}};
  const ctx = {
    s: {ready, saved, person: null, search: null},
    $: id => (id === 'unified-inbox' ? inbox : null),
    document: {documentElement: root},
    window: {WizardApp: {titlebar: {set(tools) { calls.push(tools); return Promise.resolve(tools && tools.own ? false : typeof shown === 'function' ? shown() : shown); }}, tabs: {set() {}}}},
    MutationObserver: class { observe() {} },
    split: {on: false}, renderList() {}, newChat() {}, newMessagePane() {}, paintFilterPill() {},
    Promise, JSON,
  };
  vm.createContext(ctx);
  vm.runInContext(`const bar = {key: null, gen: 0, queued: false};\n${HAND_OFF}\nthis.syncBar = syncBar;\nthis.api = {${HOST_READY}};`, ctx);
  return {ctx, attrs, calls, setFramed(on) { framed = on; if (on) attrs.add('data-wz-frame'); else attrs.delete('data-wz-frame'); }};
}
const settle = () => new Promise(r => setTimeout(r, 0));

test('the saved copy hands Search and New message to Wizard and hides its own top bar', async () => {
  const t = stage({saved: true});
  t.ctx.syncBar(); await settle();
  assert.equal(JSON.stringify(t.calls.at(-1).map(x => x.id)), '["search","compose"]');
  assert.ok(t.attrs.has('data-frame-head'), 'own top bar hidden (html[data-frame-head])');
});

test('before anything is painted Wizard gets nothing and nothing is hidden', async () => {
  const t = stage({});
  t.ctx.syncBar(); await settle();
  assert.equal(t.calls.at(-1), null);
  assert.ok(!t.attrs.has('data-frame-head'));
});

test('when Wizard stops drawing the header (full screen) Messenger shows its own again', async () => {
  const t = stage({ready: true});
  t.ctx.syncBar(); await settle();
  assert.ok(t.attrs.has('data-frame-head'));
  t.setFramed(false);
  t.ctx.syncBar(); await settle(); await settle();
  assert.ok(!t.attrs.has('data-frame-head'), 'stale frame mark cleared: its own top bar shows');
});

// authenticated() as unified.js has it, with stand-ins for what it calls; syncBar is a spy.
function answer({painted}) {
  const body = slice('    authenticated(owner', '    // Issue 912: Back works');
  let synced = 0;
  const noop = () => {};
  const ctx = {
    s: {ready: false, saved: true, tab: 'people', person: null, epoch: 1}, store: {lists: {people: [], groups: []}, seq: 5},
    savedOwner: '', readsDue: {}, document: {documentElement: {dataset: painted ? {inboxTab: 'all'} : {}}},
    window: {}, Promise,
    syncBar: () => { synced++; }, restore: noop, wipeCache: noop, saveReads: noop, loadContacts: noop, loadLabelCatalog: noop,
    outboxReplay: noop, flushReads: noop, catchUpSaved: () => true, resume: noop, openLinkedChat: () => false, openPerson: noop,
    freshen: noop, resumeLogin: noop, feed: noop, openFromHash: noop, shareTargets: noop, call: () => Promise.resolve({}), persist: noop,
    $: () => ({replaceChildren: noop}), split: {on: false}, relayout: noop, refreshAccounts: noop,
  };
  vm.createContext(ctx);
  vm.runInContext(`this.api = {\n${body}};`, ctx);
  ctx.api.authenticated('owner');
  return {ready: ctx.s.ready, synced: () => synced};
}

test('the box answering re-runs the hand-off even when the saved list is already painted', () => {
  const a = answer({painted: true});
  assert.equal(a.ready, true);
  assert.ok(a.synced() >= 1, 'syncBar() ran when the box answered over the painted saved copy');
});

// Under the browser boundary Wizard's title bar refuses every hand-off until WizardApp.ready() has its answer
// (app-client.js transportReady); the saved copy paints before that, and nothing sent the hand-off again.
test('a hand-off refused before Wizard answered ready() is sent again once it has', async () => {
  let connected = false;
  const t = stage({saved: true, shown: () => connected});
  t.ctx.syncBar(); await settle(); await settle();
  assert.ok(!t.attrs.has('data-frame-head'), 'refused: Messenger keeps its own bar');
  connected = true;
  t.ctx.api.hostReady(); await settle(); await settle();
  assert.equal(JSON.stringify(t.calls.at(-1).map(x => x.id)), '["search","compose"]');
  assert.ok(t.attrs.has('data-frame-head'), 'one header: Wizard\'s, own top bar hidden');
});

test('app.js tells Messenger once WizardApp.ready() answers', async () => {
  const app = fs.readFileSync(path.join(__dirname, '..', 'static', 'app.js'), 'utf8');
  const line = app.split('\n').find(l => l.includes('window.WizardApp.ready('));
  assert.ok(line, 'app.js calls WizardApp.ready');
  let told = 0, answer;
  const ctx = {Promise, window: {WizardApp: {ready: () => new Promise(r => { answer = r; })}, MessengerUnified: {hostReady() { told++; }}}};
  vm.createContext(ctx);
  vm.runInContext(line, ctx);
  await settle();
  assert.equal(told, 0, 'not before the answer');
  answer({hosted: true}); await settle();
  assert.equal(told, 1);
});
