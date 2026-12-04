const test = require('node:test');
const assert = require('node:assert/strict');
const {firstFrameWanted} = require('../static/unified.js');
const unified = require('../static/unified.js');
// Issue 598: opening a LINE chat restarted the Android phone app. LINE videos carry no thumbnail, so the phone app no
// longer decodes a first frame for them. Issue 623: the plain placeholders after a restart are gone.
const APP = 'Mozilla/5.0 (Linux; Android 15; SM-S938B; wv) Chrome/131.0.0.0 Mobile Safari/537.36 WizardOS-Android/0.10.101';

test('first frame: drawn in browsers and for videos with a thumbnail, never for thumbless ones in the phone app', () => {
  assert.equal(firstFrameWanted(APP, ''), false);
  assert.equal(firstFrameWanted(APP, undefined), false);
  assert.equal(firstFrameWanted(APP, 'mxc://thumb'), true, 'a thumbnail is a picture, not a decode');
  assert.equal(firstFrameWanted('Mozilla/5.0 (Linux; Android 15) Chrome/131 Mobile Safari/537.36', ''), true, 'a phone browser keeps issue 443');
  assert.equal(firstFrameWanted('', ''), true);
});

test('issue 623: no plain-placeholder guard is left', () => {
  for (const gone of ['plainAfterStart', 'plainMediaLabel', 'PLAIN_MS']) assert.equal(unified[gone], undefined, gone);
});
