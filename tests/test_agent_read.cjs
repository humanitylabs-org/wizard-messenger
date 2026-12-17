const test = require('node:test');
const assert = require('node:assert/strict');
const {agentWords, agentTheirs, agentMeaning, agentUntil} = require('../static/unified.js');
// Issue 895: the words for which kind of AI reads each side of a Wizard chat. Only these words, never a model name.

test('each class has its words', () => {
  assert.equal(agentWords({class: 'none'}), 'No agent');
  assert.equal(agentWords(null), 'No agent');
  assert.equal(agentWords({class: 'private', provider: 'Tinfoil'}), 'Private · Tinfoil');
  assert.equal(agentWords({class: 'cloud', provider: 'ChatGPT'}), 'Cloud agent · ChatGPT');
  assert.equal(agentWords({class: 'cloud', provider: ''}), 'Cloud agent');
});

test('an expiry shows its time, with the day when it is not today', () => {
  const now = new Date(2026, 11, 17, 9, 0).getTime();
  assert.match(agentWords({class: 'cloud', provider: 'Claude', until: new Date(2026, 11, 17, 18, 0).getTime() / 1000}, now), /^Cloud agent · Claude, until \D*\d/);
  assert.ok(!/until \w{3} /.test(agentUntil(new Date(2026, 11, 17, 18, 0).getTime() / 1000, now)));
  assert.match(agentUntil(new Date(2026, 11, 18, 18, 0).getTime() / 1000, now), /, until \S+ /);
  assert.equal(agentUntil(null, now), '');
});

test('the header shows the strictest class, naming who in a group', () => {
  assert.equal(agentTheirs({theirs: [], strictest: null}), null);
  assert.equal(agentTheirs({theirs: [{member: 'b', class: 'none'}], strictest: {class: 'none'}}), 'Their agent: No agent');
  const group = {theirs: [{member: 'a', class: 'none'}, {member: 'b', class: 'cloud', provider: 'ChatGPT'}, {member: 'c', class: 'private'}], strictest: {class: 'cloud', provider: 'ChatGPT'}};
  assert.equal(agentTheirs(group, {b: 'Alex'}), 'Cloud agent reads this chat (Alex)');
  assert.equal(agentTheirs({theirs: [{member: 'a', class: 'none'}, {member: 'b', class: 'none'}], strictest: {class: 'none'}}), 'Their agent: No agent');
});

test('the contact sheet says what it means', () => {
  assert.match(agentMeaning({class: 'cloud', provider: 'ChatGPT'}), /cloud service \(ChatGPT\)/);
  assert.match(agentMeaning({class: 'private'}), /Tinfoil/);
  assert.match(agentMeaning({class: 'none'}), /No AI/);
});
