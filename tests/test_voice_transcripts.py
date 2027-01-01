"""Issue 977: voice notes transcribe themselves on arrival (voice_transcripts.py), through the Agent Service only."""
import json, os, tempfile, threading, time, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import URLError

import voice_transcripts as vt
from unified import Blob, UnifiedInbox

TOKEN = {'MESSENGER_AGENT_INBOX_TOKEN': 'messenger-' + 't' * 40}
NOTE = {'mxc': 'mxc://messenger.internal/a', 'mime': 'audio/ogg', 'voice': True, 'duration': 3000}
now = lambda: int(time.time() * 1000)


class ArrivalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, TOKEN); env.start(); self.addCleanup(env.stop)
        engine = Mock(); engine.status.return_value = {'state': 'locked'}
        self.inbox = UnifiedInbox(self.tmp.name, engine)
        self.store, self.auto = self.inbox.store, self.inbox.transcripts
        self.chat = self.store.identity('whatsapp', '!a', 'Alice')
        audio = Path(self.tmp.name) / 'note.ogg'; audio.write_bytes(b'OggS-voice')
        self.inbox.media = Mock(return_value=Blob(audio, 'audio/ogg'))
        self.auto.listen = Mock(return_value='see you at five')

    def add(self, key, media=NOTE, outgoing=False, stamp=None, identity=None, **k):
        self.store.add_message(key, identity or self.chat, 'Alice', outgoing, '', stamp or now(), msgtype='m.audio', media=media, **k)

    def state(self, key):
        m = self.store.message(key)
        return m['transcript'], m['transcript_state'], m['transcript_error']

    def work(self):
        while (key := self.auto.claim()):
            self.auto.run(key)

    def test_new_note_is_transcribed_and_the_feed_carries_each_step(self):
        self.add('$v')
        row = self.store.since(0)[0][0]
        self.assertEqual((row['transcript_state'], row['auto_transcript']), ('running', True))
        before = self.store.seq
        self.work()
        self.assertEqual(self.state('$v'), ('see you at five', None, None))
        self.assertEqual(self.store.since(before)[0][0]['transcript'], 'see you at five')
        self.auto.listen.assert_called_once_with(b'OggS-voice', 'audio/ogg')

    def test_it_is_tidied_like_a_tapped_one(self):
        self.inbox.transcript_complete = lambda model, system, raw: 'See you at five.'
        self.add('$v'); self.work()
        self.assertEqual(self.state('$v')[0], 'See you at five.')

    def test_sent_notes_and_groups_too(self):
        self.add('$mine', outgoing=True)
        self.add('$group', identity=self.store.identity('signal', '!g', 'Family', kind='group'))
        self.work()
        self.assertEqual([self.state(k)[0] for k in ('$mine', '$group')], ['see you at five'] * 2)

    def test_old_notes_wait_until_they_are_on_screen_and_songs_keep_the_button(self):
        self.add('$old', stamp=now() - 30 * 86400000)
        self.add('$song', media={'mxc': 'mxc://messenger.internal/s', 'mime': 'audio/mpeg', 'filename': 'song.mp3'})
        self.assertIsNone(self.auto.claim())
        shown = self.inbox.dispatch('POST', '/api/unified/messages/%24old/transcribe', {})['message']
        self.assertEqual(shown['transcript_state'], 'running')
        song = self.inbox.dispatch('POST', '/api/unified/messages/%24song/transcribe', {})['message']
        self.assertEqual((song['transcript_state'], 'auto_transcript' in song), (None, False))
        self.work()
        self.assertEqual(self.state('$old')[0], 'see you at five')

    def test_one_automatic_retry_then_the_button_and_never_again_by_itself(self):
        self.auto.listen.side_effect = OSError('down')
        self.add('$v')
        self.auto.run(self.auto.claim())
        self.assertEqual(self.state('$v')[1], 'retry')
        self.assertIsNone(self.auto.claim())  # not before RETRY_AFTER
        self.auto.due.clear()
        self.auto.run(self.auto.claim())
        self.assertEqual(self.state('$v'), (None, 'failed', 'Could not transcribe'))
        self.inbox.dispatch('POST', '/api/unified/messages/%24v/transcribe', {})  # the chat is opened
        self.assertIsNone(self.auto.claim())
        self.assertEqual(self.auto.listen.call_count, 2)
        # The owner's tap saves through the usual route and clears the failure.
        self.inbox.dispatch('POST', '/api/unified/messages/%24v/transcript', {'text': 'hello'})
        self.assertEqual(self.state('$v'), ('hello', None, None))

    def test_no_speech_and_too_big_are_not_tried_again(self):
        self.auto.listen.side_effect = vt.Refused(vt.NO_SPEECH)
        self.add('$quiet'); self.work()
        self.assertEqual(self.state('$quiet')[1:], ('failed', 'No speech found'))
        self.auto.listen.reset_mock()
        self.add('$big', media=dict(NOTE, size=26 * 1048576)); self.work()
        self.assertEqual(self.state('$big')[1:], ('failed', 'Voice note is larger than 25 MB'))
        self.auto.listen.assert_not_called()

    def test_a_box_that_cannot_keeps_the_button_and_sends_nothing(self):
        self.auto.listen.side_effect = vt.Unavailable()
        self.add('$v'); self.add('$w')
        self.work()
        self.assertEqual([self.state('$v'), self.state('$w')], [(None, None, None)] * 2)
        self.assertNotIn('auto_transcript', self.inbox.row('$v'))
        self.add('$later')
        self.assertIsNone(self.auto.claim())
        self.assertEqual(self.auto.listen.call_count, 1)

    def back(self):
        self.auto.off_until = 0
        self.auto.listen.side_effect = None

    def test_an_unreachable_agent_service_uses_up_no_try_and_the_note_is_done_once_it_answers(self):
        self.auto.listen.side_effect = vt.Unreachable()
        self.add('$v')
        self.work()
        self.assertEqual(self.state('$v'), (None, None, None))
        self.add('$during')  # comes in while nobody can be asked
        self.assertEqual(self.state('$during'), (None, None, None))
        for _ in range(3):  # still gone: asked again each time, never given up, never marked
            self.auto.off_until = 0; self.work()
        self.assertEqual(self.state('$v'), (None, None, None))
        self.back(); self.work()
        self.assertEqual([self.state(k)[0] for k in ('$v', '$during')], ['see you at five'] * 2)

    def test_it_asks_an_unreachable_service_again_soon_and_one_that_cannot_rarely(self):
        self.add('$v')
        for error, wait in ((vt.Unreachable(), vt.UNREACHABLE_FOR), (vt.Unavailable(status=409), vt.OFF_FOR)):
            self.auto.off_until = 0; self.auto.listen.side_effect = error
            self.auto.run(self.auto.claim())
            self.assertAlmostEqual(self.auto.off_until - time.monotonic(), wait, delta=5)

    def test_notes_from_before_this_box_could_are_caught_up_at_the_start(self):
        with patch.object(self.store, 'transcribes', lambda: False):
            self.add('$missed'); self.add('$older', stamp=now() - 2 * 86400000); self.add('$old', stamp=now() - 4 * 86400000)
            self.add('$song', media={'mxc': 'mxc://messenger.internal/s', 'mime': 'audio/mpeg', 'filename': 'song.mp3'})
        self.assertIsNone(self.auto.claim(short=True))  # one worker asks with one note first
        self.auto.run(self.auto.claim())
        self.assertEqual(self.state('$missed')[0], 'see you at five')
        self.assertEqual(self.state('$older')[1], 'running')  # the box answered: now the rest is queued
        self.work()
        self.assertEqual([self.state(k)[0] for k in ('$older', '$old', '$song')], ['see you at five', None, None])

    def test_a_note_the_other_worker_lost_meanwhile_is_not_forgotten(self):
        self.add('$a'); self.add('$b')
        def listen(data, mime):  # while $b is being read, the other worker finds the box gone with $a
            self.auto.listen = Mock(side_effect=vt.Unreachable())
            self.auto.run('$a')
            return 'see you at five'
        self.auto.listen = listen
        self.auto.run('$b')
        self.assertEqual([self.state(k)[0] for k in ('$a', '$b')], [None, 'see you at five'])
        self.auto.listen = Mock(return_value='see you at five'); self.back(); self.work()
        self.assertEqual(self.state('$a')[0], 'see you at five')

    def test_more_missed_notes_than_one_look_finds(self):
        with patch.object(self.store, 'transcribes', lambda: False):
            for n in range(205):
                self.add('$n%d' % n, stamp=now() - n * 1000)
        self.work()
        self.assertEqual(self.store.transcripts_missed(), [])
        self.assertEqual(self.state('$n204')[0], 'see you at five')

    def test_trouble_while_catching_up_never_marks_a_note_that_is_done(self):
        self.add('$v')
        with patch.object(self.auto, 'catch_up', side_effect=OSError('busy')), self.assertRaises(OSError):
            self.auto.run(self.auto.claim())
        self.assertEqual((self.state('$v'), self.auto.busy), (('see you at five', None, None), set()))

    def test_a_start_says_whether_this_box_can_ask(self):
        stop = threading.Event(); stop.set()
        with patch('builtins.print') as out:
            self.auto.start(stop)
            with patch.dict(os.environ, {'MESSENGER_AGENT_INBOX_TOKEN': ''}):
                self.auto.start(stop)
        self.assertEqual([c.args[0] for c in out.call_args_list], [
            'messenger: voice transcripts: on', 'messenger: voice transcripts: off, this box gave no Agent Service token'])

    def test_a_missed_note_is_tried_twice_when_the_speech_service_fails(self):
        with patch.object(self.store, 'transcribes', lambda: False):
            self.add('$missed')
        self.auto.listen.side_effect = vt.Broken('no', 503)
        self.work(); self.assertEqual(self.auto.listen.call_count, 1)
        self.auto.due.clear(); self.work(); self.auto.due.clear(); self.work()
        self.assertEqual((self.auto.listen.call_count, self.state('$missed')), (2, (None, None, None)))

    def test_notes_the_old_version_gave_up_on_get_one_more_chance_once(self):
        self.add('$burned'); self.store.transcript_mark('$burned', 'failed', vt.FAILED)
        self.add('$quiet'); self.store.transcript_mark('$quiet', 'failed', vt.NO_SPEECH)
        self.auto.forgive(); self.work()
        self.assertEqual((self.state('$burned')[0], self.state('$quiet')[1:]), ('see you at five', ('failed', vt.NO_SPEECH)))
        self.add('$later'); self.store.transcript_mark('$later', 'failed', vt.FAILED)
        self.auto.forgive()
        self.assertEqual(self.state('$later')[1], 'failed')

    def test_one_log_line_per_attempt_and_never_the_words(self):
        with patch('builtins.print') as out:
            self.add('$ok'); self.work()
            self.auto.listen.side_effect = vt.Broken('speech-to-text answered 503', 503)
            self.add('$bad'); self.work(); self.auto.due.clear(); self.work()
            self.auto.listen.side_effect = vt.Unreachable()
            self.add('$gone'); self.work()
        self.assertEqual([c.args[0] for c in out.call_args_list], [
            'messenger: voice transcript $ok: done, status 200',
            'messenger: voice transcript $bad: retry, status 503 (Broken)',
            'messenger: voice transcript $bad: failed, status 503 (Broken)',
            'messenger: voice transcript $gone: waiting, status none (the Agent Service could not be reached)'])

    def test_a_worker_says_once_why_it_is_stuck(self):
        stop = threading.Event()
        self.auto.claim = Mock(side_effect=[OSError('x'), OSError('x'), None])
        with patch('builtins.print') as out, patch.object(stop, 'wait', lambda _: self.auto.claim.call_count == 3 and stop.set()):
            self.auto.work(stop, False)
        self.assertEqual([c.args[0] for c in out.call_args_list], ['messenger: voice transcripts: OSError'])

    def test_no_token_marks_nothing(self):
        with patch.dict(os.environ, {'MESSENGER_AGENT_INBOX_TOKEN': ''}):
            self.add('$v')
            self.assertEqual(self.state('$v'), (None, None, None))

    def test_a_long_note_never_holds_up_a_short_one(self):
        self.add('$long1', media=dict(NOTE, duration=540000)); self.add('$long2', media=dict(NOTE, duration=540000))
        self.assertIsNone(self.auto.claim(short=True))
        self.assertTrue(self.auto.claim())
        self.add('$short')
        self.assertEqual(self.auto.claim(short=True), '$short')

    def test_a_restart_picks_up_what_was_running(self):
        self.add('$v'); self.auto.claim()
        self.assertEqual(vt.AutoTranscripts(self.inbox).claim(), '$v')

    def test_a_deleted_note_is_left_alone(self):
        self.add('$v'); self.store.redact('$v')
        self.assertIsNone(self.auto.claim())
        self.assertEqual(self.state('$v'), (None, None, None))

    def test_a_bridge_placeholder_that_becomes_the_note(self):
        self.store.add_message('$p', self.chat, 'Alice', False, 'Waiting for this message', now())
        self.assertIsNone(self.auto.claim())
        self.store.add_message('$p', self.chat, 'Alice', False, '', now(), msgtype='m.audio', media=NOTE)
        self.assertEqual(self.auto.claim(), '$p')

    def test_the_workers_do_it_with_nothing_open(self):
        stop = threading.Event(); self.addCleanup(stop.set)
        self.auto.start(stop)
        self.add('$v')
        until = time.time() + 10
        while not self.state('$v')[0] and time.time() < until:
            time.sleep(0.05)
        self.assertEqual(self.state('$v')[0], 'see you at five')

    def test_only_the_owner_can_ask_for_one(self):
        from permissions import capability_for
        self.assertIsNone(capability_for('POST', '/api/unified/messages/$v/transcribe'))

    def test_which_audio_is_a_voice_note(self):
        file = {'mxc': 'mxc://a/b', 'mime': 'audio/mp4', 'filename': 'audio.m4a'}
        self.assertTrue(vt.is_voice_note('line', 'm.audio', file))       # LINE's bridge doesn't mark them
        self.assertFalse(vt.is_voice_note('whatsapp', 'm.audio', file))  # WhatsApp's does: this is a file
        self.assertFalse(vt.is_voice_note('line', 'm.audio', dict(file, mime='audio/mpeg')))
        self.assertTrue(vt.is_voice_note('whatsapp', 'm.audio', NOTE))
        self.assertFalse(vt.is_voice_note('whatsapp', 'm.file', NOTE))
        self.assertFalse(vt.is_voice_note('whatsapp', 'm.audio', None))


