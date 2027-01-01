// Issue 977: what stands under a voice note in the chat and in the hold menu's preview card.
const test = require('node:test');
const assert = require('node:assert/strict');
const {transcriptShows} = require('../static/unified.js');

test('the box transcribes by itself: a quiet line, never a button', () => {
  for (const state of ['running', 'retry']) for (const peek of [false, true]) assert.equal(transcriptShows({auto_transcript: true, transcript_state: state}, peek), 'running');
  assert.equal(transcriptShows({auto_transcript: true}, false), 'waiting'); // an older note, asked for once it is on screen
  assert.equal(transcriptShows({transcript: 'hi', transcript_state: 'failed'}, true), 'text');
});

test('the button only after a failure, or on a box that cannot', () => {
  assert.equal(transcriptShows({auto_transcript: true, transcript_state: 'failed'}, false), 'failed');
  assert.equal(transcriptShows({}, false), 'button');
  assert.equal(transcriptShows({auto_transcript: true}, false, true), 'button'); // the box could not be asked
  assert.equal(transcriptShows({pending: true}, false), '');
});

test('the preview card says the same as the chat, except under other audio files', () => {
  const voice = {media: {voice: true}};
  assert.equal(transcriptShows({...voice, auto_transcript: true}, true), 'waiting'); // issue 986: never just nothing
  assert.equal(transcriptShows({...voice, transcript_state: 'failed'}, true), 'failed');
  assert.equal(transcriptShows(voice, true), 'button');
  assert.equal(transcriptShows({media: {filename: 'audio.m4a'}, auto_transcript: true}, true), 'waiting'); // LINE marks no recording
  assert.equal(transcriptShows({media: {filename: 'song.mp3'}}, true), '');
});
