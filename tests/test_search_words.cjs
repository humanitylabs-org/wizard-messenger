// Issue 979: which words a search looks for, where they are in a text, and the line shown around the first one. The same
// rule as the box's (readiness/search.py query_terms, tests/test_history_search.py).
const test = require('node:test'), assert = require('node:assert/strict');
const {searchTerms, foundSpans, foundCut, fetchOlder} = require('../static/unified.js');
const words = (text, query) => foundSpans(text, searchTerms(query)).spans.map(([a, b]) => text.slice(a, b));

test('a word is found from its start, whatever its case and accents', () => {
  assert.deepEqual(words('Meet me: the MEETINGS, not a schmeet', 'meet'), ['Meet', 'MEET']);
  assert.deepEqual(words('The café and the cafe\u0301s', 'CAFE'), ['café', 'cafe\u0301']);
  assert.deepEqual(words('Lease_agreement.pdf', 'agree'), ['agree']);
  assert.deepEqual(words('nothing here', '?!'), []);
  assert.deepEqual(searchTerms('meet MEET, méet').map(t => t.word), ['meet']);
});
test('text without spaces and emoji are found anywhere', () => {
  assert.deepEqual(words('เมื่อวานผมกินข้าวผัด', 'กิน'), ['กิน']);
  assert.deepEqual(words('明日は東京へ', '東京'), ['東京']);
  assert.deepEqual(words('yes🎉🎉', '🎉\ufe0f'), ['🎉🎉']);
});
test('which words were found, overlaps merged', () => {
  const {spans, hits} = foundSpans('meeting room', searchTerms('meet meeting lunch'));
  assert.deepEqual(spans, [[0, 7]]); assert.deepEqual([...hits].sort(), ['meet', 'meeting']);
});
test('a long message is cut to the line around its first match', () => {
  const long = 'word '.repeat(40) + 'pelican at the harbour';
  assert.equal(foundCut(long, searchTerms('pelican')), '…word word word word word pelican at the harbour');
  assert.equal(foundCut('a pelican\n\nhere', searchTerms('pelican')), 'a pelican here');
});
test('two loads of the same page add it once and never move back', async () => {
  const t = {messages: [{id: 'c'}], has_more: true, next_cursor: 'one'}, answers = [];
  const call = () => new Promise(ok => answers.push(ok)), small = fetchOlder(t, 'p', call), big = fetchOlder(t, 'p', call, '', 600);
  answers[1]({messages: [{id: 'a'}, {id: 'b'}], has_more: true, next_cursor: 'two'}); await big;
  answers[0]({messages: [{id: 'b'}], has_more: true, next_cursor: 'late'}); assert.equal(await small, true);
  assert.deepEqual(t.messages.map(m => m.id), ['a', 'b', 'c']); assert.equal(t.next_cursor, 'two');
});