class AgentServiceTests(unittest.TestCase):
    """speech_to_text against a real local HTTP server that answers as the Agent Service does."""
    def setUp(self):
        self.answers, self.seen = [], []
        test = self

        class Service(BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def reply(self):
                body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
                test.seen.append((self.command, self.path, self.headers.get('Authorization'), self.headers.get('Content-Type'), body))
                status, value = test.answers.pop(0)
                data = json.dumps(value).encode()
                self.send_response(status); self.send_header('Content-Length', str(len(data))); self.end_headers(); self.wfile.write(data)
            do_GET = do_POST = reply
        server = ThreadingHTTPServer(('127.0.0.1', 0), Service)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        env = patch.dict(os.environ, dict(TOKEN, MESSENGER_AGENT_SERVICE='http://127.0.0.1:%d' % server.server_address[1]))
        env.start(); self.addCleanup(env.stop)

    def test_the_words_come_back_through_the_one_route(self):
        self.answers = [(200, {'text': ' hello there '})]
        self.assertEqual(vt.speech_to_text(b'abc', 'audio/ogg'), 'hello there')
        self.assertEqual(self.seen, [('POST', '/wizard/voice/transcribe', 'Bearer ' + TOKEN['MESSENGER_AGENT_INBOX_TOKEN'], 'audio/ogg', b'abc')])

    def test_a_long_note_is_followed(self):
        poll = '/wizard/voice/transcribe/jobs/' + 'a' * 32
        self.answers = [(202, {'poll': poll}), (202, {'poll': poll}), (200, {'text': 'nine minutes'})]
        self.assertEqual(vt.speech_to_text(b'abc', 'audio/ogg'), 'nine minutes')
        self.assertEqual([x[1] for x in self.seen][1:], [poll, poll])

    def test_what_each_refusal_means(self):
        for status, value, error in ((403, {}, vt.Unavailable), (404, {}, vt.Unavailable), (401, {}, vt.Unavailable),
                                     (409, {'error': 'transcriber_not_private'}, vt.Unavailable), (415, {}, vt.Refused),
                                     (200, {'text': '', 'no_speech': True}, vt.Refused), (503, {'error': 'transcriber_unavailable'}, vt.Broken),
                                     (502, {'error': 'voice_failed'}, vt.Broken), (502, {}, vt.Unreachable), (503, {}, vt.Unreachable),
                                     (202, {'poll': 'http://elsewhere/'}, ValueError)):
            self.answers = [(status, value)]
            with self.assertRaises(error, msg=status) as raised:
                vt.speech_to_text(b'abc', 'audio/ogg')
            self.assertEqual(raised.exception.status, status)

    def test_nobody_at_the_address_is_unreachable(self):
        for at in ('http://127.0.0.1:9', 'http://no-such-service.invalid:8787'):
            with patch.dict(os.environ, {'MESSENGER_AGENT_SERVICE': at}), self.assertRaises(vt.Unreachable, msg=at):
                vt.speech_to_text(b'abc', 'audio/ogg')

    def test_a_connection_cut_halfway_is_an_ordinary_failure(self):
        for cut in (BrokenPipeError(), ConnectionResetError()):
            with patch.object(vt._OPENER, 'open', side_effect=URLError(cut)), self.assertRaises(URLError):
                vt.speech_to_text(b'abc', 'audio/ogg')


if __name__ == '__main__':
    unittest.main()
