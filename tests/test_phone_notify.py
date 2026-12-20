"""Messages on the phone (issue 308, on for everyone: the switch was removed).

A real UnifiedInbox ingests synthetic live messages; a local stand-in for the Notifications app's MCP front records
each `notify` tools/call the way the real one receives it (title, message, priority, link, app).
"""
import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import Mock

import phone_notify
from engine import EngineError
from unified import UnifiedInbox

BASE = 'https://box.example.ts.net/messenger/'
ME = '@telegram_1:messenger.internal'


class FakeNotifications:
    """Answers tools/call notify like the Notifications app's MCP front (JSON-RPC result, content text)."""

    def __init__(self, fail=False):
        self.calls = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)))
                outer.calls.append(body)
                if fail:
                    answer = {'jsonrpc': '2.0', 'id': body.get('id'), 'result': {'isError': True, 'content': []}}
                else:
                    # notify names the item it filed (the real front: {"sent": true, "id": <ntfy id>, ...}).
                    text = json.dumps({'sent': True, 'id': 'n%d' % len(outer.calls)} if body['params']['name'] == 'notify'
                                      else {'ok': True, 'changed': len(body['params']['arguments'].get('ids') or [])})
                    answer = {'jsonrpc': '2.0', 'id': body.get('id'), 'result': {'content': [{'type': 'text', 'text': text}]}}
                raw = json.dumps(answer).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = 'http://127.0.0.1:%d/mcp' % self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def args(self):
        return [c['params']['arguments'] for c in self.calls if c['params']['name'] == 'notify']

    def marks(self):
        return [c['params']['arguments'] for c in self.calls if c['params']['name'] == 'notifications_mark']

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class PhoneNotify(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        engine = Mock()
        engine.status.return_value = {'state': 'locked'}
        self.inbox = UnifiedInbox(self.tmp.name, engine)
        self.a = self.inbox.store.identity('telegram', '!a', 'Alice')
        self.inbox.rooms['!a'] = {'telegram': True, 'kind': 'person', 'label': 'Alice', 'names': {ME: 'Alice'}}
        self.fake = FakeNotifications()
        self.addCleanup(self.fake.close)
        self.now = 1000.0
        self.inbox.phone_notifier = phone_notify.Notifier(self.inbox, send=lambda args: phone_notify.post(args, self.fake.url),
                                                          clock=lambda: self.now)
        self.inbox.phone_notifier.mark = lambda ids: phone_notify.mark_read(ids, self.fake.url)
        self.n = 0

    def on(self):
        pass  # issue 308: always on, nothing to switch

    def message(self, body='See you at 8?', live=True, ts=None, sender=ME, msgtype='m.text'):
        self.n += 1
        event = {'event_id': '$m%d' % self.n, 'type': 'm.room.message', 'sender': sender,
                 'origin_server_ts': int(time.time() * 1000) if ts is None else ts,
                 'content': {'msgtype': msgtype, 'body': body}}
        self.inbox.ingest(self.a, self.inbox.rooms['!a'], event, live=live)
        return event['event_id']

    def wait(self, n):
        until = time.time() + 5
        while len(self.fake.calls) < n and time.time() < until:
            time.sleep(0.02)
        time.sleep(0.1)  # nothing more may follow
        return self.fake.args()

    def test_on_without_any_switch_even_with_a_stale_stored_off(self):
        self.inbox.switches.path.write_text('{"switches": {"phone-notifications": false}}')
        self.message('See you at 8?')
        self.assertEqual(self.wait(1), [{'title': 'Alice', 'message': 'See you at 8?', 'priority': 'default',
                                         'app': 'messenger'}])

    def test_a_new_message_goes_to_notifications_as_messenger(self):
        self.on()
        self.assertEqual(self.inbox.dispatch('POST', '/api/unified/phone-notify', {'base': BASE + 'index.html'}),
                         {'ok': True, 'base': BASE})
        self.message('See you at 8?')
        got = self.wait(1)
        self.assertEqual(got, [{'title': 'Alice', 'message': 'See you at 8?', 'priority': 'default', 'app': 'messenger',
                                'link': BASE + '#chat=' + self.a['person_id']}])
        self.assertEqual(self.fake.calls[0]['method'], 'tools/call')
        self.assertEqual(self.fake.calls[0]['params']['name'], 'notify')

    def test_without_a_known_address_the_item_has_no_link(self):
        self.on()
        self.message('hello')
        got = self.wait(1)
        self.assertEqual(len(got), 1)
        self.assertNotIn('link', got[0])

    def test_one_item_per_message_and_never_twice(self):
        self.on()
        first = self.message('one')
        self.now += phone_notify.CHAT_QUIET_S
        self.message('two')
        # The same event seen again (a resync) is not a new message, even after the quiet window.
        self.now += phone_notify.CHAT_QUIET_S
        self.inbox.ingest(self.a, self.inbox.rooms['!a'], {'event_id': first, 'type': 'm.room.message', 'sender': ME,
                          'origin_server_ts': int(time.time() * 1000), 'content': {'msgtype': 'm.text', 'body': 'one'}}, live=True)
        self.assertEqual([a['message'] for a in self.wait(2)], ['one', 'two'])

    def test_an_album_or_burst_from_one_chat_is_one_notification(self):
        # Issue 580: a WhatsApp album (caption + 3 photos) and a quick run of messages gave one item per message.
        self.on()
        self.message('Sent an album with 3 images:')
        for i in range(3):
            self.now += 0.5
            self.message('IMG_%d.jpg' % i, msgtype='m.image')
        self.now += 50
        self.message('and one more thing')
        self.assertEqual([a['message'] for a in self.wait(1)], ['Sent an album with 3 images:'])
        self.assertEqual(self.inbox.phone_notifier.stats['quiet'], 4)

    def test_the_same_chat_notifies_again_after_the_quiet_window(self):
        self.on()
        self.message('first')
        self.now += phone_notify.CHAT_QUIET_S - 1
        self.message('still the same burst')
        self.now += 1
        self.message('a minute later')
        self.assertEqual([a['message'] for a in self.wait(2)], ['first', 'a minute later'])

    def test_another_chat_is_never_held_back(self):
        self.on()
        b = self.inbox.store.identity('telegram', '!b', 'Bob')
        self.inbox.rooms['!b'] = {'telegram': True, 'kind': 'person', 'label': 'Bob', 'names': {ME: 'Bob'}}
        self.message('from Alice')
        self.message('Alice again')
        self.n += 1
        self.inbox.ingest(b, self.inbox.rooms['!b'], {'event_id': '$b%d' % self.n, 'type': 'm.room.message', 'sender': ME,
                          'origin_server_ts': int(time.time() * 1000), 'content': {'msgtype': 'm.text', 'body': 'from Bob'}},
                          live=True)
        self.assertEqual(sorted((a['title'], a['message']) for a in self.wait(2)),
                         [('Alice', 'from Alice'), ('Bob', 'from Bob')])

    def test_items_without_a_chat_never_wait(self):
        # Account alerts (issue 544) carry no chat: each one still posts.
        self.on()
        notifier = self.inbox.phone_notifier
        for i in range(3):
            self.assertTrue(notifier.add({'key': 'account:%d' % i, 'chat': None, 'home': True, 'title': 'WhatsApp',
                                          'message': 'alert %d' % i, 'priority': 'default'}))
        self.assertEqual(len(self.wait(3)), 3)

    def test_quiet_cases_post_nothing(self):
        self.on()
        self.message('from me', sender=self.inbox.owner)
        self.message('history', live=False)
        self.message('old backlog', ts=int(time.time() * 1000) - 11 * 60 * 1000)
        with self.inbox.store.db() as db:
            db.execute('UPDATE person SET muted=1 WHERE id=?', (self.a['person_id'],))
        self.message('muted chat')
        self.assertEqual(self.wait(0), [])

    def test_medium_and_low_priority_chats_stay_quiet(self):
        self.on()
        for column in ('medium_priority', 'low_priority'):
            with self.inbox.store.db() as db:
                db.execute('UPDATE person SET muted=0,medium_priority=0,low_priority=0 WHERE id=?', (self.a['person_id'],))
                db.execute('UPDATE person SET %s=1 WHERE id=?' % column, (self.a['person_id'],))
            self.message(column)
        self.assertEqual(self.wait(0), [])

    def test_a_photo_says_photo(self):
        self.on()
        self.message('IMG_1.jpg', msgtype='m.image')
        got = self.wait(1)
        self.assertEqual(len(got), 1)
        self.assertIn('Photo', got[0]['message'])

    def test_long_text_is_only_the_start(self):
        self.on()
        self.message('word ' * 200)
        got = self.wait(1)
        self.assertLessEqual(len(got[0]['message']), phone_notify.TEXT_MAX)
        self.assertTrue(got[0]['message'].endswith('…'))

    def test_the_removed_agent_chats_get_no_link(self):
        # Issue 571: the Agent and Reports chats are gone, so their pseudo ids are not chats any more.
        self.assertEqual(phone_notify.chat_link(BASE, 'agent:notes'), '')
        self.assertEqual(phone_notify.chat_link(BASE, 'agent:reports'), '')
        self.assertFalse(hasattr(phone_notify, 'urgent'))

    def test_a_failed_post_is_counted_and_never_blocks_the_next(self):
        bad = FakeNotifications(fail=True)
        self.addCleanup(bad.close)
        self.inbox.phone_notifier = phone_notify.Notifier(self.inbox, send=lambda args: phone_notify.post(args, bad.url),
                                                          clock=lambda: self.now)
        self.on()
        self.message('one')
        self.now += phone_notify.CHAT_QUIET_S
        self.message('two')
        until = time.time() + 5
        while len(bad.calls) < 2 and time.time() < until:
            time.sleep(0.02)
        self.assertEqual(self.inbox.phone_notifier.stats['failed'], 2)

    def test_unreachable_notifications_never_stalls_sync(self):
        self.inbox.phone_notifier = phone_notify.Notifier(self.inbox, send=lambda args: phone_notify.post(args, 'http://127.0.0.1:9/mcp', 1))
        self.on()
        started = time.time()
        self.message('hi')
        self.assertLess(time.time() - started, 0.5)

    def test_the_route_only_takes_a_plain_https_address(self):
        for bad in ('http://box/messenger/', 'javascript:alert(1)', 'https://u:p@box/messenger/', 'https://box/m/?x=1',
                    'https://box/m/#chat=x', '', None, 'https://box/' + 'a' * 600, 'https://bo x/'):
            with self.assertRaises(EngineError, msg=bad):
                self.inbox.dispatch('POST', '/api/unified/phone-notify', {'base': bad})
        self.assertEqual(self.inbox.dispatch('GET', '/api/unified/phone-notify', {}), {'on': True, 'base': None})
        self.on()
        self.inbox.dispatch('POST', '/api/unified/phone-notify', {'base': 'https://box:8443/messenger/'})
        self.assertEqual(self.inbox.dispatch('GET', '/api/unified/phone-notify', {}),
                         {'on': True, 'base': 'https://box:8443/messenger/'})

    def test_no_agent_capability_reaches_the_route(self):
        import permissions
        for method in ('GET', 'POST'):
            self.assertIsNone(permissions.capability_for(method, '/api/unified/phone-notify'))

    def test_the_switch_is_gone(self):
        from switches import SWITCHES
        self.assertNotIn('phone-notifications', [s['id'] for s in SWITCHES])

    # Issue 928: reading a chat marks the items Messenger posted for it read in Notifications (the phone app then
    # takes them off the shade, and the count goes down). Only up to the read point, only that chat.
    def wait_marks(self, n):
        until = time.time() + 5
        while len(self.fake.marks()) < n and time.time() < until:
            time.sleep(0.02)
        time.sleep(0.1)
        return self.fake.marks()

    def other_chat(self):
        b = self.inbox.store.identity('telegram', '!b', 'Bob')
        self.inbox.rooms['!b'] = {'telegram': True, 'kind': 'person', 'label': 'Bob', 'names': {ME: 'Bob'}}
        return b

    def test_reading_the_chat_marks_its_notes_read(self):
        now = int(time.time() * 1000)
        self.message('one', ts=now - 5000)
        self.now += phone_notify.CHAT_QUIET_S
        self.message('two', ts=now - 1000)
        self.assertEqual(len(self.wait(2)), 2)
        self.inbox.dispatch('POST', '/api/unified/people/' + self.a['person_id'] + '/read', {'timestamp': now})
        self.assertEqual(self.wait_marks(1), [{'ids': ['n1', 'n2'], 'read': True}])
        self.assertEqual(self.inbox.phone_notifier.stats['cleared'], 2)
        # Read again: nothing left to mark.
        self.inbox.dispatch('POST', '/api/unified/people/' + self.a['person_id'] + '/read', {'timestamp': now + 1})
        self.assertEqual(self.wait_marks(2), [{'ids': ['n1', 'n2'], 'read': True}])

    def test_a_read_short_of_the_newest_keeps_the_newer_note(self):
        now = int(time.time() * 1000)
        self.message('seen', ts=now - 5000)
        self.now += phone_notify.CHAT_QUIET_S
        self.message('below the screen', ts=now - 1000)
        self.assertEqual(len(self.wait(2)), 2)
        self.inbox.dispatch('POST', '/api/unified/people/' + self.a['person_id'] + '/read', {'timestamp': now - 5000})
        self.assertEqual(self.wait_marks(1), [{'ids': ['n1'], 'read': True}])
        self.inbox.dispatch('POST', '/api/unified/people/' + self.a['person_id'] + '/read', {'timestamp': now - 1000})
        self.assertEqual(self.wait_marks(2)[1], {'ids': ['n2'], 'read': True})

    def test_another_chat_and_mark_all_read(self):
        now = int(time.time() * 1000)
        self.message('for alice', ts=now - 3000)
        b = self.other_chat()
        self.inbox.ingest(b, self.inbox.rooms['!b'], {'event_id': '$b1', 'type': 'm.room.message', 'sender': ME,
                          'origin_server_ts': now - 2000, 'content': {'msgtype': 'm.text', 'body': 'for bob'}}, live=True)
        self.assertEqual(len(self.wait(2)), 2)
        self.inbox.dispatch('POST', '/api/unified/people/' + b['person_id'] + '/read', {'timestamp': now})
        self.assertEqual(self.wait_marks(1), [{'ids': ['n2'], 'read': True}])  # Alice's note stays
        self.inbox.read_all({'timestamp': now})
        self.assertEqual(self.wait_marks(2)[1], {'ids': ['n1'], 'read': True})

    def test_read_on_the_network_app_clears_too(self):
        now = int(time.time() * 1000)
        self.message('one', ts=now - 3000)
        self.assertEqual(len(self.wait(1)), 1)
        self.inbox.note_owner_read(self.inbox.store.identity('telegram', '!a', 'Alice'), now - 3000)
        self.assertEqual(self.wait_marks(1), [{'ids': ['n1'], 'read': True}])

    def test_a_failed_mark_keeps_the_ids_for_the_next_read(self):
        now = int(time.time() * 1000)
        self.message('one', ts=now - 3000)
        self.assertEqual(len(self.wait(1)), 1)
        notifier = self.inbox.phone_notifier
        notifier.mark = lambda ids: False
        self.assertTrue(notifier.read(self.a['person_id'], now))
        time.sleep(0.3)
        self.assertEqual(len(notifier.posted), 1)
        self.assertEqual(notifier.stats['cleared'], 0)
        self.assertFalse(notifier.read('someone-else', now))
        self.assertFalse(notifier.read(self.a['person_id'], now - 10000))  # nothing posted that early

    def test_item_id_from_the_notify_answer(self):
        answer = json.dumps({'result': {'content': [{'type': 'text', 'text': json.dumps({'sent': True, 'id': 'abc123'})}]}})
        self.assertEqual(phone_notify.item_id(answer), 'abc123')
        self.assertEqual(phone_notify.item_id('{"result": {"content": [{"type": "text", "text": "{\\"sent\\": true}"}]}}'), '')
        self.assertEqual(phone_notify.item_id('not json'), '')


if __name__ == '__main__':
    unittest.main()
