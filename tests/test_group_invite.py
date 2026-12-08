"""WhatsApp group invites (issue 700).

A recorded homeserver stands in for the WhatsApp bridge: the box's `!wa accept` (a reply to the invite) is answered
like mautrix-whatsapp v0.2610.0's `fnAccept` (pkg/connector/commands.go): a notice "Successfully accepted the invite,
the portal should be created momentarily" or its error. No real account is contacted.
"""
import json
import tempfile
import unittest
from unittest.mock import Mock

import group_invite
import inbox_feed
from engine import EngineError
from permissions import capability_for
from unified import UnifiedInbox

D = ':messenger.internal'
BOT = '@whatsappbot' + D
JET = '@whatsapp_lid-777' + D
JID = '120363401234567890@g.us'
BODY = ('Invitation to join my WhatsApp group\n\n---\n\nThis invitation to join "Miguel Ref : 2488088" expires at %s. '
        'Reply to this message with `!wa accept` to accept the invite.')
FUTURE, PAST = '2099-12-11 04:23:57 +0000 UTC', '2020-12-11 04:23:57 +0000 UTC'


class Bridge:
    def __init__(self):
        self.sent, self.timeline, self.answer, self.n = [], [], 'Successfully accepted the invite, the portal should be created momentarily', 0

    def __call__(self, path, method='GET', body=None, timeout=15):
        if '/send/m.room.message/' in path and method == 'PUT':
            self.n += 1
            eid = '$cmd%d' % self.n
            self.sent.append(body)
            self.timeline.insert(0, {'event_id': eid, 'type': 'm.room.message', 'sender': '@owner' + D, 'content': body})
            if self.answer:
                self.timeline.insert(0, {'event_id': '$ans%d' % self.n, 'type': 'm.room.message', 'sender': BOT,
                                         'content': {'msgtype': 'm.notice', 'body': self.answer}})
            return {'event_id': eid}
        if '/messages' in path:
            return {'chunk': list(self.timeline)}
        if '/event/' in path:
            return {'content': {'fi.mau.whatsapp.invite': {'jid': JID, 'code': 'x', 'expiration': '1', 'inviter': '777@lid'}}}
        raise EngineError('unexpected', path, 500)


class Pure(unittest.TestCase):
    def test_parse(self):
        got = group_invite.parse(BODY % '2026-12-11 04:23:57 +0000 UTC')
        self.assertEqual(got['group'], 'Miguel Ref : 2488088')
        self.assertEqual(got['caption'], 'Invitation to join my WhatsApp group')
        self.assertEqual(got['expires'], 1796963037000)
        self.assertFalse(got['broken'])
        # Another time zone in the bridge container, and no caption.
        got = group_invite.parse('This invitation to join "Book "club"" expires at 2026-12-11 11:23:57 +0700 +07. Reply to this message with `!wa accept` to accept the invite.')
        self.assertEqual((got['group'], got['caption'], got['expires']), ('Book "club"', '', 1796963037000))
        bare = group_invite.parse('---\n\nThis invitation to join "Climbing" expires at 2026-12-11 04:23:57 +0000 UTC. Reply to this message with `!wa accept` to accept the invite.')
        self.assertEqual((bare['group'], bare['caption']), ('Climbing', ''))  # no caption: HTMLToText trims to the rule
        broken = group_invite.parse('hi\n---\nThis invitation to join "X" expires at 2026-12-11 04:23:57 +0000 UTC. However, the invite message is broken or unsupported and cannot be accepted.')
        self.assertTrue(broken['broken'])
        for other in ('hello', 'This invitation to join "X" is cool', None, 'Reply to this message with `!wa accept` to accept the invite.'):
            self.assertIsNone(group_invite.parse(other))

    def test_command_and_reply(self):
        self.assertTrue(group_invite.is_command('!wa accept'))
        self.assertFalse(group_invite.is_command('I accept'))
        self.assertTrue(group_invite.is_reply('Successfully accepted the invite, the portal should be created momentarily'))
        self.assertTrue(group_invite.is_reply('Failed to accept group invite: not-authorized'))
        self.assertFalse(group_invite.is_reply('Not logged in'))  # generic: only while pending

    def test_owner_only(self):
        self.assertIsNone(capability_for('POST', '/api/unified/messages/$x/invite'))


