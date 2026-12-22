const test = require('node:test');
const assert = require('node:assert/strict');
const {stickerTrigger, wordEmoji, stickerMatches, dropTrigger, stickerBare} = require('../static/unified.js');
// Issue 906: the pure parts of sticker suggestions while typing (Telegram: an emoji; LINE: a word).

test('one emoji at the end of the draft asks for stickers', () => {
  assert.deepEqual(stickerTrigger('😂', 2), {kind: 'emoji', emoji: '😂', token: '😂', start: 0, end: 2});
  assert.equal(stickerTrigger('❤️').emoji, '❤️');
  assert.equal(stickerTrigger('👍🏽').emoji, '👍🏽'); // a skin tone is still one emoji
  assert.equal(stickerTrigger('👩‍❤️‍👨').emoji, '👩‍❤️‍👨'); // a ZWJ family is one emoji
  assert.equal(stickerTrigger('🇯🇵').emoji, '🇯🇵');
  assert.equal(stickerTrigger('😂 ').emoji, '😂', 'a trailing space still leaves one emoji in the draft');
});

test('two emoji, an emoji mid-draft, a selection elsewhere or digits ask for nothing', () => {
  assert.equal(stickerTrigger('😂😂'), null);
  assert.equal(stickerTrigger('😂 and 2'), null);
  assert.equal(stickerTrigger('😂 later', 2), null, 'caret after the emoji but words follow');
  assert.equal(stickerTrigger('😂 later', 8), null, 'two tokens: nothing (issue 940)');
  assert.equal(stickerTrigger('123'), null);
  assert.equal(stickerTrigger('#'), null);
  assert.equal(stickerTrigger(''), null);
  assert.equal(stickerTrigger('   '), null);
});

test('a word of two or more letters at the end asks for its emoji', () => {
  assert.deepEqual(stickerTrigger('love', 4), {kind: 'word', word: 'love', token: 'love', start: 0, end: 4});
  assert.equal(stickerTrigger('HAHA').word, 'haha');
  assert.equal(stickerTrigger('a'), null, 'one letter is not a word');
  assert.equal(stickerTrigger('love,'), null, 'punctuation ends the word');
  assert.equal(stickerTrigger('@ann'), null, 'a mention is not a word');
});

test('issue 940: only a draft that is nothing but one word or emoji asks for stickers', () => {
  assert.equal(stickerTrigger('love').kind, 'word');
  assert.equal(stickerTrigger('love').word, 'love');
  assert.equal(stickerTrigger('😂').kind, 'emoji');
  assert.deepEqual(stickerTrigger('  love ', 7), {kind: 'word', word: 'love', token: 'love', start: 2, end: 6});
  for (const v of ['I love', 'love you', 'this is so funny haha', 'ok 😂', "haha I love it, that's so funny and happy", '😂 love'])
    assert.equal(stickerTrigger(v), null, JSON.stringify(v));
  assert.equal(stickerTrigger('love', 2), null, 'caret inside the word');
  assert.equal(stickerTrigger('  love', 1), null, 'caret before the word');
});

const DATA = [['❤️', 'red heart', ['heart', 'love'], 0], ['😍', 'smiling face with heart-eyes', ['eye', 'love'], 0], ['😂', 'face with tears of joy', ['haha', 'lol'], 0],
  ['🇯🇵', 'flag: Japan', ['jp', 'flag'], 9], ['🫵', 'index pointing at the viewer', ['you', 'point'], 1]];

test('a word maps to the emoji whose keywords hold it exactly', () => {
  assert.deepEqual(wordEmoji(DATA, 'love'), ['❤️', '😍']);
  assert.deepEqual(wordEmoji(DATA, 'Haha'), ['😂']);
  assert.deepEqual(wordEmoji(DATA, 'lov'), [], 'no prefix matches');
  assert.deepEqual(wordEmoji(DATA, 'jp'), [], 'flags never match a word');
  assert.deepEqual(wordEmoji(DATA, 'you'), [], 'pronouns never match');
  assert.deepEqual(wordEmoji(null, 'love'), [], 'no emoji data yet: nothing');
});

const st = (id, emoji) => ({id, emoji});
const LIB = {recent: [st('r1', '😂'), st('r2', '😀')], favorites: [st('f1', '❤'), st('r1', '😂')], packs: [[st('p1', '❤️'), st('p2', '😂')], undefined, [st('p3', '😍')]]};

test('matches come recent first, then favourites, then packs, each sticker once', () => {
  assert.deepEqual(stickerMatches(LIB, ['😂']).map(s => s.id), ['r1', 'p2']);
  assert.deepEqual(stickerMatches(LIB, ['❤️', '😍']).map(s => s.id), ['f1', 'p1', 'p3'], 'variation selectors ignored');
  assert.deepEqual(stickerMatches(LIB, ['😂', '😀', '❤️'], 2).map(s => s.id), ['r1', 'r2'], 'capped');
  assert.deepEqual(stickerMatches(null, ['😂']), [], 'no library: nothing');
  assert.deepEqual(stickerMatches(LIB, []), []);
  assert.equal(stickerBare('👍🏽'), stickerBare('👍'), 'skin tones ignored');
});

test('sending takes the trigger out of the draft and keeps the rest', () => {
  assert.deepEqual(dropTrigger('ha 😂', {token: '😂', start: 3, end: 5}), {value: 'ha', caret: 2});
  assert.deepEqual(dropTrigger('  love ', stickerTrigger('  love ')), {value: '', caret: 0}, 'only spaces left: an empty box');
  assert.deepEqual(dropTrigger('😂', stickerTrigger('😂')), {value: '', caret: 0});
  assert.deepEqual(dropTrigger('I love', {token: 'love', start: 2, end: 6}), {value: 'I', caret: 1});
  assert.deepEqual(dropTrigger('changed', {token: 'love', start: 2, end: 6}), {value: 'changed', caret: 7}, 'a draft that changed meanwhile stays');
});
