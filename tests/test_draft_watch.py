"""Agent keeps a draft ready (issue 178, on for everyone). Synthetic chats only; nothing here may send."""
import json
import threading
import time
import unittest
from unittest.mock import Mock, patch

import test_web as fixtures
from drafts import Drafts
from unified import UnifiedInbox
import agent_tools
import draft_watch

NOW = lambda: int(time.time() * 1000)


class DraftWatch(unittest.TestCase):
    setUp_base = fixtures.ViewBoundary.setUp
    tearDown = fixtures.ViewBoundary.tearDown
    request = fixtures.ViewBoundary.request
    session = fixtures.ViewBoundary.session
    owner_headers = fixtures.ViewBoundary.owner_headers

    def setUp(self):
        self.setUp_base()
        self.inbox = UnifiedInbox(self.temp.name, self.server.engine)
        self.server.unified = self.inbox
        self.inbox.mx = Mock(return_value={})
        self.server.drafts = Drafts(self.temp.name)
        self.inbox.store.draft_people = self.server.drafts.waiting_people
        self.owner = self.owner_headers()
        status, _, data = self.request('POST', '/api/view/agents', {'name': 'Oscar'}, self.owner)
        self.assertEqual(status, 200, data)
        ident = data['result']['agent']['id']
        self.key = {'Authorization': 'Bearer ' + data['result']['key']}
        self.assertEqual(self.request('POST', '/api/view/agents/' + ident, {'level': 'draft_only'}, self.owner)[0], 200)
        self.msg = 0

    def chat(self, name, network='telegram'):
        identity = self.inbox.store.identity(network, '!' + name + ':messenger.internal', name)
        return identity

    def say(self, identity, text, outgoing=False, at=None):
        self.msg += 1
        self.inbox.store.add_message('$m%d' % self.msg, identity, '@me' if outgoing else '@them', outgoing, text,
                                     at if at is not None else NOW() - 60000)

    def mcp(self, name, args=None, method='tools/call'):
        body = {'jsonrpc': '2.0', 'id': 1, 'method': method}
        if method == 'tools/call':
            body['params'] = {'name': name, 'arguments': args or {}}
        status, _, data = self.request('POST', '/mcp', body, {'Origin': fixtures.ORIGIN, **self.key})
        self.assertEqual(status, 200, data)
        if method != 'tools/call':
            return data['result']
        return json.loads(data['result']['content'][0]['text']), data['result'].get('isError', False)

    def watch(self, body, headers=None):
        return self.request('POST', '/api/unified/draft-watch', body, headers or self.owner)

    def needing(self):
        result, error = self.mcp('messenger_chats_needing_draft')
        self.assertFalse(error, result)
        return result

    def owner_delete(self, draft, **extra):
        row = self.server.drafts.get(draft['id'])
        return self.server.drafts.dispatch('DELETE', [draft['id']], {'revision': row['revision'], **extra}, self.inbox, owner=True)

    def test_on_for_everyone_with_no_switch(self):
        # Issue 178 approved: no agent-drafts switch any more; the tools are listed and the owner can pick chats at once.
        self.assertNotIn('agent-drafts', [s['id'] for s in __import__('switches').SWITCHES])
        names = [t['name'] for t in self.mcp(None, method='tools/list')['tools']]
        self.assertTrue({'messenger_chats_needing_draft', 'messenger_draft_feedback'} <= set(names))
        a = self.chat('Anna')
        status, _, data = self.watch({'person_id': a['person_id'], 'on': True})
        self.assertEqual(status, 200, data)
        self.assertEqual(data['result']['on'], True)

    def test_the_dropped_draft_wake_leaves_nothing_behind(self):
        # Issue 368: the draft wake (issue 223) was dropped. A stale stored switch, wake list or paused chat changes
        # nothing: the state has no paused chats, a new message wakes nobody, and the stored wake list (agents' event
        # inbox urls and secrets) is deleted the next time Messenger starts.
        self.inbox.switches.path.write_text(json.dumps({'switches': {'agent-wake': True}}))
        self.inbox.store.put('draft_wake', json.dumps({'subs': {'a': {'url': 'http://127.0.0.1:9/x', 'secret': 's' * 20}},
                                                       'paused': {'p': {'reason': 'no_agent'}}}))
        a = self.chat('Ann')
        self.assertEqual(self.watch({'person_id': a['person_id'], 'on': True})[0], 200)
        self.say(a, 'Hello?')
        state = self.request('GET', '/api/unified/draft-watch', None, self.owner)[2]['result']
        self.assertNotIn('paused', state)
        self.assertFalse(hasattr(self.inbox, 'draft_wake_incoming'))
        self.assertNotIn('agent-wake', [s['id'] for s in self.inbox.switches.listing()['switches']])
        self.inbox.close()
        again = UnifiedInbox(self.temp.name, self.server.engine)
        self.addCleanup(again.close)
        self.assertEqual(again.store.get('draft_wake'), '')

    def test_watched_chat_needs_a_draft_until_the_agent_writes_one(self):
        names = [t['name'] for t in self.mcp(None, method='tools/list')['tools']]
        self.assertTrue({'messenger_chats_needing_draft', 'messenger_draft_feedback'} <= set(names))
        a, b, c = self.chat('Anna'), self.chat('Ben'), self.chat('Cai')
        self.say(a, 'Can you do Tuesday?')
        self.say(b, 'See you then', outgoing=True)
        self.say(c, 'Unwatched chat')
        for ident in (a, b):
            status, _, data = self.watch({'person_id': ident['person_id'], 'on': True})
            self.assertEqual(status, 200, data)
        self.assertEqual(sorted(data['result']['watched']), sorted([a['person_id'], b['person_id']]))
        # Agents can never change what is watched.
        self.assertEqual(self.watch({'person_id': c['person_id'], 'on': True}, self.key)[0], 403)
        out = self.needing()
        self.assertEqual([x['id'] for x in out['chats']], [a['person_id']])
        self.assertEqual(out['chats'][0]['reason'], 'watched')
        self.assertNotIn('draft', out['chats'][0])
        made, error = self.mcp('messenger_create_draft', {'chat_id': a['person_id'], 'text': 'Tuesday works, 3pm?'})
        self.assertFalse(error, made)
        self.assertEqual(self.needing()['chats'], [])
        # A new message while the draft waits: the same draft comes back to be updated, never a second one.
        time.sleep(0.01)
        self.say(a, 'Or Wednesday?', at=NOW())
        out = self.needing()
        self.assertEqual(out['chats'][0]['draft']['id'], made['draft']['id'])
        updated, error = self.mcp('messenger_update_draft', {'draft_id': made['draft']['id'], 'revision': out['chats'][0]['draft']['revision'],
                                                             'text': 'Wednesday is better, 3pm?'})
        self.assertFalse(error, updated)
        self.assertEqual(self.needing()['chats'], [])
        # Unwatching takes it off the list.
        self.say(a, 'Hello?', at=NOW() + 10000)
        self.assertEqual(self.watch({'person_id': a['person_id'], 'on': False})[0], 200)
        self.assertEqual(self.needing()['chats'], [])
        self.inbox.mx.assert_not_called()

    def test_a_discarded_or_sent_draft_is_the_owners_answer(self):
        # Issue 220: X > Discard deletes the draft, and the chat used to come straight back to the agent.
        a, b = self.chat('Anna', 'line'), self.chat('Ben', 'line')
        self.say(a, 'Dinner tonight?')
        self.say(b, 'Call me?')
        for ident in (a, b):
            self.assertEqual(self.watch({'person_id': ident['person_id'], 'on': True})[0], 200)
        self.assertEqual(sorted(x['id'] for x in self.needing()['chats']), sorted([a['person_id'], b['person_id']]))
        drafted = {}
        for ident in (a, b):
            drafted[ident['person_id']] = self.mcp('messenger_create_draft', {'chat_id': ident['person_id'], 'text': 'Sure!'})[0]['draft']
        self.owner_delete(drafted[a['person_id']], outcome='discarded')
        self.owner_delete(drafted[b['person_id']], outcome='sent', sent_text='Sure!')
        self.assertEqual(self.needing()['chats'], [])
        self.assertEqual(self.needing()['chats'], [])  # and at every later check
        # Only a new incoming message after the discard makes the chat need a draft again.
        time.sleep(0.01)
        self.say(a, 'Or tomorrow?', at=NOW() + 1000)
        out = self.needing()
        self.assertEqual([x['id'] for x in out['chats']], [a['person_id']])
        self.assertNotIn('draft', out['chats'][0])
        # The owner writing his own message is an answer too.
        self.say(a, 'Tomorrow is good', outgoing=True, at=NOW() + 2000)
        self.assertEqual(self.needing()['chats'], [])

    def test_every_unread_chat_but_never_muted_or_where_the_owner_writes(self):
        a, b, c = self.chat('Anna'), self.chat('Ben'), self.chat('Cai')
        for ident in (a, b, c):
            self.say(ident, 'Hi from ' + ident['person_id'])
        self.assertEqual(self.needing()['chats'], [])
        self.assertEqual(self.watch({'all_unread': True})[0], 200)
        self.inbox.store.update(b['person_id'], {'muted': True})
        self.server.drafts.dispatch('POST', [], {'person_id': c['person_id'], 'identity_id': c['id'], 'text': 'my own reply'},
                                    self.inbox, owner=True)
        out = self.needing()
        self.assertEqual([(x['id'], x['reason']) for x in out['chats']], [(a['person_id'], 'unread')])
        self.assertEqual(self.request('GET', '/api/unified/draft-watch', None, self.owner)[2]['result']['all_unread'], True)
        self.assertEqual(self.watch({'all_unread': 'yes'})[0], 400)

    def test_feedback_pairs_what_was_drafted_with_what_was_sent(self):
        a, b, c = self.chat('Anna'), self.chat('Ben', 'whatsapp'), self.chat('Cai')
        for ident in (a, b, c):
            self.say(ident, 'When?')
        drafts = {}
        for ident, text in ((a, 'Tuesday at 3?'), (b, 'Tomorrow works'), (c, 'Let me check')):
            drafts[ident['person_id']] = self.mcp('messenger_create_draft', {'chat_id': ident['person_id'], 'text': text})[0]['draft']
        # Anna: the owner edits the agent's words in the composer, then sends.
        row = self.server.drafts.get(drafts[a['person_id']]['id'])
        self.server.drafts.dispatch('POST', [row['id']], {'revision': row['revision'], 'person_id': a['person_id'],
                                                          'identity_id': a['id'], 'text': 'Tues 3pm ok?'}, self.inbox, owner=True)
        self.owner_delete(drafts[a['person_id']], outcome='sent', sent_text='Tues 3pm ok? 🙂')
        self.owner_delete(drafts[b['person_id']], outcome='sent', sent_text='Tomorrow  works')
        self.owner_delete(drafts[c['person_id']], outcome='discarded')
        result, error = self.mcp('messenger_draft_feedback')
        self.assertFalse(error, result)
        got = [(r['chat_id'], r['outcome'], r['drafted'], r['sent'], r['agent']) for r in result['feedback']]
        self.assertEqual(got, [(c['person_id'], 'discarded', 'Let me check', None, 'Oscar'),
                               (b['person_id'], 'sent_as_drafted', 'Tomorrow works', 'Tomorrow  works', 'Oscar'),
                               (a['person_id'], 'edited', 'Tuesday at 3?', 'Tues 3pm ok? 🙂', 'Oscar')])
        self.assertEqual(result['feedback'][1]['network'], agent_tools._net('whatsapp'))
        self.assertEqual(result['stats'], {'sent_as_drafted': 1, 'edited': 1, 'discarded': 1, 'total': 3})
        one, _ = self.mcp('messenger_draft_feedback', {'chat_id': a['person_id']})
        self.assertEqual([r['outcome'] for r in one['feedback']], ['edited'])
        self.assertEqual(self.request('GET', '/api/unified/draft-watch', None, self.owner)[2]['result']['stats']['total'], 3)

    def test_no_feedback_without_an_outcome_or_an_agent(self):
        a = self.chat('Anna')
        self.say(a, 'When?')
        mine = self.server.drafts.dispatch('POST', [], {'person_id': a['person_id'], 'identity_id': a['id'], 'text': 'Mine'},
                                           self.inbox, owner=True)['draft']
        self.owner_delete(mine, outcome='sent', sent_text='Mine')  # the owner's own draft: nothing to learn
        agent = self.mcp('messenger_create_draft', {'chat_id': a['person_id'], 'text': 'Agent'})[0]['draft']
        self.owner_delete(agent)  # an older view that does not say why
        self.assertEqual(draft_watch.feedback(self.inbox.store), [])

    def test_a_draft_closed_for_a_send_counts_only_once_that_send_went(self):
        # Issue 757: the view closes the draft when Send is tapped, naming the send (client_id). The homeserver refused
        # it (403 M_FORBIDDEN in a channel the owner may not post in): no feedback. A send that went through: sent.
        from engine import EngineError
        a = self.chat('Anna')
        self.say(a, 'When?')
        refused = self.mcp('messenger_create_draft', {'chat_id': a['person_id'], 'text': 'Tuesday at 3?'})[0]['draft']
        self.owner_delete(refused, outcome='sent', sent_text='Tuesday at 3?', client_id='wrefused0001')
        self.inbox.matrix_token = lambda: 'staged'
        with patch('unified.http', side_effect=EngineError('upstream_rejected', 'Upstream rejected the request (M_FORBIDDEN)', 502)):
            del self.inbox.mx  # the real mx: the homeserver's refusal becomes a 403 the view puts back
            with self.assertRaises(EngineError) as caught:
                self.inbox.send(a['person_id'], {'text': 'Tuesday at 3?', 'client_id': 'wrefused0001'})
        self.assertEqual((caught.exception.code, caught.exception.status), ('send_not_allowed', 403))
        self.assertEqual(draft_watch.feedback(self.inbox.store), [])
        went = self.mcp('messenger_create_draft', {'chat_id': a['person_id'], 'text': 'Wednesday then'})[0]['draft']
        self.owner_delete(went, outcome='sent', sent_text='Wednesday then', client_id='wwent0000001')
        self.assertEqual(draft_watch.feedback(self.inbox.store), [])  # not yet: its send has not answered
        self.inbox.mx = Mock(return_value={'event_id': '$went'})
        self.inbox.send(a['person_id'], {'text': 'Wednesday then', 'client_id': 'wwent0000001'})
        self.assertEqual([r['outcome'] for r in draft_watch.feedback(self.inbox.store)], ['sent_as_drafted'])
        # A send that went before the view's delete reached the box counts at once.
        late = self.mcp('messenger_create_draft', {'chat_id': a['person_id'], 'text': 'Thursday'})[0]['draft']
        self.inbox.mx = Mock(return_value={'event_id': '$late'})
        self.inbox.send(a['person_id'], {'text': 'Thursday', 'client_id': 'wlate0000001'})
        self.owner_delete(late, outcome='sent', sent_text='Thursday', client_id='wlate0000001')
        self.assertEqual([r['outcome'] for r in draft_watch.feedback(self.inbox.store)], ['sent_as_drafted', 'sent_as_drafted'])

    def test_a_stacked_draft_closes_only_when_its_send_went(self):
        # Issue 757: Send on a stacked draft passes close_draft; the box deletes it after the send, never on a refusal.
        from engine import EngineError
        a = self.chat('Anna')
        self.say(a, 'When?')
        self.inbox.draft_close = self.server.drafts.close_sent
        d = self.mcp('messenger_create_draft', {'chat_id': a['person_id'], 'text': 'Tuesday at 3?'})[0]['draft']
        row = self.server.drafts.get(d['id'])
        self.inbox.mx = Mock(side_effect=EngineError('send_not_allowed', 'Only channel admins can post here', 403))
        with self.assertRaises(EngineError):
            self.inbox.send(a['person_id'], {'text': 'Tuesday at 3?', 'client_id': 'wstack000001', 'close_draft': {'id': d['id'], 'revision': row['revision']}})
        self.assertEqual(self.server.drafts.get(d['id'])['state'], 'draft')
        self.assertEqual(draft_watch.feedback(self.inbox.store), [])
        self.inbox.mx = Mock(return_value={'event_id': '$stack'})
        self.inbox.send(a['person_id'], {'text': 'Tuesday at 3?', 'client_id': 'wstack000002', 'close_draft': {'id': d['id'], 'revision': row['revision']}})
        self.assertNotIn(d['id'], self.server.drafts.rows)
        self.assertEqual([r['outcome'] for r in draft_watch.feedback(self.inbox.store)], ['sent_as_drafted'])
        # A Wizard chat whose relays publish later answers 'queued': stored, so the draft is closed too.
        q = self.mcp('messenger_create_draft', {'chat_id': a['person_id'], 'text': 'Later'})[0]['draft']
        with patch.object(self.inbox, '_send', return_value={'state': 'queued'}):
            self.inbox.send(a['person_id'], {'text': 'Later', 'client_id': 'wqueued00001', 'close_draft': {'id': q['id'], 'revision': self.server.drafts.get(q['id'])['revision']}})
        self.assertNotIn(q['id'], self.server.drafts.rows)


