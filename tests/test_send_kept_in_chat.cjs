// Issue 934: a send still on its way (a photo with its caption, or any send this phone doesn't keep in the outbox) stays
// in the chat when the chat is replaced by the box's fresh copy (opening it again, a resync), turns into the sent
// message in place, and a failed one keeps Retry and Discard there too.
const assert = require('assert/strict');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const source = fs.readFileSync(path.join(__dirname, '../static/unified.js'), 'utf8');
const {sendReason} = require('../static/unified.js');
const queue = source.slice(source.indexOf('  async function archiveVoiceOriginal('), source.indexOf('  // A send Messenger refused'));
assert.ok(queue.includes('function queueSend(') && queue.includes('function outboxAdopt('), 'queue slice found');

function sandbox() {
  const answers = [], asked = [];
  const store = {threads: {p1: {person: {identities: [{network: 'whatsapp'}]}, messages: [{id: '$old', original: 'earlier', timestamp: 1}]}}, pending: 0};
  const ctx = vm.createContext({
    Blob, Uint8Array, URLSearchParams, Promise, Error, TypeError, Math, Date, String, Object, Number, setTimeout, clearTimeout, console,
    uid: () => Math.random().toString(36).slice(2), hold() {}, paintThread() {}, toast() {}, sendReason,
    navigator: {onLine: true}, WizardApp: {capture: {ack: async () => {}}},
    csrf: () => 'token', Response,
    fetch: async url => { if (url.includes('/upload?')) return new Response(JSON.stringify({ok: true, result: {upload_id: 'up1'}})); throw new Error('unexpected ' + url); },
    ask: async q => { asked.push(q.title); return true; },
    // The send's answer is held until the test gives it.
    call: () => new Promise((ok, no) => answers.push({ok, no})),
    mergeMessages(pid, rows) { const t = store.threads[pid]; for (const r of rows) { const i = t.messages.findIndex(x => x.client_id === r.client_id); if (i >= 0) t.messages[i] = r; else t.messages.push(r); } },
    store, s: {person: 'p1'},
  });
  vm.runInContext(queue + '\nglobalThis.queueSend = queueSend; globalThis.queues = queues; globalThis.outboxAdopt = outboxAdopt;', ctx);
  return {ctx, store, answers, asked};
}
const tick = () => new Promise(r => setTimeout(r, 0));
const reached = async answers => { for (let i = 0; i < 200 && !answers.length; i++) await tick(); assert.ok(answers.length, 'the send reached the box'); };
// What opening the chat again does: the box's copy replaces the chat, then its unsent sends are put back.
const reopen = (ctx, store, rows) => { store.threads.p1 = {person: store.threads.p1.person, messages: rows}; ctx.outboxAdopt('p1'); };

(async () => {
  // 1. A photo with a caption: the chat is replaced while it goes; it stays, then becomes the sent message in place.
  {
    const {ctx, store, answers} = sandbox();
    ctx.queueSend('p1', {text: 'Look at this', photo: {url: 'blob:photo', w: 4, h: 3, blob: new Blob([new Uint8Array([1])])}});
    const m = store.threads.p1.messages.at(-1);
    assert.equal(m.pending, true); assert.equal(m.msgtype, 'm.image'); assert.equal(m.local, 'blob:photo');
    await reached(answers);
    reopen(ctx, store, [{id: '$old', original: 'earlier', timestamp: 1}]);
    assert.ok(store.threads.p1.messages.includes(m), 'the sending photo is still in the replaced chat');
    reopen(ctx, store, [{id: '$old', original: 'earlier', timestamp: 1}]);
    assert.equal(store.threads.p1.messages.filter(x => x === m).length, 1, 'put back once, never twice');
    answers[0].ok({message: {id: '$sent', client_id: m.client_id, original: 'Look at this', msgtype: 'm.image', outgoing: true, timestamp: 2}});
    await ctx.queues.p1;
    assert.deepEqual(store.threads.p1.messages.map(x => x.id), ['$old', '$sent'], 'turned into the sent message in place');
    reopen(ctx, store, [{id: '$old', original: 'earlier', timestamp: 1}, {id: '$sent', client_id: m.client_id, timestamp: 2}]);
    assert.ok(!store.threads.p1.messages.includes(m), 'once sent, the sending copy never comes back');
    assert.equal(store.pending, 0);
  }
  // 2. The box's copy already has the send (it synced before the answer): no second bubble.
  {
    const {ctx, store, answers} = sandbox();
    ctx.queueSend('p1', {text: 'Hi', photo: {url: 'blob:p', w: 1, h: 1, blob: new Blob([new Uint8Array([1])])}});
    const m = store.threads.p1.messages.at(-1);
    await reached(answers);
    reopen(ctx, store, [{id: '$s', client_id: m.client_id, timestamp: 2}]);
    assert.deepEqual(store.threads.p1.messages.map(x => x.id), ['$s'], 'no second copy beside the synced row');
    answers[0].ok({}); await ctx.queues.p1;
  }
  // 3. A photo send that fails stays with Retry and Discard, also after the chat is replaced; Discard removes it.
  {
    const {ctx, store, answers, asked} = sandbox();
    ctx.queueSend('p1', {text: 'Fails', photo: {url: 'blob:f', w: 1, h: 1, blob: new Blob([new Uint8Array([1])])}});
    const m = store.threads.p1.messages.at(-1);
    await reached(answers);
    answers[0].no(Object.assign(new Error('The network refused it'), {status: 500}));
    await ctx.queues.p1;
    assert.ok(m.failed, 'shows as not sent'); assert.equal(typeof m.retry, 'function'); assert.equal(typeof m.discard, 'function');
    reopen(ctx, store, [{id: '$old', timestamp: 1}]);
    assert.ok(store.threads.p1.messages.includes(m), 'the failed send stays in the replaced chat');
    await m.discard();
    assert.deepEqual(asked, ['Discard this message?']);
    assert.ok(!store.threads.p1.messages.includes(m), 'discarded');
    reopen(ctx, store, [{id: '$old', timestamp: 1}]);
    assert.ok(!store.threads.p1.messages.includes(m), 'a discarded send never comes back');
  }
  // 4. A send Messenger refused goes back into the box: it leaves the chat as it is now (the replaced copy too).
  {
    const {ctx, store, answers} = sandbox();
    ctx.queueSend('p1', {text: 'Back', photo: {url: 'blob:b', w: 1, h: 1, blob: new Blob([new Uint8Array([1])])}, onFailure: () => true});
    const m = store.threads.p1.messages.at(-1);
    await reached(answers);
    reopen(ctx, store, [{id: '$old', timestamp: 1}]);
    answers[0].no(Object.assign(new Error('Refused'), {status: 400}));
    await ctx.queues.p1;
    assert.ok(!store.threads.p1.messages.includes(m), 'left the current chat');
    reopen(ctx, store, [{id: '$old', timestamp: 1}]);
    assert.ok(!store.threads.p1.messages.includes(m), 'and is not put back');
  }
  console.log('sends stay in the chat: ok');
})().catch(e => { console.error(e); process.exitCode = 1; });
