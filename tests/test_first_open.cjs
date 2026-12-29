// Issue 966: which empty inbox shows, the version as people read it, and each network's "how it connects" line.
const test = require('node:test'), assert = require('node:assert/strict'), fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const {emptyInbox, versionText} = require('../static/unified.js');
const listing = JSON.parse(fs.readFileSync(path.join(__dirname, '../listing/listing.json'), 'utf8'));
const p = (state, logins = []) => ({state, logins});

test('the first-open screen shows only while no account is connected', () => {
  assert.equal(emptyInbox({providers: [p('not_configured'), p('disconnected'), p('unsupported')]}), 'first');
  assert.equal(emptyInbox({providers: [p('not_configured'), p('connected')]}), 'connected');
  assert.equal(emptyInbox({providers: [p('degraded', [{id: 'x'}])]}), 'connected', 'signed out is still an account');
});
test('a bridge that is not answering may still hold an account that was here', () => {
  assert.equal(emptyInbox({providers: [p('unavailable')], had: true}), 'connected');
  assert.equal(emptyInbox({providers: [p('unavailable')]}), 'first');
  assert.equal(emptyInbox({providers: [p('disconnected')], had: true}), 'first', 'disconnected by the owner');
});
test('not knowing the accounts is waiting first, then the plain sentence', () => {
  assert.equal(emptyInbox({providers: null, asked: false}), 'wait');
  assert.equal(emptyInbox({providers: null}), 'plain');
  assert.equal(emptyInbox({providers: []}), 'plain');
});
test('version', () => {
  assert.equal(versionText('0.2.0-unified.16.309'), '0.2.0 (309)');
  assert.equal(versionText('1.4.0'), '1.4.0'); assert.equal(versionText(''), '');
});

const ctx = {document: {}, navigator: {}}; ctx.window = ctx;
vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../static/connectors.js'), 'utf8'), ctx);
const how = ctx.MessengerConnectors.howLine;
const ids = {WhatsApp: 'whatsapp', Telegram: 'telegram', Signal: 'signal', LINE: 'line'};
test('a computer reads the listing, and a phone is never told to scan its own screen', () => {
  for (const {name, how: words} of listing.connect) {
    const provider = {network: ids[name] || 'other', label: name};
    assert.equal(how(provider, listing.connect, false), words);
    const phone = how(provider, listing.connect, true);
    assert.ok(phone && !/scan/i.test(phone), name + ': ' + phone);
  }
  assert.equal(how({network: 'whatsapp', label: 'WhatsApp'}, listing.connect, true), 'Link on this phone');
});
test('Telegram without app keys says the key comes first', () => {
  assert.match(how({network: 'telegram', label: 'Telegram', needs_keys: true}, listing.connect, false), /app key first/);
});
