const test = require('node:test');
const assert = require('node:assert/strict');
const {numberDigits, numberMatch} = require('../static/unified.js');
// Issue 539: a WhatsApp chat titled with a number (or by a name, with the number the box knows in accounts[].phone)
// is found by the full number typed in any common way, in Inbox search and the list filter.

const josh = {display_name: '+1 520-668-7550', identities: [{label: '+1 520-668-7550'}], accounts: [{network: 'whatsapp', value: 'lid-229021078028486', phone: '+1 520-668-7550'}]};
const named = {display_name: 'Josh', identities: [{label: 'Josh'}], accounts: [{network: 'whatsapp', value: 'lid-229021078028486', phone: '+1 520-668-7550'}]};

test('number queries are reduced to their digits', () => {
  assert.equal(numberDigits('+1 (520) 668-7550'), '15206687550');
  assert.equal(numberDigits('001 520 668 7550'), '15206687550');
  assert.equal(numberDigits('Josh'), '');
  assert.equal(numberDigits('+152****7550'), '');
  assert.equal(numberDigits('123'), '');
});

test('the full number in any common format finds the chat, also when a name titles it', () => {
  for (const q of ['+1 520-668-7550', '+15206687550', '520-668-7550', '(520) 668-7550', '5206687550', '520 668 7550', '0015206687550']) {
    assert.ok(numberMatch(q, josh), q);
    assert.ok(numberMatch(q, named), q);
  }
  assert.ok(!numberMatch('5206687551', josh));
  assert.ok(!numberMatch('Josh', josh)); // names are matched by the text rules, not here
  assert.ok(!numberMatch('7550', {display_name: '+152****7550', identities: []})); // a masked number is not a number
});