class Box(unittest.TestCase):
    def setUp(self):
        self.inbox = UnifiedInbox(tempfile.mkdtemp(), Mock())
        self.hs = Bridge()
        self.inbox.mx = self.hs
        self.inbox.matrix_token = lambda: 'x'
        self.jet = self.inbox.store.identity('whatsapp', '!jet' + D, 'Jet')
        self.meta = {'network': 'whatsapp', 'kind': 'person', 'label': 'Jet', 'names': {JET: 'Jet'}}
        self.put('$hi', 'hey', 1000)
        self.put('$inv', BODY % FUTURE, 2000)
        self.put('$old', BODY % PAST, 3000)

    def put(self, eid, body, ts, sender=JET, msgtype='m.text', ident=None, meta=None):
        self.inbox.ingest(ident or self.jet, meta or self.meta, {'event_id': eid, 'type': 'm.room.message', 'sender': sender, 'origin_server_ts': ts,
                                                                'content': {'msgtype': msgtype, 'body': body}})

    def rows(self):
        return {m['id']: m for m in self.inbox.timeline(self.jet['person_id'])['messages']}

    def test_card_and_list(self):
        rows = self.rows()
        inv, old = rows['$inv'], rows['$old']
        self.assertEqual(inv['original'], 'Invitation to join my WhatsApp group')
        self.assertEqual(inv['invite']['group'], 'Miguel Ref : 2488088')
        self.assertEqual((inv['invite']['state'], inv['invite']['expired']), ('open', False))
        self.assertTrue(old['invite']['expired'])
        self.assertNotIn('invite', rows['$hi'])
        last = [p for p in self.inbox.store.people('person') if p['id'] == self.jet['person_id']][0]['last']
        self.assertEqual(last['text'], '👥 Group invite · Miguel Ref : 2488088')
        row = {'original': BODY % FUTURE, 'msgtype': 'm.text', 'media': None, 'kind': 'person', 'sender': 'Jet'}
        self.assertEqual(inbox_feed.preview(row), '👥 Group invite · Miguel Ref : 2488088')

    def test_join(self):
        group = self.inbox.store.identity('whatsapp', '!grp' + D, 'Miguel Ref : 2488088', 'group')
        with self.inbox.store.db() as db:
            db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', ('!grp' + D, json.dumps({'network': 'whatsapp', 'kind': 'group', 'channel_id': JID})))
        out = group_invite.dispatch(self.inbox, '$inv', {'action': 'join'})
        self.assertEqual(out, {'id': '$inv', 'state': 'joined', 'group': 'Miguel Ref : 2488088', 'chat': group['person_id']})
        self.assertEqual(self.hs.sent, [{'msgtype': 'm.text', 'body': '!wa accept', 'm.relates_to': {'m.in_reply_to': {'event_id': '$inv'}}}])
        # The command and the bridge's answer come back in the sync: neither is a chat line, nothing is marked failed.
        self.put('$cmd1', '!wa accept', 4000, sender='@owner' + D)
        self.put('$ans1', 'Successfully accepted the invite, the portal should be created momentarily', 4100, sender=BOT, msgtype='m.notice')
        rows = self.rows()
        self.assertNotIn('$cmd1', rows)
        self.assertNotIn('$ans1', rows)
        self.assertEqual((rows['$inv']['invite']['state'], rows['$inv']['invite']['chat']), ('joined', group['person_id']))
        # Joining again sends nothing more.
        group_invite.dispatch(self.inbox, '$inv', {'action': 'join'})
        self.assertEqual(len(self.hs.sent), 1)

    def test_refused_expired_ignored(self):
        self.hs.answer = 'Failed to accept group invite: not-authorized'
        with self.assertRaises(EngineError) as ctx:
            group_invite.join(self.inbox, '$inv', group_wait=0)
        self.assertIn('not-authorized', ctx.exception.message)
        self.assertEqual(self.rows()['$inv']['invite']['state'], 'open')
        with self.assertRaises(EngineError) as ctx:
            group_invite.join(self.inbox, '$old')
        self.assertEqual(ctx.exception.code, 'invite_expired')
        with self.assertRaises(EngineError):
            group_invite.join(self.inbox, '$hi')
        self.assertEqual(group_invite.dispatch(self.inbox, '$inv', {'action': 'ignore'})['state'], 'ignored')
        self.assertEqual(self.rows()['$inv']['invite']['state'], 'ignored')
        group_invite.dispatch(self.inbox, '$inv', {'action': 'unignore'})
        self.assertEqual(self.rows()['$inv']['invite']['state'], 'open')
        self.assertEqual(len(self.hs.sent), 1)  # ignore never talks to WhatsApp


if __name__ == '__main__':
    unittest.main()
