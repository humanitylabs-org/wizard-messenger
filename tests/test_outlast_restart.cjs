// Issue 567: work that meets an app update (502/503/504, a dropped connection) waits it out with backoff for about a
// minute; anything else fails at once, and a failed media answer carries the box's own sentence when it gave one.
const test = require('node:test');
const assert = require('node:assert/strict');
const {outlastRestart, mediaError, RESTART_WAIT_MS} = require('../static/unified.js');

const clock = () => { let t = 0; const waits = []; return {now: () => t, sleep: async ms => { waits.push(ms); t += ms; }, waits}; };
const status = s => Object.assign(new Error('x'), {status: s});

test('a restart is waited out with backoff and the work then succeeds', async () => {
  const c = clock(); let n = 0;
  const got = await outlastRestart(async () => { if (++n < 5) throw n % 2 ? status(502) : new TypeError('Failed to fetch'); return 'ok'; }, c);
  assert.equal(got, 'ok');
  assert.deepEqual(c.waits, [500, 1000, 2000, 3000]);
});

test('Messenger staying away gives up after about a minute with the last error', async () => {
  const c = clock();
  await assert.rejects(outlastRestart(async () => { throw status(504); }, c), e => e.status === 504);
  assert.equal(c.waits.reduce((a, b) => a + b, 0), RESTART_WAIT_MS);
  assert.equal(RESTART_WAIT_MS, 60000);
});

test('a real answer (413, 404, a server_restarting code aside) is not retried', async () => {
  for (const s of [400, 404, 413, 500, 507]) {
    const c = clock(); let n = 0;
    await assert.rejects(outlastRestart(async () => { n++; throw status(s); }, c));
    assert.equal(n, 1, 'status ' + s);
  }
  const c = clock(); let n = 0;
  await assert.rejects(outlastRestart(async () => { if (++n === 1) throw Object.assign(new Error('r'), {code: 'server_restarting'}); throw status(404); }, c), e => e.status === 404);
  assert.equal(n, 2);
  const aborted = clock(); let m = 0;
  await assert.rejects(outlastRestart(async () => { m++; throw new DOMException('Aborted', 'AbortError'); }, aborted));
  assert.equal(m, 1);
});

test('mediaError keeps the box sentence and the status, and a gateway page only the status', async () => {
  const json = await mediaError(new Response(JSON.stringify({ok: false, error: {code: 'too_large', message: 'That file is too large to open here'}}), {status: 413}));
  assert.equal(json.message, 'That file is too large to open here'); assert.equal(json.status, 413); assert.equal(json.said, true);
  const page = await mediaError(new Response('<html><h1>502 Bad Gateway</h1></html>', {status: 502}));
  assert.equal(page.status, 502); assert.equal(page.said, false);
  assert.doesNotMatch(page.message, /502|media/);
});