class DraftAReply(DraftWatch):
    """Issue 566 (on for everyone): one-off Draft a reply in a chat."""

    def ask(self, ident, once=True, headers=None):
        return self.watch({'person_id': ident['person_id'], 'once': once}, headers)

    def state(self):
        return self.request('GET', '/api/unified/draft-watch', None, self.owner)[2]['result']

    def test_one_draft_now_whoever_wrote_last_then_it_clears(self):
        a, b = self.chat('Anna'), self.chat('Ben')
        self.say(a, 'Can you do Tuesday?')
        self.say(b, 'See you then', outgoing=True)  # the owner wrote last: the watch would never list this chat
        woke = []
        import app_wake
        real = app_wake.wake
        app_wake.wake = lambda unified, event, data: woke.append((event, data))
        self.addCleanup(setattr, app_wake, 'wake', real)
        status, _, data = self.ask(b)
        self.assertEqual(status, 200, data)
        self.assertEqual(list(data['result']['requested']), [b['person_id']])
        self.assertEqual(data['result']['watched'], [])  # never turns the watch on
        self.assertEqual(woke, [('draft_request', {'reason': 'draft', 'draft_requests': 1})])
        # Agents can never ask or cancel.
        self.assertEqual(self.ask(a, headers=self.key)[0], 403)
        out = self.needing()
        self.assertEqual([x['id'] for x in out['chats']], [b['person_id']])
        self.assertIs(out['chats'][0]['one_off'], True)
        self.assertEqual(out['chats'][0]['reason'], 'one_off')
        self.assertTrue(out['chats'][0]['requested_at'])
        made, error = self.mcp('messenger_create_draft', {'chat_id': b['person_id'], 'text': 'Great, see you!'})
        self.assertFalse(error, made)
        self.assertEqual(self.state()['requested'], {})
        self.assertEqual(self.needing()['chats'], [])
        # Asking again hands the agent its waiting draft to rewrite (never a second one); an update clears it too.
        self.assertEqual(self.ask(b)[0], 200)
        out = self.needing()
        self.assertEqual(out['chats'][0]['draft']['id'], made['draft']['id'])
        updated, error = self.mcp('messenger_update_draft', {'draft_id': made['draft']['id'],
                                                             'revision': out['chats'][0]['draft']['revision'],
                                                             'text': 'Great, see you at 3!'})
        self.assertFalse(error, updated)
        self.assertEqual(self.state()['requested'], {})
        self.inbox.mx.assert_not_called()

    def test_cancel_send_and_expiry_end_a_request(self):
        a = self.chat('Anna')
        self.say(a, 'Hello?')
        self.assertEqual(self.ask(a)[0], 200)
        status, _, data = self.ask(a, once=False)
        self.assertEqual(status, 200, data)
        self.assertEqual(data['result']['requested'], {})
        # The owner sends in that chat himself.
        self.assertEqual(self.ask(a)[0], 200)
        self.inbox._send = lambda person_id, payload, review=True: {'state': 'sent'}
        self.inbox.send(a['person_id'], {'client_id': 'abcdefgh1', 'text': 'Hi'})
        self.assertEqual(self.state()['requested'], {})
        # A request nobody answered stops after REQUEST_TTL.
        self.inbox.store.put(draft_watch.REQUESTS_KEY,
                             json.dumps({a['person_id']: NOW() - draft_watch.REQUEST_TTL - 1000}))
        self.assertEqual(self.state()['requested'], {})
        self.assertEqual(self.needing()['chats'], [])
        # An unknown chat is refused.
        self.assertEqual(self.watch({'person_id': 'nobody', 'once': True})[0], 404)

    def test_the_box_wakes_draft_only_agents_with_a_draft_request(self):
        # Issue 571: the Agent chat (and its wake) is gone; Draft a reply wakes agents through the box itself.
        import app_wake
        calls = []

        def box(method, path, body=None):
            calls.append((method, path, body))
            if method == 'GET':
                return 200, {'on': True, 'contract': 'wizard.app-wake/1', 'app': 'messenger', 'agents': ['main', 'ro']}
            return 200, {'woken': True}
        self.inbox.__dict__['app_wake'] = app_wake.BoxWake(call=box)
        self.inbox.wake_levels = lambda: {'wizard-main': 'draft_only', 'wizard-ro': 'read_only', 'k1': 'draft_only',
                                          'wizard-gone': 'draft_only'}
        self.assertEqual(app_wake.wake_now(self.inbox, draft_watch.WAKE_EVENT, {'reason': 'draft', 'draft_requests': 1}),
                         (1, 'woken'))
        self.assertEqual(calls[-1], ('POST', '/wizard/v1/agent-events',
                                     {'event': 'draft_request', 'agent': 'main', 'data': {'reason': 'draft', 'draft_requests': 1}}))
        # The box's wake switched off (404): nobody is woken and the next wake asks again.
        self.inbox.__dict__['app_wake'] = app_wake.BoxWake(call=lambda m, p, b=None: (404, None))
        self.assertEqual(app_wake.wake_now(self.inbox, 'draft_request', {}), (0, 'box_wake_off'))
        # No app token at all: nothing is even tried.
        self.inbox.__dict__['app_wake'] = app_wake.BoxWake()
        self.assertFalse(app_wake.box(self.inbox).possible())
        self.assertEqual(app_wake.wake_now(self.inbox, 'draft_request', {}), (0, 'no_token'))

    def test_the_wizard_app_key_at_draft_only_wakes_the_main_agent(self):
        # Issue 706: the box's agent reaches Messenger through the Wizard app key (the gateway sends no per-agent
        # header), so its own row stays No access. Draft a reply used to wake nobody, silently.
        import app_wake
        calls = []

        def box(method, path, body=None):
            calls.append((method, body))
            if method == 'GET':
                return 200, {'on': True, 'contract': 'wizard.app-wake/1', 'app': 'messenger', 'agents': ['hermes']}
            return 202, {'woken': True}
        self.inbox.__dict__['app_wake'] = app_wake.BoxWake(call=box)
        self.inbox.wake_levels = lambda: {'wizard-hermes': 'no_access', 'app-key': 'draft_only'}
        self.assertEqual(app_wake.wake_now(self.inbox, 'draft_request', {'reason': 'draft'}), (1, 'woken'))
        self.assertEqual(calls[-1], ('POST', {'event': 'draft_request', 'agent': 'hermes', 'data': {'reason': 'draft'}}))
        # The main agent at Draft-only through both doors is woken once.
        calls.clear()
        self.inbox.wake_levels = lambda: {'wizard-hermes': 'draft_only', 'app-key': 'draft_and_send'}
        self.assertEqual(app_wake.wake_now(self.inbox, 'draft_request', {}), (1, 'woken'))
        self.assertEqual([c for c in calls if c[0] == 'POST'], [('POST', {'event': 'draft_request', 'agent': 'hermes', 'data': {}})])
        # Only an outside agent key (or a Read-only app key) at Draft-only: nobody on the box to wake, and it says so.
        self.inbox.wake_levels = lambda: {'wizard-hermes': 'read_only', 'app-key': 'read_only', 'k1': 'draft_only'}
        self.assertEqual(app_wake.wake_now(self.inbox, 'draft_request', {}), (0, 'no_draft_agent'))

    def test_an_owner_tap_probes_again_and_retries_a_wake_with_no_answer(self):
        import app_wake
        answers = {'agents': [], 'posts': [(0, None), (202, {'woken': True})]}
        seen = []

        def box(method, path, body=None):
            seen.append(method)
            if method == 'GET':
                return 200, {'on': True, 'agents': list(answers['agents'])}
            return answers['posts'].pop(0)
        found = app_wake.BoxWake(call=box)
        self.inbox.__dict__['app_wake'] = found
        self.inbox.wake_levels = lambda: {'wizard-hermes': 'draft_only'}
        # The box didn't list the agent yet (its grants were still being written): refused for now, and it says why.
        self.assertEqual(app_wake.wake_now(self.inbox, 'draft_request', {}, sleep=lambda s: None), (0, 'not_granted'))
        # Minutes later (well inside the 3-minute cache) the agent is granted: the tap probes again instead of trusting
        # the cached "nobody", and a wake that got no answer is tried once more.
        answers['agents'] = ['hermes']
        seen.clear()
        self.assertEqual(app_wake.wake_now(self.inbox, 'draft_request', {}, sleep=lambda s: None), (1, 'woken'))
        self.assertEqual(seen, ['GET', 'POST', 'POST'])
        # A refusal is not retried.
        answers['posts'] = [(429, {'error': 'wake_limit'})]
        self.assertEqual(app_wake.wake_now(self.inbox, 'draft_request', {}, sleep=lambda s: None), (0, 'refused'))

    def test_every_tap_logs_who_was_woken_or_why_nobody_was(self):
        import app_wake, io, contextlib
        self.inbox.__dict__['app_wake'] = app_wake.BoxWake()   # no app token
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            app_wake.wake(self.inbox, 'draft_request', {})
            for thread in [t for t in threading.enumerate() if t.name == 'app-wake']:
                thread.join(5)
        self.assertIn('messenger: app wake draft_request: nobody woken (no_token)', out.getvalue())


class ToolList(unittest.TestCase):
    def test_every_tool_is_listed_with_no_switch_on(self):
        handler = Mock(); handler.service.unified.switches.is_on = lambda sid: False
        names = {t['name'] for t in agent_tools.listed(handler)}
        # Issue 368: the dropped draft wake (issue 223) and its messenger_wake_me tool are gone; issue 571: so are the
        # Agent chat's tools.
        self.assertEqual(agent_tools.SWITCHED, {})
        self.assertNotIn('messenger_wake_me', names)
        self.assertNotIn('messenger_wake_me', agent_tools.ROUTES)
        self.assertTrue({'messenger_chats_needing_draft', 'messenger_draft_feedback', 'messenger_start_draft'} <= names)
        self.assertEqual([n for n in names | set(agent_tools.ROUTES) | set(agent_tools.BODIES) if 'agent_chat' in n], [])
        self.assertEqual(agent_tools.ROUTES['messenger_chats_needing_draft'], ('GET', '/api/unified/people'))
        self.assertEqual(agent_tools.ROUTES['messenger_draft_feedback'], ('GET', '/api/drafts'))


if __name__ == '__main__':
    unittest.main()
