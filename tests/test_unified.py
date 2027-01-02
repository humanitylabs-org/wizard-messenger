import time
import importlib.util
import json
import sys
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
from engine import EngineError
import unified
from unified import PeopleStore, Translator, UnifiedInbox
from unified_setup import setup


class PeopleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = PeopleStore(Path(self.tmp.name) / 'people.db')

    def test_chats_list_newest_first_and_hides_silent_contacts(self):
        old = self.store.identity('telegram', '!old', 'Zed')
        new = self.store.identity('telegram', '!new', 'Amy')
        self.store.identity('telegram', '!quiet', 'Bob')
        self.store.add_message('$1', old, 'zed', False, 'old news', 100)
        self.store.add_message('$2', new, 'me', True, 'fresh', 200)
        chats = self.store.people()
        self.assertEqual([p['display_name'] for p in chats], ['Amy', 'Zed'])
        # Outgoing lines never expose the owner's stored name/ghost as the sender.
        self.assertEqual(chats[0]['last'], {'text': 'fresh', 'outgoing': True, 'sender': 'You', 'timestamp': 200, 'identity_id': chats[0]['identities'][0]['id']})
        self.assertEqual([p['display_name'] for p in self.store.people(chats=False)], ['Amy', 'Bob', 'Zed'])

    def test_all_deleted_chats_disappear_and_new_messages_restore_them(self):
        for kind in ('person', 'group'):
            a = self.store.identity('telegram', '!' + kind, kind, kind)
            self.store.add_message('$old-' + kind, a, 'sender', False, 'keep', 100)
            self.store.add_message('$new-' + kind, a, 'sender', False, 'delete', 200)
            self.store.redact('$new-' + kind)
            self.assertEqual(self.store.people(kind)[0]['last']['text'], 'keep')
            self.store.redact('$old-' + kind)
            self.assertEqual(self.store.people(kind), [])
            self.assertEqual(sum(p.get('unread', 0) for p in self.store.people(kind)), 0)
            self.assertEqual(len(self.store.people(kind, chats=False)), 1)
            self.assertEqual(len(self.store.messages(a['person_id'])), 2)
            self.store.add_message('$restore-' + kind, a, 'sender', False, 'back', 300)
            self.assertEqual(self.store.people(kind)[0]['last']['text'], 'back')
            self.assertEqual(self.store.people(kind)[0]['unread'], 1)

    def test_mute_persists_and_keeps_unread(self):
        a = self.store.identity('telegram', '!mute', 'Mia')
        self.store.add_message('$m1', a, 'mia', False, 'hi', 100)
        before = self.store.seq
        self.store.update(a['person_id'], {'muted': True})
        self.assertGreater(self.store.seq, before)  # the change feed carries it to every open view
        p = self.store.people()[0]
        self.assertEqual((p['muted'], p['unread']), (1, 1))
        self.store.update(a['person_id'], {'muted': False})
        self.assertEqual(self.store.people()[0]['muted'], 0)
        with self.assertRaises(Exception):
            self.store.update(a['person_id'], {'muted': 'yes'})

    def test_low_priority_persists_keeps_unread_and_never_notifies(self):
        a = self.store.identity('telegram', '!deals', 'Deals', 'group')
        b = self.store.identity('telegram', '!amy', 'Amy')
        self.store.push_enabled = True
        self.store.add_message('$d1', a, 'shop', False, 'sale', int(time.time() * 1000), push_live=True)
        before = self.store.seq
        self.store.update(a['person_id'], {'low_priority': True})
        self.assertGreater(self.store.seq, before)  # the change feed carries it to every open view
        p = self.store.people('group')[0]
        self.assertEqual((p['low_priority'], p['unread']), (1, 1))
        # A new message keeps it in Low priority (no un-archiving) and queues no notification.
        self.store.add_message('$d2', a, 'shop', False, 'another sale', int(time.time() * 1000), push_live=True)
        self.store.add_message('$b1', b, 'amy', False, 'hi', int(time.time() * 1000), push_live=True)
        self.store.update(b['person_id'], {'muted': True})
        self.store.add_message('$b2', b, 'amy', False, 'muted too', int(time.time() * 1000), push_live=True)
        self.assertEqual(self.store.people('group')[0]['low_priority'], 1)
        with self.store.db() as db:
            queued = sorted(r[0] for r in db.execute('SELECT message FROM push_intent'))
        self.assertEqual(queued, ['matrix:$b1', 'matrix:$d1'])
        self.store.update(a['person_id'], {'low_priority': False})
        self.assertEqual(self.store.people('group')[0]['low_priority'], 0)
        with self.assertRaises(Exception):
            self.store.update(a['person_id'], {'low_priority': 1})

    def test_medium_priority_stays_listed_never_notifies_and_excludes_low(self):
        a = self.store.identity('telegram', '!news', 'News', 'group')
        b = self.store.identity('telegram', '!amy', 'Amy')
        self.store.push_enabled = True
        before = self.store.seq
        self.store.update(a['person_id'], {'medium_priority': True})
        self.assertGreater(self.store.seq, before)
        self.store.add_message('$n1', a, 'news', False, 'headline', int(time.time() * 1000), push_live=True)
        self.store.add_message('$a1', b, 'amy', False, 'hi', int(time.time() * 1000), push_live=True)
        p = self.store.people('group')[0]
        # Still in the list with its unread count, but no push intent was queued for it.
        self.assertEqual((p['medium_priority'], p['low_priority'], p['unread']), (1, 0, 1))
        with self.store.db() as db:
            queued = sorted(r[0] for r in db.execute('SELECT message FROM push_intent'))
        self.assertEqual(queued, ['matrix:$a1'])
        # One priority at a time: Low clears Medium, Medium clears Low.
        self.store.update(a['person_id'], {'low_priority': True})
        p = self.store.people('group')[0]
        self.assertEqual((p['medium_priority'], p['low_priority']), (0, 1))
        self.store.update(a['person_id'], {'medium_priority': True})
        p = self.store.people('group')[0]
        self.assertEqual((p['medium_priority'], p['low_priority']), (1, 0))
        self.store.update(a['person_id'], {'medium_priority': False, 'low_priority': False})
        p = self.store.people('group')[0]
        self.assertEqual((p['medium_priority'], p['low_priority']), (0, 0))
        with self.assertRaises(Exception):
            self.store.update(a['person_id'], {'medium_priority': 'yes'})
        with self.assertRaises(Exception):
            self.store.update(a['person_id'], {'medium_priority': True, 'low_priority': True})

    def test_link_previews_kept_without_mxc_leaving(self):
        from unified import link_previews
        got = link_previews({'com.beeper.linkpreviews': [{'matched_url': 'https://ex.com/a', 'og:title': 'T', 'og:image': 'mxc://s/abc'}, {'matched_url': 'javascript:x', 'og:title': 'bad'}]})
        self.assertEqual(len(got['links']), 1)
        self.assertEqual(got['links'][0]['mxc'], 'mxc://s/abc')
        a = self.store.identity('whatsapp', '!l', 'Lia')
        self.store.add_message('$l', a, 'x', False, 'see https://ex.com/a', 5, media=got)
        row = self.store.messages(a['person_id'])[0] if hasattr(self.store, 'messages') else None
        if row is not None:
            self.assertNotIn('mxc', json.dumps(row.get('links')))
            self.assertTrue(row['links'][0]['image'])

    def test_link_previews_skip_email_domains(self):
        from unified import link_previews
        card = lambda u: {'matched_url': u, 'og:title': 'T'}
        only_mail = {'body': 'write to someone@aiwizards.com', 'com.beeper.linkpreviews': [card('https://aiwizards.com/')]}
        self.assertIsNone(link_previews(only_mail))
        self.assertIsNone(link_previews({'body': 'mailto:x@www.aiwizards.com', 'com.beeper.linkpreviews': [card('http://www.aiwizards.com')]}))
        both = {'body': 'x@aiwizards.com and https://ex.com/a', 'com.beeper.linkpreviews': [card('https://aiwizards.com'), card('https://ex.com/a')]}
        self.assertEqual([l['url'] for l in link_previews(both)['links']], ['https://ex.com/a'])
        bare = {'body': 'x@aiwizards.com, site: aiwizards.com', 'com.beeper.linkpreviews': [card('https://aiwizards.com')]}
        self.assertEqual(len(link_previews(bare)['links']), 1)
        # A preview whose host is not written in the text at all (a shortened or formatted link) stays as before.
        self.assertEqual(len(link_previews({'body': 'look', 'com.beeper.linkpreviews': [card('https://ex.com/a')]})['links']), 1)

    def test_mark_unread_makes_newest_incoming_unread(self):
        a = self.store.identity('whatsapp', '!u', 'Uma')
        self.store.add_message('$1', a, 'x', False, 'hi', 10)
        self.store.add_message('$2', a, 'me', True, 'yo', 20)
        with self.store.db() as db:
            db.execute('UPDATE identity SET last_read_ts=20 WHERE id=?', (a['id'],))
        unread = lambda: next(p for p in self.store.people('person') if p['id'] == a['person_id'])['unread']
        self.assertEqual(unread(), 0)
        self.store.mark_unread(a['person_id'])
        self.assertEqual(unread(), 1)

    def test_merge_suggestions_cross_network_only_and_dismissable(self):
        a = self.store.identity('whatsapp', '!a', 'Ana Souza')
        b = self.store.identity('instagram', '!b', 'ana souza')
        self.store.identity('whatsapp', '!c', 'Ana Souza')  # same network twice: never paired with the first
        for ident, ts in ((a, 1), (b, 2)):
            self.store.add_message('$' + ident['address'], ident, 'x', False, 'hi', ts)
        rows = self.store.merge_suggestions()['suggestions']
        self.assertEqual(len(rows), 1)
        nets = [p['networks'] for p in rows[0]['people']]
        self.assertEqual(sorted(n[0] for n in nets), ['instagram', 'whatsapp'])
        self.store.dismiss_merge(rows[0]['id'])
        self.assertEqual(self.store.merge_suggestions()['suggestions'], [])

    def test_group_kind_upgrade_and_network_tags_dropped(self):
        a = self.store.identity('whatsapp', '!g', 'Book club (WA)')
        self.assertEqual(a['label'], 'Book club')
        self.assertEqual(self.store.identity('whatsapp', '!g', 'Book club', 'group')['kind'], 'group')
        b = self.store.identity('whatsapp', '!p', 'Ana')
        self.store.refresh_label(b, 'Ana Souza (WA)')
        self.assertEqual(self.store.person(b['person_id'])['display_name'], 'Ana Souza')
        with self.store.db() as db:
            db.execute("UPDATE person SET display_name='Kim (WA)' WHERE id=?", (b['person_id'],))
            db.execute("INSERT OR REPLACE INTO room_meta(room,json) VALUES('!p', ?)", (json.dumps({'kind': 'group'}),))
        self.store.migrate()
        self.assertEqual(self.store.person(b['person_id'])['display_name'], 'Kim')
        self.assertEqual(self.store.person(b['person_id'])['identities'][0]['kind'], 'group')

    def test_auto_create_deduplicates_and_preserves_rename(self):
        a = self.store.identity('telegram', '!one', 'Alice')
        self.store.update(a['person_id'], {'display_name': 'Alice Thai', 'language': 'th'})
        b = self.store.identity('telegram', '!one', 'Upstream rename')
        self.assertEqual(a['id'], b['id'])
        self.assertEqual(self.store.people(chats=False)[0]['display_name'], 'Alice Thai')
        self.assertEqual(len(self.store.people(chats=False)), 1)

    def test_merge_unmerge_keeps_messages_and_last_used_route(self):
        a = self.store.identity('telegram', '!one', 'Alice')
        b = self.store.identity('messenger', 'abc', 'Alice 2')
        self.store.add_message('a', a, 'alice', False, 'hello', 100)
        self.store.add_message('b', b, 'alice', False, 'hi', 200)
        merged = self.store.merge(a['person_id'], b['person_id'])
        self.assertEqual(merged['identities'][0]['id'], b['id'])
        self.assertEqual([m['network'] for m in self.store.messages(a['person_id'])], ['telegram', 'messenger'])
        self.store.update(a['person_id'], {'preferred_identity': b['id']})
        new = self.store.unmerge(a['person_id'], b['id'])
        self.assertEqual(len(self.store.people(chats=False)), 2)
        self.assertEqual(self.store.messages(new['id'])[0]['original'], 'hi')
        self.assertIsNone(self.store.person(a['person_id'])['preferred_identity'])

    def test_group_labels_and_person_merge_rejection(self):
        group = self.store.identity('telegram', '!group', 'Family', 'group')
        person = self.store.identity('messenger', 'abc', 'Alice')
        self.store.labels(group['id'], ['Family', 'Family', 'Friends'])
        self.assertEqual(self.store.people('group', chats=False)[0]['labels'], ['Family', 'Friends'])
        with self.assertRaises(EngineError): self.store.merge(person['person_id'], group['person_id'])
        self.assertEqual(self.store.labels(person['id'], ['Family'])['labels'], ['Family'])  # people carry labels too
        with self.assertRaises(EngineError): self.store.labels('missing', ['Family'])

    def test_label_catalogue_seeds_once_and_lists_empty_labels(self):
        names = lambda: [x['name'] for x in self.store.label_catalog()['labels']]
        self.assertEqual(names(), ['WizardOS'])  # one-time seed, empty and catalogued
        self.assertEqual(self.store.label_catalog()['labels'][0]['chats'], 0)
        self.store.delete_label('wizardos')  # case-insensitive
        self.assertEqual(names(), [])
        self.assertEqual(PeopleStore(self.store.path).label_catalog()['labels'], [])  # a deleted seed never returns on restart

    def test_label_create_rename_delete_and_validation(self):
        made = self.store.create_label('  Family   trip ')
        self.assertEqual(made['label'], 'Family trip')
        self.assertEqual(self.store.create_label('family TRIP')['label'], 'Family trip')  # no duplicates
        self.assertEqual(sorted(x['name'] for x in made['labels']), ['Family trip', 'WizardOS'])
        for bad in ('', '   ', 'x' * 65, 5, None, 'a\x01b'):
            with self.assertRaises(EngineError): self.store.create_label(bad)
        with self.assertRaises(EngineError): self.store.rename_label('Nope', 'X')
        with self.assertRaises(EngineError): self.store.delete_label('Nope')
        renamed = self.store.rename_label('Family trip', 'Trip')
        self.assertEqual(sorted(x['name'] for x in renamed['labels']), ['Trip', 'WizardOS'])

    def test_any_chat_incl_people_carries_labels_and_merged_person_applies_to_every_identity(self):
        group = self.store.identity('telegram', '!g', 'Team', 'group')
        a = self.store.identity('telegram', '!one', 'Alice')
        b = self.store.identity('messenger', 'abc', 'Alice 2')
        solo = self.store.identity('signal', '+1', 'Bob')
        for i, ident in enumerate((group, a, b, solo)): self.store.add_message('$%d' % i, ident, 'x', False, 'hi', 100 + i)
        merged = self.store.merge(a['person_id'], b['person_id'])
        before = self.store.seq
        out = self.store.person_labels(merged['id'], ['WizardOS', 'wizardos', 'Ideas'])
        self.assertEqual(out['labels'], ['Ideas', 'WizardOS'])
        self.assertGreater(self.store.seq, before)  # open views are told
        self.assertEqual([x['name'] for x in out['catalog']], ['Ideas', 'WizardOS'])  # the catalogue rides along
        self.store.person_labels(group['person_id'], ['WizardOS'])
        self.store.person_labels(solo['person_id'], ['WizardOS'])
        by_name = {p['display_name']: p for p in self.store.people() + self.store.people('group')}
        self.assertEqual(by_name['Alice 2']['labels'] if 'Alice 2' in by_name else by_name['Alice']['labels'], ['Ideas', 'WizardOS'])
        self.assertEqual(by_name['Team']['labels'], ['WizardOS'])
        self.assertEqual(by_name['Bob']['labels'], ['WizardOS'])
        with self.store.db() as db:  # every identity of the merged person
            self.assertEqual(db.execute('SELECT COUNT(*) FROM room_label WHERE label=?', ('Ideas',)).fetchone()[0], 2)
        counts = {x['name']: x['chats'] for x in self.store.label_catalog()['labels']}
        self.assertEqual(counts, {'Ideas': 1, 'WizardOS': 3})  # merged person counts once
        with self.assertRaises(EngineError): self.store.person_labels('nobody', ['A'])
        with self.assertRaises(EngineError): self.store.person_labels(solo['person_id'], ['L%d' % n for n in range(21)])
        self.assertEqual(self.store.person_labels(solo['person_id'], [])['labels'], [])  # clearing keeps the label itself
        self.assertIn('WizardOS', [x['name'] for x in self.store.label_catalog()['labels']])

    def test_rename_moves_chats_merge_on_collision_and_delete_keeps_chats(self):
        a = self.store.identity('telegram', '!a', 'A'); b = self.store.identity('telegram', '!b', 'B')
        for i, ident in enumerate((a, b)): self.store.add_message('$%d' % i, ident, 'x', False, 'hi', 100 + i)
        self.store.person_labels(a['person_id'], ['Old']); self.store.person_labels(b['person_id'], ['Other'])
        self.store.rename_label('Old', 'New')
        labels = lambda pid: next(p for p in self.store.people() if p['id'] == pid)['labels']
        self.assertEqual(labels(a['person_id']), ['New'])
        out = self.store.rename_label('New', 'other')  # onto an existing label: merged into it
        self.assertEqual(out['label'], 'Other')
        self.assertEqual((labels(a['person_id']), labels(b['person_id'])), (['Other'], ['Other']))
        self.assertEqual({x['name']: x['chats'] for x in out['labels']}['Other'], 2)
        self.store.delete_label('Other')
        self.assertEqual((labels(a['person_id']), labels(b['person_id'])), ([], []))
        self.assertEqual(len(self.store.people()), 2)  # chats and messages untouched
        self.assertEqual(len(self.store.messages(a['person_id'])), 1)

    def test_migration_keeps_existing_labels_and_data(self):
        group = self.store.identity('telegram', '!old', 'Old group', 'group')
        with self.store.db() as db:  # an install from before the catalogue: legacy room_label rows, no catalogue
            db.execute('DROP TABLE label_catalog'); db.execute("DELETE FROM kv WHERE key='label_seed_v1'")
            db.execute('INSERT INTO room_label VALUES (?,?)', (group['id'], 'Legacy'))
        again = PeopleStore(self.store.path)
        self.assertEqual(sorted(x['name'] for x in again.label_catalog()['labels']), ['Legacy', 'WizardOS'])
        self.assertEqual(again.people('group', chats=False)[0]['labels'], ['Legacy'])

    def test_identity_cannot_be_assigned_to_unrelated_person(self):
        a = self.store.identity('telegram', '!a', 'A')
        b = self.store.identity('telegram', '!b', 'B')
        with self.assertRaises(EngineError): self.store.update(a['person_id'], {'preferred_identity': b['id']})

    def test_persist_and_dedupe(self):
        a = self.store.identity('telegram', '!a', 'A')
        for _ in range(2): self.store.add_message('$same', a, 'a', False, 'hello', 100)
        again = PeopleStore(self.store.path)
        self.assertEqual(len(again.messages(a['person_id'])), 1)


class UnifiedTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.engine = Mock()
        self.engine.status.return_value = {'state': 'locked'}
        self.inbox = UnifiedInbox(self.tmp.name, self.engine)
        self.a = self.inbox.store.identity('telegram', '!a', 'Alice')

    def test_all_deleted_removal_is_carried_by_change_feed(self):
        self.inbox.store.add_message('$gone', self.a, 'alice', False, 'spam', 100)
        before = self.inbox.store.seq
        self.inbox.store.redact('$gone')
        result = self.inbox.updates(before, 0)
        self.assertEqual(result['removed'], [self.a['person_id']])
        self.assertEqual(result['people'], [])
        self.assertTrue(result['messages'][self.a['person_id']][0]['deleted'])
        self.assertGreater(result['seq'], before)
        before = result['seq']
        self.inbox.store.add_message('$back', self.a, 'alice', False, 'hello again', 200)
        result = self.inbox.updates(before, 0)
        self.assertEqual(result['removed'], [])
        self.assertEqual(result['people'][0]['unread'], 1)

    def test_transcript_persists_and_is_carried_by_change_feed(self):
        self.inbox.store.add_message('$voice', self.a, 'alice', False, '', 100, msgtype='m.audio', media={'voice': True, 'mime': 'audio/ogg'})
        before = self.inbox.store.seq
        path = '/api/unified/messages/%24voice/transcript'
        self.assertEqual(self.inbox.dispatch('POST', path, {'text': '  Hello from Miguel  '}), {'id': '$voice', 'text': 'Hello from Miguel'})
        self.assertGreater(self.inbox.store.seq, before)
        self.assertEqual(self.inbox.store.since(before)[0][0]['transcript'], 'Hello from Miguel')
        again = PeopleStore(self.inbox.store.path)
        self.assertEqual(again.messages(self.a['person_id'])[0]['transcript'], 'Hello from Miguel')
        self.assertEqual(self.inbox.dispatch('POST', path, {'text': 'race from another device'})['text'], 'Hello from Miguel')
        self.inbox.store.redact('$voice')
        self.assertIsNone(self.inbox.store.message('$voice')['transcript'])
        with self.assertRaises(EngineError): self.inbox.dispatch('POST', path, {'text': 'resurrect'})

    def test_transcript_is_tidied_with_no_switch_only_through_the_tinfoil_app_link(self):
        # Issue 861: on for everyone, also when an old switches.json still says tidy-transcripts is off. The one model
        # call goes through the Wizard Tinfoil app link (self.tinfoil.chat), with the Catch me up models, never
        # another route.
        if self.inbox.switches.path:
            self.inbox.switches.path.write_text('{"switches": {"tidy-transcripts": false}}')
        calls = []
        class Link:
            def chat(self, payload, timeout, *want):
                calls.append((payload['messages'][-1]['content'], timeout, want))
                return 'See you at seven.'
        self.inbox.tinfoil = Link()
        self.inbox.store.add_message('$on', self.a, 'alice', False, '', 100, msgtype='m.audio', media={'voice': True})
        saved = self.inbox.dispatch('POST', '/api/unified/messages/%24on/transcript', {'text': ' see you at seven '})
        self.assertEqual(saved['text'], 'See you at seven.')
        self.assertEqual(calls, [('see you at seven', 90, unified.catchup.MODELS)])

    def test_transcript_is_raw_when_the_tinfoil_app_link_fails(self):
        # Issue 861: a removed link (NotLinked) or a failing Tinfoil app saves the raw text and never blocks.
        import tinfoil_link
        for n, err in enumerate([tinfoil_link.NotLinked(), OSError('connection refused'), ValueError('empty answer')]):
            class Link:
                def chat(self, *a, err=err):
                    raise err
            self.inbox.tinfoil = Link()
            ident = '$x%d' % n
            self.inbox.store.add_message(ident, self.a, 'alice', False, '', 100 + n, msgtype='m.audio', media={'voice': True})
            self.assertEqual(self.inbox.dispatch('POST', '/api/unified/messages/' + ident + '/transcript', {'text': 'see you at seven'})['text'],
                             'see you at seven')

    def test_transcript_paragraphs_formats_once_and_keeps_words(self):
        # Issue 248 (no switch since issue 861): paragraphs and punctuation added, words unchanged, cached.
        raw = 'hey its me so about saturday i can come at five then on sunday we could go hiking what do you think'
        formatted = "Hey, it's me. So about Saturday, I can come at five.\n\nThen on Sunday we could go hiking.  What do you think?"
        calls = []
        def complete(model, system, user):
            calls.append((model, user))
            return formatted
        self.inbox.transcript_complete = complete
        self.inbox.store.add_message('$v1', self.a, 'alice', False, '', 100, msgtype='m.audio', media={'voice': True})
        path = '/api/unified/messages/%24v1/transcript'
        saved = self.inbox.dispatch('POST', path, {'text': '  ' + raw + ' '})['text']
        self.assertEqual(saved, "Hey, it's me. So about Saturday, I can come at five.\n\nThen on Sunday we could go hiking. What do you think?")
        self.assertEqual(calls, [('glm-5-3', raw)])
        # A retry (or a second voice note with the same words) uses the cached result, never a second call.
        self.inbox.store.add_message('$v2', self.a, 'alice', False, '', 101, msgtype='m.audio', media={'voice': True})
        self.assertEqual(self.inbox.dispatch('POST', '/api/unified/messages/%24v2/transcript', {'text': raw})['text'], saved)
        # An already saved transcript never calls the model again.
        self.inbox.dispatch('POST', path, {'text': 'other words entirely'})
        self.assertEqual(len(calls), 1)

    def test_transcript_paragraphs_falls_back_to_raw(self):
        # Issue 248: a failing, rewording or dropping formatter saves the raw transcript and never blocks.
        raw = 'ok see you at the station at seven'
        outcomes = [EngineError('upstream_unavailable', 'down', 503), 'Okay, see you at the station at seven.',
                    'See you at the station.', 'OK, see you at the train station at seven.', '']
        for n, outcome in enumerate(outcomes):
            def complete(model, system, user, outcome=outcome):
                if isinstance(outcome, Exception): raise outcome
                return outcome
            self.inbox.transcript_complete = complete
            ident = '$f%d' % n
            self.inbox.store.add_message(ident, self.a, 'alice', False, '', 200 + n, msgtype='m.audio', media={'voice': True})
            self.assertEqual(self.inbox.dispatch('POST', '/api/unified/messages/' + ident + '/transcript', {'text': raw})['text'], raw, outcome)
        with self.inbox.store.db() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM translation').fetchone()[0], 0)
        # The real route with no Tinfoil app link is a failure too: raw is saved.
        del self.inbox.transcript_complete
        self.inbox.store.add_message('$f9', self.a, 'alice', False, '', 300, msgtype='m.audio', media={'voice': True})
        self.assertEqual(self.inbox.dispatch('POST', '/api/unified/messages/%24f9/transcript', {'text': raw})['text'], raw)

    def test_transcript_formatted_compares_only_letters_and_digits(self):
        from unified import transcript_formatted
        self.assertEqual(transcript_formatted('a b c', '```\nA, b.\n\n\nC!\n```'), 'A, b.\n\nC!')
        self.assertEqual(transcript_formatted('sawasdee krub', 'Sawasdee, krub.'), 'Sawasdee, krub.')
        self.assertIsNone(transcript_formatted('two cats', 'Two dogs.'))
        self.assertIsNone(transcript_formatted('two cats', None))

    def test_transcript_rejects_missing_non_audio_empty_and_oversized(self):
        self.inbox.store.add_message('$text', self.a, 'alice', False, 'hello', 100)
        self.inbox.store.add_message('$voice', self.a, 'alice', False, '', 101, msgtype='m.audio', media={'voice': True})
        for ident, value in [('$missing', 'x'), ('$text', 'x'), ('$voice', ''), ('$voice', 'x' * 100001), ('$voice', None)]:
            with self.assertRaises(EngineError): self.inbox.dispatch('POST', '/api/unified/messages/' + ident + '/transcript', {'text': value})

    def test_my_qr_codes_follow_connected_accounts_and_keep_extras(self):
        self.inbox.own_profiles = lambda: [
            ('telegram', {'id': '1', 'state': {'state_event': 'CONNECTED'}, 'profile': {'username': 'JamesDeFleur', 'name': 'James'}}),
            ('whatsapp', {'id': '15550100', 'state': {'state_event': 'CONNECTED'}, 'profile': {}}),
            ('instagram', {'id': '9', 'state': {'state_event': 'CONNECTED'}, 'profile': {'username': 'james.df'}}),
            ('line', {'id': 'u1', 'state': {'state_event': 'CONNECTED'}, 'profile': {}}),
            ('twitter', {'id': '7', 'state': {'state_event': 'BAD_CREDENTIALS'}, 'profile': {'username': 'gone'}})]
        first = self.inbox.dispatch('GET', '/api/unified/qr-codes', {})
        self.assertEqual([(c['network'], c['value']) for c in first['codes']], [('telegram', 'JamesDeFleur'), ('whatsapp', '+15550100'), ('instagram', 'james.df')])
        self.assertTrue(all(c['auto'] for c in first['codes']))
        self.assertEqual(first['name'], 'James')
        # Extras persist; a duplicate of a connected account and auto rows are never stored.
        codes = first['codes'] + [{'network': 'telegram', 'value': ' @JamesDeFleur ', 'label': ''}, {'network': 'email', 'value': 'j@x.io', 'label': 'Work'}]
        out = self.inbox.dispatch('POST', '/api/unified/qr-codes', {'codes': codes, 'hidden': ['instagram:james.df']})
        self.assertEqual([(c['network'], c['value']) for c in out['codes']], [('telegram', 'JamesDeFleur'), ('whatsapp', '+15550100'), ('email', 'j@x.io')])
        self.assertEqual(out['hidden'], ['instagram:james.df'])
        again = UnifiedInbox(self.tmp.name, self.engine)
        again.own_profiles = lambda: []
        self.assertEqual(again.dispatch('GET', '/api/unified/qr-codes', {})['codes'], [{'network': 'email', 'value': 'j@x.io', 'label': 'Work'}])
        for bad in [None, [{'network': 'myspace', 'value': 'x'}], [{'network': 'x', 'value': ''}], [{'network': 'x', 'value': 'a', 'label': 'l' * 81}], [{'network': 'x', 'value': 'a'}] * 25]:
            with self.assertRaises(EngineError): self.inbox.dispatch('POST', '/api/unified/qr-codes', {'codes': bad})

    def test_dormant_status_does_not_contact_telegram(self):
        with patch('unified.http') as request:
            self.assertEqual(self.inbox.telegram_status()['state'], 'not_configured')
            with self.assertRaises(EngineError) as err: self.inbox.provision('/login/start/qr', 'POST', {})
            self.assertEqual(err.exception.code, 'telegram_not_configured')
            request.assert_not_called()

    def test_telegram_code_step_survives_leaving_the_app(self):
        code_step = {'login_id': 'L1', 'type': 'user_input', 'step_id': 'fi.mau.telegram.code',
                     'user_input': {'fields': [{'id': 'code', 'type': 'code', 'name': 'Code'}]}}
        responses = {'/login/start/phone': {'login_id': 'L1', 'type': 'user_input', 'step_id': 'fi.mau.telegram.phone', 'user_input': {'fields': []}},
                     '/login/step/L1/fi.mau.telegram.phone/user_input': code_step,
                     '/whoami': {'logins': [], 'login_flows': [{'id': 'phone'}]}}
        self.inbox.telegram_configured = lambda: True
        self.inbox.matrix_token = lambda: 'x'
        self.inbox.provision = lambda path, method='GET', body=None: responses[path]
        self.inbox.dispatch('POST', '/api/unified/telegram/start', {'flow': 'phone'})
        self.inbox.dispatch('POST', '/api/unified/telegram/step', {'login_id': 'L1', 'step_id': 'fi.mau.telegram.phone', 'type': 'user_input', 'fields': {'phone_number': '+15550000000'}})
        status = self.inbox.dispatch('GET', '/api/unified/telegram/status', {})
        self.assertEqual(status['pending_login'], code_step)
        self.assertNotIn('+1555', json.dumps(status))
        responses['/login/cancel/L1'] = {}
        self.inbox.dispatch('POST', '/api/unified/telegram/cancel', {'login_id': 'L1'})
        self.assertIsNone(self.inbox.dispatch('GET', '/api/unified/telegram/status', {})['pending_login'])

    def test_pending_telegram_login_expires(self):
        self.inbox.remember_login({'login_id': 'L2', 'type': 'user_input'})
        self.inbox._pending_login['at'] -= self.inbox.PENDING_LOGIN_SECONDS + 1
        self.assertIsNone(self.inbox.pending_login())

    def test_translation_failure_allows_explicit_original_only(self):
        self.inbox.store.update(self.a['person_id'], {'language': 'th'})
        preview = self.inbox.preview(self.a['person_id'], {'text': 'Hello'})
        self.assertTrue(preview['error'])
        with self.assertRaises(EngineError): self.inbox.confirm(self.a['person_id'], {'preview_id': preview['id']})
        self.inbox.mx = Mock(return_value={'event_id': '$out'})
        result = self.inbox.confirm(self.a['person_id'], {'preview_id': preview['id'], 'send_original': True})
        self.assertEqual(result['event_id'], '$out')
        self.assertEqual(self.inbox.mx.call_args.args[2]['body'], 'Hello')
        self.inbox.confirm(self.a['person_id'], {'preview_id': preview['id'], 'send_original': True})
        self.assertEqual(self.inbox.mx.call_count, 1)

    def test_confirm_uses_server_preview_not_client_translation(self):
        self.inbox.store.update(self.a['person_id'], {'language': 'th'})
        self.inbox.translator.translate = Mock(return_value=('สวัสดี', None))
        preview = self.inbox.preview(self.a['person_id'], {'text': 'Hello'})
        self.inbox.mx = Mock(return_value={'event_id': '$out'})
        self.inbox.confirm(self.a['person_id'], {'preview_id': preview['id'], 'translated': 'tampered'})
        self.assertEqual(self.inbox.mx.call_args.args[2]['body'], 'สวัสดี')
        message = self.inbox.store.messages(self.a['person_id'])[0]
        self.assertEqual((message['original'], message['translated']), ('สวัสดี', 'Hello'))

    def test_ambiguous_retry_preserves_transaction_id_and_payload(self):
        p = self.inbox.preview(self.a['person_id'], {'text': 'Hello'})
        self.inbox.mx = Mock(side_effect=EngineError('timeout', 'Timeout', 503))
        with self.assertRaises(EngineError): self.inbox.confirm(self.a['person_id'], {'preview_id': p['id']})
        with self.assertRaises(EngineError): self.inbox.confirm(self.a['person_id'], {'preview_id': p['id'], 'send_original': True})
        self.inbox.mx.side_effect = None
        self.inbox.mx.return_value = {'event_id': '$out'}
        self.inbox.confirm(self.a['person_id'], {'preview_id': p['id']})
        self.assertEqual(self.inbox.mx.call_args_list[0], self.inbox.mx.call_args_list[1])

    def test_translation_cache_and_incoming_original(self):
        root = Path(self.tmp.name) / 'unified'
        (root / 'secrets.json').write_text(json.dumps({'translation_token': 'test'}))
        with patch('unified.http', return_value={'text': 'Hello', 'error': None}) as request:
            self.inbox.store.update(self.a['person_id'], {'language': 'th'})
            self.inbox.store.add_message('$thai', self.a, 'alice', False, 'สวัสดี', 10)
            # Opening never waits on the model: the line is queued and arrives via the change feed.
            first = self.inbox.timeline(self.a['person_id'])
            self.assertTrue(first['translating'])
            self.assertEqual(request.call_count, 0)
            self.inbox.translate_pending()
            message = self.inbox.timeline(self.a['person_id'])['messages'][0]
            self.assertEqual((message['translated'], message['original']), ('Hello', 'สวัสดี'))
            self.inbox.timeline(self.a['person_id'])
            self.inbox.translate_pending()
            self.assertEqual(request.call_count, 1)

    def test_device_auto_translate_queues_nothing_for_that_view(self):
        # Issue 204 (on for everyone): a view that translates on the device (?translate=device) gets no background
        # Tinfoil queue; a view without a built-in translator keeps the queue.
        self.inbox.translator.translate = Mock(return_value=('Hello', None))
        self.inbox.store.update(self.a['person_id'], {'language': 'th'})
        self.inbox.store.add_message('$thai', self.a, 'alice', False, 'สวัสดี', 10)
        self.inbox.store.add_message('$thai2', self.a, 'alice', False, 'ขอบคุณ', 11)
        first = self.inbox.dispatch('GET', '/api/unified/people/' + self.a['person_id'], {}, {'translate': ['device']})
        self.assertFalse(first['translating'])
        self.inbox.translate_pending()
        self.assertEqual(self.inbox.translator.translate.call_count, 0)
        self.assertIsNone(first['messages'][-1]['translated'])
        other = self.inbox.timeline(self.a['person_id'])  # e.g. a phone with no built-in translator
        self.assertTrue(other['translating'])
        self.inbox.translate_pending()
        self.assertEqual(self.inbox.translator.translate.call_count, 2)

    def test_box_translate_sends_every_translation_to_the_box_model(self):
        # Issue 209 (on for everyone, no switch): auto-translate (background queue), Translate and the send preview ask the
        # worker's own model on the box (engine box, with the chat's language as source), never Tinfoil.
        root = Path(self.tmp.name) / 'unified'
        (root / 'secrets.json').write_text(json.dumps({'translation_token': 'test'}))
        self.inbox.store.update(self.a['person_id'], {'language': 'th'})
        self.inbox.store.add_message('$thai', self.a, 'alice', False, 'สวัสดี', 10)
        self.inbox.store.add_message('$thai2', self.a, 'alice', False, 'ขอบคุณ', 11)
        # A value stored for the removed switch is ignored (and dropped on the next write).
        self.inbox.switches.path.write_text(json.dumps({'switches': {'box-translate': False}}))
        with patch('unified.http', return_value={'text': 'Hello', 'error': None}) as request:
            self.assertTrue(self.inbox.timeline(self.a['person_id'])['translating'])
            self.inbox.translate_pending()
            self.inbox.translate_message('$thai2')
            self.inbox.preview(self.a['person_id'], {'text': 'Hi'})
        bodies = [c.args[3] for c in request.call_args_list]
        self.assertEqual(bodies[0], {'text': 'สวัสดี', 'language': 'en', 'engine': 'box', 'source': 'th'})
        self.assertIn({'text': 'ขอบคุณ', 'language': 'en', 'engine': 'box', 'source': 'th'}, bodies)
        self.assertEqual(bodies[-1], {'text': 'Hi', 'language': 'th', 'engine': 'box', 'source': None})
        self.assertEqual(self.inbox.store.messages(self.a['person_id'])[0]['translated'], 'Hello')
        self.assertTrue(all(b.get('engine') == 'box' for b in bodies))

    def test_box_translate_first_use_retries_instead_of_keeping_the_error(self):
        # Issue 209: while the box's model downloads, the message shows "getting ready" and is queued again on the
        # next open; once the model is there it is translated.
        root = Path(self.tmp.name) / 'unified'
        (root / 'secrets.json').write_text(json.dumps({'translation_token': 'test'}))
        self.inbox.store.update(self.a['person_id'], {'language': 'th'})
        self.inbox.store.add_message('$thai', self.a, 'alice', False, 'สวัสดี', 10)
        ready = {'text': 'สวัสดี', 'error': 'Your Wizard is getting its Thai translator ready', 'preparing': True}
        with patch('unified.http', return_value=ready):
            self.inbox.timeline(self.a['person_id'])
            self.inbox.translate_pending()
        message = self.inbox.store.messages(self.a['person_id'])[0]
        self.assertEqual((message['translated'], message['translation_error']), (None, ready['error']))
        with patch('unified.http', return_value={'text': 'Hello', 'error': None}):
            self.assertTrue(self.inbox.timeline(self.a['person_id'])['translating'])
            self.inbox.translate_pending()
        message = self.inbox.store.messages(self.a['person_id'])[0]
        self.assertEqual((message['translated'], message['translation_error']), ('Hello', None))

    def test_device_translated_preview_skips_tinfoil(self):
        # Issue 204 (on for everyone): the send preview binds this browser's translation; a body without on_device is
        # translated by the box.
        self.inbox.store.update(self.a['person_id'], {'language': 'th'})
        self.inbox.translator.translate = Mock(return_value=('สวัสดี (Tinfoil)', None))
        body = {'text': 'Hello', 'translated': 'สวัสดี', 'on_device': True}
        on = self.inbox.dispatch('POST', '/api/unified/people/' + self.a['person_id'] + '/preview', dict(body))
        self.assertEqual((on['translated'], on['error'], self.inbox.translator.translate.call_count), ('สวัสดี', None, 0))
        self.assertEqual(self.inbox.preview(self.a['person_id'], {'text': 'Hello', 'translated': 'x'})['translated'], 'สวัสดี (Tinfoil)')
        self.inbox.mx = Mock(return_value={'event_id': '$out'})
        self.inbox.confirm(self.a['person_id'], {'preview_id': on['id']})
        self.assertEqual(self.inbox.mx.call_args.args[2]['body'], 'สวัสดี')
        message = self.inbox.store.messages(self.a['person_id'])[0]
        self.assertEqual((message['original'], message['translated']), ('สวัสดี', 'Hello'))

    def test_without_auto_translate_cache_is_kept_for_the_tap_toggle(self):
        # The view shows the original by default and uses the cache only when the owner taps Translate.
        self.inbox.store.add_message('$thai', self.a, 'alice', False, 'สวัสดี', 10, 'Hello')
        message = self.inbox.timeline(self.a['person_id'])['messages'][0]
        self.assertEqual(message['translated'], 'Hello')
        self.assertIsNone(message['translation_error'])
        self.assertEqual(message['original'], 'สวัสดี')
        self.assertEqual(self.inbox.store.messages(self.a['person_id'])[0]['translated'], 'Hello')

    def test_tap_translate_calls_model_once_and_only_for_incoming(self):
        from unittest.mock import Mock
        self.inbox.store.add_message('$in', self.a, 'alice', False, 'สวัสดีครับ', 11)
        self.inbox.store.add_message('$out', self.a, 'me', True, 'Hi there', 12)
        self.inbox.translator.translate = Mock(return_value=('Hello', None))
        first = self.inbox.dispatch('POST', '/api/unified/messages/$in/translate', {})
        second = self.inbox.dispatch('POST', '/api/unified/messages/$in/translate', {})
        self.assertEqual((first['translated'], second['translated']), ('Hello', 'Hello'))
        self.assertEqual(self.inbox.translator.translate.call_count, 1)
        with self.assertRaises(Exception):
            self.inbox.dispatch('POST', '/api/unified/messages/$out/translate', {})

    def test_tap_translate_bumps_seq_and_says_preparing(self):
        # Issue 923: a stored translation reaches every open view through the change feed, and a model still
        # downloading answers preparing: true (the page asks again by itself) without storing anything.
        from unittest.mock import Mock
        from unified import Preparing
        self.inbox.store.add_message('$in', self.a, 'alice', False, 'สวัสดีครับ', 11)
        self.inbox.translator.translate = Mock(return_value=('สวัสดีครับ', Preparing('Getting the translator ready')))
        seq = self.inbox.store.seq
        waiting = self.inbox.dispatch('POST', '/api/unified/messages/$in/translate', {})
        self.assertEqual(waiting, {'id': '$in', 'translated': None, 'error': 'Getting the translator ready', 'preparing': True})
        self.assertEqual(self.inbox.store.seq, seq)
        self.inbox.translator.translate = Mock(return_value=('Hello', None))
        done = self.inbox.dispatch('POST', '/api/unified/messages/$in/translate', {})
        self.assertEqual(done, {'id': '$in', 'translated': 'Hello', 'error': None})
        feed = self.inbox.updates(seq, 0)
        self.assertEqual([m['translated'] for m in feed['messages'][self.a['person_id']]], ['Hello'])

    def test_chat_list_cost_follows_chats_not_messages(self):
        store = PeopleStore(Path(self.tmp.name) / 'speed.db')
        ids = [store.identity('telegram', '!p%d' % n, 'P%d' % n) for n in range(100)]
        with store.db() as db:
            db.executemany('INSERT INTO message(id,identity_id,sender,outgoing,original,translated,timestamp) VALUES (?,?,?,?,?,?,?)', [('e%d' % n, ids[n % 100]['id'], 'x', 0, 'hi', None, n) for n in range(30000)])
        started = time.perf_counter(); chats = store.people()
        self.assertLess(time.perf_counter() - started, 0.25)
        self.assertEqual(len(chats), 100)
        self.assertEqual(chats[0]['last']['timestamp'], 29999)
        self.assertEqual([c['last']['timestamp'] for c in chats], sorted((c['last']['timestamp'] for c in chats), reverse=True))

    def test_english_people_trigger_no_model_calls(self):
        from unittest.mock import Mock
        self.inbox.store.add_message('$en', self.a, 'alice', False, 'See you at 7', 13)
        self.inbox.translator.translate = Mock(return_value=('x', None))
        self.inbox.timeline(self.a['person_id'])
        preview = self.inbox.preview(self.a['person_id'], {'text': 'Sounds good'})
        self.assertEqual(preview['translated'], 'Sounds good')
        self.inbox.translator.translate.assert_not_called()

    def test_media_and_notices_become_readable_lines(self):
        from unified import message_text
        ev = lambda t, c: {'type': t, 'content': c}
        self.assertEqual(message_text(ev('m.room.message', {'msgtype': 'm.text', 'body': 'hi'})), 'hi')
        self.assertEqual(message_text(ev('m.room.message', {'msgtype': 'm.image', 'body': 'IMG_1.jpg', 'filename': 'IMG_1.jpg'})), '[Photo]')
        self.assertEqual(message_text(ev('m.room.message', {'msgtype': 'm.image', 'body': 'look', 'filename': 'IMG_1.jpg'})), '[Photo] look')
        self.assertEqual(message_text(ev('m.room.message', {'msgtype': 'm.file', 'body': 'deck.pdf'})), '[File] deck.pdf')
        self.assertEqual(message_text(ev('m.room.message', {'msgtype': 'm.emote', 'body': 'waves'})), '* waves')
        self.assertEqual(message_text(ev('m.sticker', {'body': '😀'})), '[Sticker] 😀')
        self.assertIsNone(message_text(ev('m.room.message', {'msgtype': 'm.text', 'body': 'x', 'm.relates_to': {'rel_type': 'm.replace'}})))
        self.assertIsNone(message_text(ev('m.reaction', {})))

    def test_setup_turns_on_recent_history_for_two_hundred_chats(self):
        import yaml
        import unified_setup
        with patch.dict('os.environ', {'TELEGRAM_API_ID': '12345', 'TELEGRAM_API_HASH': 'a' * 32}):
            unified_setup.setup(self.tmp.name)
        config = yaml.safe_load((Path(self.tmp.name) / 'telegram' / 'config.yaml').read_text())
        self.assertEqual((config['backfill']['enabled'], config['backfill']['max_initial_messages']), (True, 500))
        self.assertFalse(config['backfill']['queue']['enabled'])
        # Issue 451: Synapse moves to Postgres on every box, so the raised caps are the setup default.
        self.assertEqual(config['network']['sync']['login_sync_limit'], 200)
        self.assertFalse(config['backfill']['queue']['enabled'])
        self.assertTrue(config['double_puppet']['secrets']['messenger.internal'].startswith('as_token:'))
        home = json.loads((Path(self.tmp.name) / 'matrix' / 'homeserver.yaml').read_text())
        self.assertIn('/data/doublepuppet-registration.yaml', home['app_service_config_files'])
        reg = json.loads((Path(self.tmp.name) / 'matrix' / 'doublepuppet-registration.yaml').read_text())
        self.assertIsNone(reg['url'])
        self.assertEqual(reg['namespaces']['users'], [{'exclusive': False, 'regex': '@owner:messenger\\.internal'}])

    def test_left_telegram_room_is_forgotten(self):
        self.store = PeopleStore(Path(self.tmp.name) / 'forget.db')
        gone = self.store.identity('telegram', '!gone', 'Old')
        self.store.add_message('$g', gone, 'x', False, 'hi', 1)
        self.assertTrue(self.store.forget('telegram', '!gone'))
        self.assertEqual(self.store.people(chats=False), [])
        self.assertFalse(self.store.forget('telegram', '!gone'))

    def test_disconnect_cleans_bridged_copies(self):
        import yaml
        import unified_setup
        with patch.dict('os.environ', {'TELEGRAM_API_ID': '12345', 'TELEGRAM_API_HASH': 'a' * 32}):
            unified_setup.setup(self.tmp.name)
        config = yaml.safe_load((Path(self.tmp.name) / 'telegram' / 'config.yaml').read_text())
        self.assertTrue(config['bridge']['cleanup_on_logout']['enabled'])
        self.assertEqual(config['bridge']['cleanup_on_logout']['manual']['private'], 'delete')

    def test_tinfoil_not_linked_is_honest(self):
        # wizard-os issue 1623: the Tinfoil app link is the only route; without it nothing is called and it fails.
        self.inbox.tinfoil = None
        with patch('unified.http') as net, self.assertRaises(ValueError):
            self.inbox.catchup_complete('glm-5-3', 'sys', 'Hello')
        net.assert_not_called()

    def test_setup_secrets_stable_and_no_federation(self):
        with patch.dict(os.environ, {'TELEGRAM_API_ID': '', 'TELEGRAM_API_HASH': ''}):
            setup(self.tmp.name)
            first = json.loads((Path(self.tmp.name) / 'unified/secrets.json').read_text())
            setup(self.tmp.name)
        self.assertEqual(first, json.loads((Path(self.tmp.name) / 'unified/secrets.json').read_text()))
        config = json.loads((Path(self.tmp.name) / 'matrix/homeserver.yaml').read_text())
        self.assertFalse(config['enable_registration'])
        self.assertEqual(config['federation_domain_whitelist'], [])
        self.assertEqual(config['listeners'][0]['resources'][0]['names'], ['client'])


class SignalMvpTests(unittest.TestCase):
    """Speed + chat features: change feed, one-call send, relations, media proxy."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.engine = Mock()
        self.engine.status.return_value = {'state': 'locked'}
        self.inbox = UnifiedInbox(self.tmp.name, self.engine)
        self.a = self.inbox.store.identity('telegram', '!a', 'Alice')
        self.pid = self.a['person_id']
        self.inbox.matrix_token = lambda: 'x'
        self.inbox.rooms['!a'] = {'telegram': True, 'kind': 'person', 'label': 'Alice', 'names': {'@telegram_1:messenger.internal': 'Alice'}}

    def event(self, eid, content, etype='m.room.message', sender='@telegram_1:messenger.internal', ts=1000, **extra):
        return dict({'event_id': eid, 'type': etype, 'sender': sender, 'origin_server_ts': ts, 'content': content}, **extra)

    def ingest(self, *events):
        for e in events:
            self.inbox.ingest(self.a, self.inbox.rooms['!a'], e)

    def test_list_routes_never_touch_marmot_engine(self):
        self.engine.reset_mock()
        self.inbox.dispatch('GET', '/api/unified/people', {})
        self.inbox.dispatch('GET', '/api/unified/groups', {})
        self.inbox.dispatch('GET', '/api/unified/directory', {})
        self.inbox.dispatch('POST', '/api/unified/sync', {})
        self.engine.dms.assert_not_called()
        self.engine.identity.assert_not_called()

    def test_list_position_is_read_before_the_list(self):
        # Issue 336: a message landing while the list is read must not be covered by the answer's seq, or the view
        # would trust the older list over the feed's newer copy of that chat.
        self.ingest(self.event('$1', {'msgtype': 'm.text', 'body': 'hi'}))
        before, real = self.inbox.store.seq, self.inbox.store.people
        def people(*a, **k):
            rows = real(*a, **k)
            self.ingest(self.event('$2', {'msgtype': 'm.text', 'body': 'during the read'}, ts=2000))
            return rows
        self.inbox.store.people = people
        try:
            result = self.inbox.dispatch('GET', '/api/unified/people', {})
        finally:
            self.inbox.store.people = real
        self.assertEqual(result['seq'], before)
        self.assertGreater(self.inbox.store.seq, before)
        self.assertEqual(result['people'][0]['last']['text'], 'hi')

    def test_updates_feed_returns_new_rows_and_wakes_waiters(self):
        seq = self.inbox.store.seq
        self.assertEqual(self.inbox.updates(seq, 0)['messages'], {})
        import threading
        result = {}
        t = threading.Thread(target=lambda: result.update(self.inbox.updates(seq, 5)))
        t.start()
        time.sleep(0.2)
        started = time.time()
        self.ingest(self.event('$1', {'msgtype': 'm.text', 'body': 'hi'}))
        t.join(3)
        self.assertLess(time.time() - started, 1.5)
        self.assertEqual([m['original'] for m in result['messages'][self.pid]], ['hi'])
        self.assertEqual(result['people'][0]['unread'], 1)
        self.assertGreater(result['seq'], seq)

    def test_one_call_send_is_idempotent_by_client_id(self):
        self.inbox.mx = Mock(return_value={'event_id': '$sent'})
        body = {'text': 'hello', 'client_id': 'c-1234567890'}
        first = self.inbox.dispatch('POST', '/api/unified/people/%s/send' % self.pid, body)
        again = self.inbox.dispatch('POST', '/api/unified/people/%s/send' % self.pid, body)
        self.assertEqual(self.inbox.mx.call_count, 1)
        self.assertEqual(first['message']['id'], again['message']['id'])
        self.assertIn('/send/m.room.message/c-1234567890', self.inbox.mx.call_args.args[0])
        self.assertEqual(first['message']['client_id'], 'c-1234567890')

    def test_a_resent_id_with_a_different_message_is_refused(self):
        # Issue 913: a phone's saved send replays its client id; that id can never post something else. Not delivered
        # yet (the first try was cut off): a different message under it is refused, the same one goes once.
        self.inbox.mx = Mock(side_effect=[OSError('cut'), {'event_id': '$sent'}])
        route = '/api/unified/people/%s/send' % self.pid
        with self.assertRaises(OSError):
            self.inbox.dispatch('POST', route, {'text': 'hello', 'client_id': 'c-913-saved'})
        with self.assertRaises(EngineError) as err:
            self.inbox.dispatch('POST', route, {'text': 'hello again', 'client_id': 'c-913-saved'})
        self.assertEqual((err.exception.code, err.exception.status), ('send_id_reused', 409))
        self.assertEqual(self.inbox.mx.call_count, 1)
        sent = self.inbox.dispatch('POST', route, {'text': 'hello', 'client_id': 'c-913-saved'})
        self.assertEqual((sent['message']['original'], self.inbox.mx.call_count), ('hello', 2))
        # Delivered: the id answers with its stored message and posts nothing, whatever the resend carries.
        again = self.inbox.dispatch('POST', route, {'text': 'hello again', 'client_id': 'c-913-saved'})
        self.assertEqual((again['message']['id'], self.inbox.mx.call_count), (sent['message']['id'], 2))

    def test_a_send_cut_off_before_it_was_stored_resends_the_same_transaction(self):
        # Issue 913: the box reached Matrix but the answer was lost before the row was kept; the phone's resend
        # uses the same transaction id, which Matrix answers with the first event (never a second message).
        self.inbox.mx = Mock(side_effect=[OSError('cut'), {'event_id': '$sent'}])
        route = '/api/unified/people/%s/send' % self.pid
        with self.assertRaises(OSError):
            self.inbox.dispatch('POST', route, {'text': 'once', 'client_id': 'c-913-cutoff'})
        done = self.inbox.dispatch('POST', route, {'text': 'once', 'client_id': 'c-913-cutoff'})
        paths = [c.args[0] for c in self.inbox.mx.call_args_list]
        self.assertEqual(paths[0], paths[1])
        self.assertTrue(paths[0].endswith('/send/m.room.message/c-913-cutoff'))
        self.assertEqual(done['message']['client_id'], 'c-913-cutoff')

    def test_old_send_receipts_are_pruned(self):
        self.inbox.mx = Mock(return_value={'event_id': '$sent'})
        with self.inbox.store.db() as db:
            db.execute("INSERT INTO send_receipt VALUES ('c-old-receipt', ?, 'x', 1)", (self.pid,))
        self.inbox.dispatch('POST', '/api/unified/people/%s/send' % self.pid, {'text': 'hi', 'client_id': 'c-913-fresh'})
        with self.inbox.store.db() as db:
            self.assertEqual([r[0] for r in db.execute('SELECT client_id FROM send_receipt')], ['c-913-fresh'])

    def test_translated_chats_still_require_review(self):
        self.inbox.store.update(self.pid, {'language': 'th'})
        self.inbox.mx = Mock()
        with self.assertRaises(EngineError) as err:
            self.inbox.send(self.pid, {'text': 'hello', 'client_id': 'c-1234567890'})
        self.assertEqual(err.exception.code, 'review_required')
        self.inbox.mx.assert_not_called()

    def lines(self):
        with self.inbox.store.db() as db:
            return {r[0]: bool(r[1]) for r in db.execute('SELECT id,outgoing FROM message')}

    def test_lines_written_in_the_telegram_app_are_mine(self):
        me = '@telegram_42:messenger.internal'
        self.inbox.rooms['!a']['names'][me] = 'Alex'
        with self.inbox.store.db() as db:
            db.execute('INSERT OR REPLACE INTO room_meta VALUES (?,?)', ('!a', json.dumps(self.inbox.rooms['!a'])))
        self.ingest(self.event('$old', {'msgtype': 'm.text', 'body': 'sent from my phone'}, sender=me, ts=500),
                    self.event('$in', {'msgtype': 'm.text', 'body': 'hello'}, ts=400))
        self.assertEqual(self.lines(), {'$in': False, '$old': False})
        with patch.object(self.inbox, 'telegram_configured', return_value=True), patch.object(self.inbox, 'provision', return_value={'logins': [{'id': '42'}]}):
            self.inbox.learn_me()
        self.assertEqual(self.lines(), {'$in': False, '$old': True})
        chat = self.inbox.store.people()[0]
        self.assertEqual(chat['unread'], 0)
        self.ingest(self.event('$new', {'msgtype': 'm.text', 'body': 'again'}, sender=me, ts=900),
                    self.event('$r', {'msgtype': 'm.text', 'body': 'reply'}, ts=1000))
        self.assertTrue(self.lines()['$new'])
        self.assertEqual(self.inbox.store.people()[0]['unread'], 1)
        # Reading the chat in the Telegram app clears it here.
        self.inbox.ephemeral(self.a, [{'type': 'm.receipt', 'content': {'$r': {'m.read': {self.inbox.owner: {'ts': 1}}}}}])
        self.assertEqual(self.inbox.store.people()[0]['unread'], 0)
        # Survives a restart without asking the bridge again.
        self.assertIn(me, UnifiedInbox(self.tmp.name, self.engine).mine)

    def test_reply_reaction_edit_redaction_ingest(self):
        self.ingest(self.event('$q', {'msgtype': 'm.text', 'body': 'question?'}))
        self.ingest(self.event('$r', {'msgtype': 'm.text', 'body': '> <@x> question?\n\nanswer', 'm.relates_to': {'m.in_reply_to': {'event_id': '$q'}}}, sender='@owner:messenger.internal', ts=2000))
        self.ingest(self.event('$re', {'m.relates_to': {'rel_type': 'm.annotation', 'event_id': '$q', 'key': '👍'}}, etype='m.reaction'))
        self.ingest(self.event('$ed', {'msgtype': 'm.text', 'body': '* question!', 'm.new_content': {'msgtype': 'm.text', 'body': 'question!'}, 'm.relates_to': {'rel_type': 'm.replace', 'event_id': '$q'}}))
        rows = {m['id']: m for m in self.inbox.timeline(self.pid)['messages']}
        self.assertEqual(rows['$r']['original'], 'answer')
        self.assertEqual(rows['$r']['reply']['text'], 'question!')
        self.assertEqual(rows['$q']['reactions'], [{'key': '👍', 'count': 1, 'mine': False, 'reactors': [], 'identities_complete': False}])
        self.assertTrue(rows['$q']['edited'])
        self.ingest(self.event('$x', {}, etype='m.room.redaction', redacts='$re'))
        self.ingest(self.event('$y', {}, etype='m.room.redaction', redacts='$q'))
        rows = {m['id']: m for m in self.inbox.timeline(self.pid)['messages']}
        self.assertEqual(rows['$q']['reactions'], [])
        self.assertTrue(rows['$q']['deleted'])
        self.assertEqual(rows['$q']['original'], '')

    def test_email_domain_preview_and_preview_only_edit(self):
        # Issue 801: Slack unfurls the domain of an e-mail address and the bridge adds that preview as an m.replace.
        card = {'matched_url': 'https://aiwizards.com', 'og:title': 'AI Wizards', 'og:description': 'home'}
        self.ingest(self.event('$m', {'msgtype': 'm.text', 'body': 'mail someone@aiwizards.com'}))
        self.ingest(self.event('$m2', {'msgtype': 'm.text', 'body': '* mail someone@aiwizards.com',
                                       'm.new_content': {'msgtype': 'm.text', 'body': 'mail someone@aiwizards.com', 'com.beeper.linkpreviews': [card]},
                                       'm.relates_to': {'rel_type': 'm.replace', 'event_id': '$m'}}))
        row = self.inbox.row('$m')
        self.assertFalse(row['edited'])
        self.assertFalse(row.get('links'))
        # A real link to the same site in the same text keeps its card; the preview-only edit still is not an edit.
        self.ingest(self.event('$n', {'msgtype': 'm.text', 'body': 'see aiwizards.com or a@aiwizards.com'}))
        self.ingest(self.event('$n2', {'msgtype': 'm.text', 'body': '* x',
                                       'm.new_content': {'msgtype': 'm.text', 'body': 'see aiwizards.com or a@aiwizards.com', 'com.beeper.linkpreviews': [card]},
                                       'm.relates_to': {'rel_type': 'm.replace', 'event_id': '$n'}}))
        row = self.inbox.row('$n')
        self.assertFalse(row['edited'])
        self.assertEqual(len(row['links']), 1)
        # A changed text is still an edit.
        self.ingest(self.event('$n3', {'msgtype': 'm.text', 'body': '* x',
                                       'm.new_content': {'msgtype': 'm.text', 'body': 'see aiwizards.com!'},
                                       'm.relates_to': {'rel_type': 'm.replace', 'event_id': '$n'}}))
        self.assertTrue(self.inbox.row('$n')['edited'])

    def test_react_replaces_own_reaction(self):
        self.ingest(self.event('$q', {'msgtype': 'm.text', 'body': 'hi'}))
        # Issue 471: react() first reads the room's reaction rules (state; none here, so any reaction goes).
        # Issue 781: no reaction_count either, and Telegram allows one per person by default, so a new one replaces.
        sends = iter([{'event_id': '$r1'}, {}, {'event_id': '$r2'}, {}])
        self.inbox.mx = Mock(side_effect=lambda path, *a, **k: [] if path.endswith('/state') else next(sends))
        self.inbox.react('$q', {'key': '👍'})
        out = self.inbox.react('$q', {'key': '❤️'})
        self.assertEqual(out['message']['reactions'], [{'key': '❤️', 'count': 1, 'mine': True, 'reactors': [{'id': '@owner:messenger.internal', 'name': 'You', 'mine': True, 'avatar': None}], 'identities_complete': True}])
        self.assertIn('/redact/%24r1/', [c.args[0] for c in self.inbox.mx.call_args_list if not c.args[0].endswith('/state')][1])
        self.inbox.react('$q', {'key': '❤️'})  # tapping the same one again removes it
        self.assertEqual(self.inbox.row('$q')['reactions'], [])
        # a late sync echo of the removed reaction must not resurrect it
        self.ingest(self.event('$r2', {'m.relates_to': {'rel_type': 'm.annotation', 'event_id': '$q', 'key': '❤️'}}, etype='m.reaction', sender='@owner:messenger.internal'))
        self.assertEqual(self.inbox.row('$q')['reactions'], [])

    def test_media_rows_hide_mxc_and_upgrade_label_rows(self):
        self.inbox.store.add_message('$img', self.a, 'Alice', False, '[Photo] look', 5)
        self.ingest(self.event('$img', {'msgtype': 'm.image', 'body': 'look', 'filename': 'a.jpg', 'url': 'mxc://messenger.internal/abc',
                                        'info': {'mimetype': 'image/jpeg', 'w': 800, 'h': 600, 'size': 1234}}, ts=5))
        row = self.inbox.timeline(self.pid)['messages'][0]
        self.assertEqual((row['msgtype'], row['original']), ('m.image', 'look'))
        self.assertEqual(row['media']['w'], 800)
        self.assertNotIn('mxc', json.dumps(self.inbox.timeline(self.pid)))
        self.assertNotIn('mxc', json.dumps(self.inbox.updates(0, 0)))

    def test_photo_rows_carry_their_own_file_name(self):
        # Issue 337: Save can name a photo after its own file, never after its sender.
        self.ingest(self.event('$named', {'msgtype': 'm.image', 'body': 'look', 'filename': 'IMG_1234.JPG', 'url': 'mxc://messenger.internal/a',
                                          'info': {'mimetype': 'image/jpeg'}}, ts=5))
        self.ingest(self.event('$bare', {'msgtype': 'm.image', 'body': 'Beach.png', 'url': 'mxc://messenger.internal/b',
                                         'info': {'mimetype': 'image/png'}}, ts=6))
        self.ingest(self.event('$caption', {'msgtype': 'm.image', 'body': 'see you at 5.30', 'url': 'mxc://messenger.internal/c',
                                            'info': {'mimetype': 'image/jpeg'}}, ts=7))
        rows = {r['id']: r for r in self.inbox.timeline(self.pid)['messages']}
        self.assertEqual(rows['$named']['media']['source_name'], 'IMG_1234.JPG')
        self.assertEqual(rows['$bare']['media']['source_name'], 'Beach.png')
        self.assertNotIn('source_name', rows['$caption']['media'])

    def test_voice_note_ingest(self):
        self.ingest(self.event('$v', {'msgtype': 'm.audio', 'body': 'Voice message', 'url': 'mxc://messenger.internal/v',
                                      'info': {'mimetype': 'audio/ogg', 'duration': 4200}, 'org.matrix.msc3245.voice': {},
                                      'org.matrix.msc1767.audio': {'duration': 4200, 'waveform': [0, 512, 1024, 256]}}))
        row = self.inbox.timeline(self.pid)['messages'][0]
        self.assertTrue(row['media']['voice'])
        self.assertEqual(row['media']['waveform'], [0, 50, 100, 25])
        self.assertEqual(self.inbox.store.people()[0]['last']['voice'], True)

    def test_incoming_voice_notes_are_prefetched(self):
        voice = {'msgtype': 'm.audio', 'body': 'Voice message', 'url': 'mxc://messenger.internal/v', 'info': {'mimetype': 'audio/ogg'}, 'org.matrix.msc3245.voice': {}}
        now = int(time.time() * 1000)
        self.ingest(self.event('$new', voice, ts=now))
        self.ingest(self.event('$old', voice, ts=now - 10 * 86400 * 1000))  # backlog replay: on demand only
        self.ingest(self.event('$pic', {'msgtype': 'm.image', 'body': 'p.jpg', 'url': 'mxc://messenger.internal/p', 'info': {'mimetype': 'image/jpeg'}}, ts=now))
        queued = []
        while not self.inbox.warm_queue.empty():
            queued.append(self.inbox.warm_queue.get_nowait())
        self.assertEqual(queued, ['$new'])

    def test_incoming_photos_are_prefetched_for_everyone(self):
        # Issue 162 (on for everyone since issue 468): pictures from others in the last 3 days are queued, also on a
        # box whose switches file still says photo-warm is off.
        now = int(time.time() * 1000)
        pic = {'msgtype': 'm.image', 'body': 'p.jpg', 'url': 'mxc://messenger.internal/p', 'info': {'mimetype': 'image/jpeg', 'size': 1000}}
        self.inbox.switches.path.write_text('{"switches": {"photo-warm": false, "photo-instant": false}}')
        sticker = {'body': 's', 'url': 'mxc://messenger.internal/s', 'info': {'mimetype': 'image/webp'}}
        video = {'msgtype': 'm.video', 'body': 'v.mp4', 'url': 'mxc://messenger.internal/v', 'info': {'mimetype': 'video/mp4', 'size': 5 * 1024 * 1024}}
        huge = {'msgtype': 'm.video', 'body': 'h.mp4', 'url': 'mxc://messenger.internal/h', 'info': {'mimetype': 'video/mp4', 'size': 26 * 1024 * 1024}}
        doc = {'msgtype': 'm.file', 'body': 'a.pdf', 'url': 'mxc://messenger.internal/f', 'info': {'mimetype': 'application/pdf', 'size': 10}}
        self.ingest(self.event('$pic', pic, ts=now), self.event('$sticker', sticker, etype='m.sticker', ts=now),
                    self.event('$video', video, ts=now), self.event('$huge', huge, ts=now), self.event('$doc', doc, ts=now),
                    self.event('$old', pic, ts=now - 10 * 86400 * 1000))
        mine = self.event('$mine', pic, ts=now)
        mine['sender'] = self.inbox.owner
        self.ingest(mine)
        queued = []
        while not self.inbox.photo_queue.empty():
            queued.append(self.inbox.photo_queue.get_nowait())
        self.assertEqual(queued, [('$pic', 0), ('$sticker', 0), ('$video', 0)])

    def test_photo_warm_fetches_thumbnail_and_full_then_retries_failures(self):
        pic = {'msgtype': 'm.image', 'body': 'p.jpg', 'url': 'mxc://messenger.internal/p', 'info': {'mimetype': 'image/jpeg'}}
        self.ingest(self.event('$pic', pic))
        calls = []
        self.inbox.media = lambda mid, kind: calls.append((mid, kind))
        self.inbox.warm_photo_now('$pic')
        self.assertEqual(calls, [('$pic', 'thumb'), ('$pic', None), ('$pic', 'view')])
        retried = []
        self.inbox.retry_photo = lambda mid, attempt: retried.append((mid, attempt))
        def down(mid, kind):
            raise unified.EngineError('upstream_unavailable', 'x', 503)
        self.inbox.media = down
        self.inbox.warm_photo_now('$pic', 1)
        self.assertEqual(retried, [('$pic', 1)])
        def gone(mid, kind):
            raise unified.EngineError('not_found', 'x', 404)
        self.inbox.media = gone
        self.inbox.warm_photo_now('$pic')
        self.assertEqual(retried, [('$pic', 1)])  # a missing file is not retried

    def test_photo_timings_only_with_the_switch(self):
        # Issue 168: off, nothing is measured and the view's samples are refused; on, the box keeps the bridge
        # hand-over, arrival to ready and original size per network, plus the view's own stage timings.
        now = int(time.time() * 1000)
        pic = {'msgtype': 'm.image', 'body': 'p.jpg', 'url': 'mxc://messenger.internal/p', 'info': {'mimetype': 'image/jpeg', 'size': 204800}}
        self.inbox.media = lambda mid, kind: None
        self.inbox.ingest(self.a, self.inbox.rooms['!a'], self.event('$off', pic, ts=now - 2000), live=True)
        self.inbox.warm_photo_now('$off')
        post = {'samples': [{'name': 'photo_tap', 'ms': 40}]}
        self.assertEqual(self.inbox.dispatch('POST', '/api/unified/photos/timings', post), {'ok': False, 'kept': 0})
        status = self.inbox.dispatch('GET', '/api/unified/status', {})['timings']
        self.assertFalse([k for k in status if k.startswith(('photo_handover', 'photo_ready', 'photo_kb', 'photo_tap'))])
        self.inbox.switches.set('photo-timings', True)
        self.inbox.ingest(self.a, self.inbox.rooms['!a'], self.event('$on', pic, ts=now - 2000), live=True)
        self.inbox.ingest(self.a, self.inbox.rooms['!a'], self.event('$backlog', pic, ts=now - 2000))  # not live: no hand-over
        self.inbox.warm_photo_now('$on')
        samples = [{'name': 'photo_tap', 'ms': 40}, {'name': 'photo_tap', 'ms': 60}, {'name': 'photo_black', 'ms': 1},
                   {'name': 'photo_black', 'ms': 0}, {'name': 'photo_thumb', 'ms': 120.6},
                   {'name': 'photo_wizard', 'ms': 15}, {'name': 'video_first_frame', 'ms': 180},
                   {'name': 'evil', 'ms': 1}, {'name': 'photo_tap', 'ms': -1}, {'name': 'photo_tap', 'ms': True},
                   {'name': 'photo_tap', 'ms': 'x'}, {'name': 'photo_tap', 'ms': 10 ** 9}, 'junk']
        self.assertEqual(self.inbox.dispatch('POST', '/api/unified/photos/timings', {'samples': samples}), {'ok': True, 'kept': 7})
        t = self.inbox.dispatch('GET', '/api/unified/status', {})['timings']
        self.assertEqual(t['photo_handover.telegram']['n'], 1)
        self.assertGreaterEqual(t['photo_handover.telegram']['p50'], 2000)
        self.assertEqual(t['photo_kb.telegram'], {'n': 1, 'p50': 200, 'p90': 200, 'max': 200, 'sum': 200})
        self.assertEqual(t['photo_ready.telegram']['n'], 1)
        self.assertGreaterEqual(t['photo_ready.telegram']['p50'], 2000)
        self.assertEqual(t['photo_tap'], {'n': 2, 'p50': 60, 'p90': 60, 'max': 60, 'sum': 100})
        self.assertEqual(t['photo_black']['sum'], 1)
        self.assertEqual(t['photo_thumb']['p50'], 120)
        self.assertEqual(t['video_first_frame']['p50'], 180)  # issue 379
        self.assertNotIn('evil', t)

    def test_photo_warm_retry_gives_up_after_the_last_backoff(self):
        with patch('unified.threading.Timer') as timer:
            self.inbox.retry_photo('$pic', len(unified.PHOTO_WARM_RETRY))
            timer.assert_not_called()
            self.inbox.retry_photo('$pic', 0)
            self.assertEqual(timer.call_args.args[0], unified.PHOTO_WARM_RETRY[0])
            timer.call_args.args[1]()
        self.assertEqual(self.inbox.photo_queue.get_nowait(), ('$pic', 1))

    def test_cache_is_the_photo_size_and_drops_full_files_before_thumbnails(self):
        cache = Path(self.tmp.name) / 'cache'
        cache.mkdir()
        def put(name, size, age, thumb=False):
            path = cache / name
            path.write_bytes(b'x' * size)
            (cache / (name + '.type')).write_text('image/jpeg')
            if thumb:
                (cache / (name + '.thumb')).touch()
            os.utime(path, (1000 + age, 1000 + age))
        with patch.object(unified, 'photo_cache_max', lambda: 250):
            put('thumb-old', 100, 0, thumb=True); put('full-new', 100, 5); put('thumb-new', 100, 6, thumb=True)
            self.inbox.evict(cache)  # the full file goes first, thumbnails stay
            self.assertEqual(sorted(p.name for p in cache.iterdir() if '.' not in p.name), ['thumb-new', 'thumb-old'])
        with patch.dict(os.environ, {'MESSENGER_MEDIA_CACHE_MB': '2048'}):
            self.assertEqual(unified.photo_cache_max(), 2048 * 1024 * 1024)
        with patch.dict(os.environ, {'MESSENGER_MEDIA_CACHE_MB': 'lots'}):
            self.assertEqual(unified.photo_cache_max(), 2048 * 1024 * 1024)

    def test_media_cache_marks_thumbnails(self):
        self.ingest(self.event('$jpg', {'msgtype': 'm.image', 'body': 'p.jpg', 'url': 'mxc://messenger.internal/jpg', 'info': {'mimetype': 'image/jpeg'}}))
        class Resp:
            headers = {'Content-Type': 'image/jpeg'}
            def __init__(self): self.data = b'\xff\xd8\xff\xe0jpegdata'
            def read(self, n=-1):
                d, self.data = self.data, b''
                return d
            def __enter__(self): return self
            def __exit__(self, *a): pass
        with patch('unified.urlopen', side_effect=lambda *a, **k: Resp()):
            thumb = self.inbox.dispatch('GET', '/api/unified/media/$jpg', {}, {'kind': ['thumb']})
            full = self.inbox.dispatch('GET', '/api/unified/media/$jpg', {}, {'kind': ['full']})
        self.assertTrue(Path(str(thumb.path) + '.thumb').exists())
        self.assertFalse(Path(str(full.path) + '.thumb').exists())

    def test_save_answers_the_original_as_an_attachment_under_the_saved_name(self):
        # Issue 670: Save (the message menu) asks for ?save=<name>; the Android app's WebView hands only a real
        # download to the phone's download manager, and the box answered videos inline, so nothing was saved.
        self.ingest(self.event('$vid', {'msgtype': 'm.video', 'body': 'video.mp4', 'url': 'mxc://messenger.internal/vid', 'info': {'mimetype': 'video/mp4'}}))
        mp4 = b'\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom' + b'\x00' * 64
        with patch('unified.urlopen', side_effect=lambda *a, **k: self.view_resp(mp4)()):
            played = self.inbox.dispatch('GET', '/api/unified/media/$vid', {}, {})
            saved = self.inbox.dispatch('GET', '/api/unified/media/$vid', {}, {'save': ['Messenger video 2026-12-07 15.40.mp4']})
            odd = self.inbox.dispatch('GET', '/api/unified/media/$vid', {}, {'save': ['../x/\x07clip.mp4']})
        self.assertTrue(played.inline)  # the player's own address is unchanged
        self.assertEqual((saved.path, saved.mime, saved.inline, saved.filename), (played.path, played.mime, False, 'Messenger video 2026-12-07 15.40.mp4'))
        self.assertEqual(odd.filename, '_x__clip.mp4')
        self.assertTrue(played.inline)  # the cached answer itself is never changed
        import web
        self.assertEqual(web.download_disposition(saved), 'attachment; filename="Messenger_video_2026-12-07_15.40.mp4"; filename*=UTF-8\'\'Messenger%20video%202026-12-07%2015.40.mp4')

    def view_resp(self, data):
        class Resp:
            headers = {'Content-Type': 'image/jpeg'}
            def __init__(self): self.data = data
            def read(self, n=-1):
                d, self.data = self.data, b''
                return d
            def __enter__(self): return self
            def __exit__(self, *a): pass
        return Resp

    @unittest.skipUnless(importlib.util.find_spec('PIL'), 'Pillow not installed')
    def test_view_copy_is_screen_size_jpeg_made_once_from_the_original(self):
        # Issue 164: kind=view is a ~1600 px JPEG q80 built on the box from the cached original, kept with a .view mark.
        from PIL import Image
        import io
        big = io.BytesIO(); Image.new('RGB', (4000, 3000), (200, 30, 30)).save(big, 'JPEG', quality=95)
        small = io.BytesIO(); Image.new('RGB', (900, 600), (20, 30, 200)).save(small, 'JPEG')
        self.ingest(self.event('$big', {'msgtype': 'm.image', 'body': 'b.jpg', 'url': 'mxc://messenger.internal/big', 'info': {'mimetype': 'image/jpeg'}}),
                    self.event('$small', {'msgtype': 'm.image', 'body': 's.jpg', 'url': 'mxc://messenger.internal/small', 'info': {'mimetype': 'image/jpeg'}}),
                    self.event('$doc', {'msgtype': 'm.file', 'body': 'a.pdf', 'url': 'mxc://messenger.internal/doc', 'info': {'mimetype': 'application/pdf'}}))
        with patch('unified.urlopen', side_effect=lambda *a, **k: self.view_resp(big.getvalue())()) as op:
            view = self.inbox.dispatch('GET', '/api/unified/media/$big', {}, {'kind': ['view']})
            again = self.inbox.dispatch('GET', '/api/unified/media/$big', {}, {'kind': ['view']})
            full = self.inbox.dispatch('GET', '/api/unified/media/$big', {}, {'kind': ['full']})
            self.assertEqual(op.call_count, 1)  # the original is fetched once; the copy is made from it
        self.assertEqual((view.mime, view.inline), ('image/jpeg', True))
        self.assertEqual(view.path, again.path)
        self.assertNotEqual(view.path, full.path)
        self.assertTrue(Path(str(view.path) + '.view').exists())
        with Image.open(view.path) as img:
            self.assertEqual(img.size, (1600, 1200))
        self.assertLess(view.path.stat().st_size, full.path.stat().st_size)
        with patch('unified.urlopen', side_effect=lambda *a, **k: self.view_resp(small.getvalue())()):
            view = self.inbox.dispatch('GET', '/api/unified/media/$small', {}, {'kind': ['view']})
        full = self.inbox.dispatch('GET', '/api/unified/media/$small', {}, {'kind': ['full']})
        self.assertEqual(view.path, full.path)  # already small: the original is the view copy
        with self.assertRaises(EngineError) as e:
            self.inbox.dispatch('GET', '/api/unified/media/$doc', {}, {'kind': ['view']})
        self.assertEqual(e.exception.status, 404)

    def test_view_copy_without_pillow_serves_the_original(self):
        self.ingest(self.event('$jpg', {'msgtype': 'm.image', 'body': 'p.jpg', 'url': 'mxc://messenger.internal/jpg', 'info': {'mimetype': 'image/jpeg'}}))
        with patch('unified.urlopen', side_effect=lambda *a, **k: self.view_resp(b'\xff\xd8\xff\xe0jpegdata')()), \
                patch.dict(sys.modules, {'PIL': None}):
            view = self.inbox.dispatch('GET', '/api/unified/media/$jpg', {}, {'kind': ['view']})
            full = self.inbox.dispatch('GET', '/api/unified/media/$jpg', {}, {'kind': ['full']})
        self.assertEqual(view.path, full.path)

    def test_photo_warm_builds_the_view_copy(self):
        # Issue 164 (on for everyone since issue 468): a stored old off value changes nothing.
        pic = {'msgtype': 'm.image', 'body': 'p.jpg', 'url': 'mxc://messenger.internal/p', 'info': {'mimetype': 'image/jpeg'}}
        self.ingest(self.event('$pic', pic))
        calls = []
        self.inbox.media = lambda mid, kind: calls.append(kind)
        self.inbox.switches.path.write_text('{"switches": {"photo-instant": false}}')
        self.inbox.warm_photo_now('$pic')
        self.assertEqual(calls, ['thumb', None, 'view'])

    def test_a_shown_thumbnail_queues_its_photo_for_warming_whatever_its_age_or_sender(self):
        # Issue 392: photo-warm only took photos arriving live from others in the last days, so an older photo (or
        # one from before the switch) made a tap wait for the box to fetch and shrink it. Now the phone asking for
        # its thumbnail queues it once (original + screen copy), for everyone since issue 468.
        pic = {'msgtype': 'm.image', 'body': 'p.jpg', 'url': 'mxc://messenger.internal/p', 'info': {'mimetype': 'image/jpeg'}}
        doc = {'msgtype': 'm.file', 'body': 'a.pdf', 'url': 'mxc://messenger.internal/d', 'info': {'mimetype': 'application/pdf'}}
        self.ingest(self.event('$old', pic, ts=1000), self.event('$mine', pic, sender='@owner:messenger.internal', ts=1000), self.event('$doc', doc))
        self.inbox.media = lambda mid, kind, **_: 'blob-%s-%s' % (mid, kind)
        while not self.inbox.photo_queue.empty():
            self.inbox.photo_queue.get_nowait()
        thumb = lambda mid: self.inbox.dispatch('GET', '/api/unified/media/' + mid, {}, {'kind': ['thumb']})
        self.assertEqual(thumb('$old'), 'blob-$old-thumb')
        for mid in ('$old', '$mine', '$doc'):
            thumb(mid)
        self.inbox.dispatch('GET', '/api/unified/media/$old', {}, {'kind': ['full']})
        queued = []
        while not self.inbox.photo_queue.empty():
            queued.append(self.inbox.photo_queue.get_nowait())
        self.assertEqual(queued, [('$old', 0), ('$mine', 0)])

    def test_cache_drops_originals_then_view_copies_then_thumbnails(self):
        cache = Path(self.tmp.name) / 'cache3'
        cache.mkdir()
        def put(name, age, mark=None):
            path = cache / name
            path.write_bytes(b'x' * 100)
            (cache / (name + '.type')).write_text('image/jpeg')
            if mark:
                (cache / (name + '.' + mark)).touch()
            os.utime(path, (1000 + age, 1000 + age))
        with patch.object(unified, 'photo_cache_max', lambda: 250):
            put('thumb', 0, 'thumb'); put('view', 1, 'view'); put('full', 9)
            self.inbox.evict(cache)
            self.assertEqual(sorted(p.name for p in cache.iterdir() if '.' not in p.name), ['thumb', 'view'])
            put('full', 9)
            with patch.object(unified, 'photo_cache_max', lambda: 150):
                self.inbox.evict(cache)
            self.assertEqual(sorted(p.name for p in cache.iterdir()), ['thumb', 'thumb.thumb', 'thumb.type'])

    def test_media_proxy_caches_and_serves_safe_types_only(self):
        self.ingest(self.event('$svg', {'msgtype': 'm.file', 'body': 'x.svg', 'url': 'mxc://messenger.internal/svg', 'info': {'mimetype': 'image/svg+xml'}}))
        self.ingest(self.event('$jpg', {'msgtype': 'm.image', 'body': 'p.jpg', 'url': 'mxc://messenger.internal/jpg', 'info': {'mimetype': 'image/jpeg'}}))
        class Resp:
            def __init__(self, data): self.data, self.headers = data, {'Content-Type': 'image/svg+xml'}
            def read(self, n=-1):
                d, self.data = self.data, b''
                return d
            def __enter__(self): return self
            def __exit__(self, *a): pass
        with patch('unified.urlopen', return_value=Resp(b'<svg onload=alert(1)>')) as op:
            blob = self.inbox.dispatch('GET', '/api/unified/media/$svg', {})
            self.assertFalse(blob.inline)
            self.assertEqual(blob.mime, 'application/octet-stream')
        with patch('unified.urlopen', return_value=Resp(b'\xff\xd8\xff\xe0jpegdata')) as op:
            blob = self.inbox.dispatch('GET', '/api/unified/media/$jpg', {}, {'kind': ['full']})
            self.assertEqual((blob.mime, blob.inline), ('image/jpeg', True))
            self.inbox.dispatch('GET', '/api/unified/media/$jpg', {}, {'kind': ['full']})
            self.assertEqual(op.call_count, 1)  # second read from the private cache
            self.assertNotIn('access_token', op.call_args.args[0].full_url)

    def test_upload_sniffs_type_and_sends_voice_note(self):
        class Resp:
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def read(self, *a): return b'{"content_uri": "mxc://messenger.internal/up"}'
        with self.assertRaises(EngineError):
            self.inbox.upload(self.pid, 'image', b'<html>not an image</html>')
        with patch('unified.urlopen', return_value=Resp()):
            up = self.inbox.upload(self.pid, 'voice', b'OggS' + b'\0' * 100)
        self.inbox.mx = Mock(return_value={'event_id': '$voice'})
        out = self.inbox.send(self.pid, {'upload_id': up['upload_id'], 'client_id': 'v-1234567890', 'media': {'duration': 3000, 'waveform': [1, 2, 3]}})
        content = self.inbox.mx.call_args.args[2]
        self.assertEqual(content['msgtype'], 'm.audio')
        self.assertIn('org.matrix.msc3245.voice', content)
        self.assertEqual(content['info']['duration'], 3000)
        self.assertTrue(out['message']['media']['voice'])

    def file_upload(self, data=b'%PDF-1.7\ncontent', name='report.pdf'):
        with patch.object(self.inbox, 'matrix_upload', return_value={'content_uri': 'mxc://messenger.internal/file'}) as upload:
            result = self.inbox.dispatch('PUT', '/api/unified/people/%s/upload' % self.pid, {},
                                         {'kind': ['file'], 'name': [name]}, data)
        upload.assert_called_once_with(data, 'attachment', result['mime'])
        return result

    def test_james_any_file_pdf_upload_and_send(self):
        up = self.file_upload(name='../../private\\..\\... report\x00  final.pdf')
        self.assertEqual(set(up), {'upload_id', 'mime', 'size', 'name'})
        self.assertEqual((up['name'], up['mime']), ('report final.pdf', 'application/pdf'))
        self.inbox.mx = Mock(return_value={'event_id': '$file'})
        out = self.inbox.send(self.pid, {'upload_id': up['upload_id'], 'client_id': 'file-12345678', 'media': {'w': 500, 'duration': 100}})
        self.assertEqual(self.inbox.mx.call_args.args[2], {
            'msgtype': 'm.file', 'body': 'report final.pdf', 'filename': 'report final.pdf',
            'url': 'mxc://messenger.internal/file', 'info': {'mimetype': 'application/pdf', 'size': up['size']}})
        stored = self.inbox.store.message('$file')
        self.assertEqual(stored['msgtype'], 'm.file')
        self.assertEqual(json.loads(stored['media']), {'mxc': 'mxc://messenger.internal/file', 'mime': 'application/pdf', 'size': up['size'], 'filename': up['name']})
        self.assertEqual(out['message']['media']['filename'], up['name'])
        self.assertNotIn('mxc', out['message']['media'])
        self.assertNotIn(up['upload_id'], self.inbox.uploads)

    def test_james_file_names_strip_paths_controls_and_keep_extension(self):
        for name, want in [('../../etc/passwd', 'passwd'), ('C:\\private\\.secret\r\n\x7f\x85.pdf', 'secret.pdf'),
                           ('... .hidden   name.pdf', 'hidden name.pdf'), ('\u202eevil\ud800.pdf', 'evil.pdf'),
                           ('', 'file'), ('...\x00 ', 'file'), ('/tmp/', 'file'),
                           ('a' * 200 + '.pdf', 'a' * 116 + '.pdf')]:
            with self.subTest(name=repr(name)):
                self.assertEqual(self.file_upload(name=name)['name'], want)
        self.assertLessEqual(len(self.file_upload(name='a.' + 'x' * 200)['name']), 120)

    def test_james_unknown_bytes_are_octet_stream_regardless_of_name(self):
        self.assertEqual(self.file_upload(b'not a real PDF', 'looks.pdf')['mime'], 'application/octet-stream')
        self.assertEqual(self.file_upload(b'PK\x03\x04zip', 'archive.zip')['mime'], 'application/zip')
        self.assertEqual(self.file_upload(b'\x89PNG\r\n\x1a\nimage', 'pic.bin')['mime'], 'image/png')
        with patch.object(self.inbox, 'matrix_upload', return_value={'content_uri': 'mxc://messenger.internal/file'}):
            up = self.inbox.upload(self.pid, 'file', b'unknown')
        self.assertEqual(up['name'], 'file')

    def test_a_heif_photo_sent_as_a_file_is_labelled_as_a_picture_not_a_video(self):
        # Issue 624: a photo the phone could not draw goes as its original file; HEIF's ftyp box is not an MP4 video.
        heic = open(os.path.join(os.path.dirname(__file__), 'fixtures', 'photo-96x64.heic'), 'rb').read()
        self.assertEqual(self.file_upload(heic, 'IMG_624.jpg')['mime'], 'image/heic')
        self.assertEqual(self.file_upload(b'\x00\x00\x00\x1cftypavif' + b'\x00' * 20, 'a.avif')['mime'], 'image/avif')
        self.assertEqual(self.file_upload(b'\x00\x00\x00\x18ftypmp42' + b'\x00' * 20, 'clip.mp4')['mime'], 'video/mp4')

    def test_james_files_cannot_be_sent_as_photo_album_even_with_image_bytes(self):
        file = self.file_upload(b'\x89PNG\r\n\x1a\nimage', 'pic.png')
        with patch.object(self.inbox, 'matrix_upload', return_value={'content_uri': 'mxc://messenger.internal/photo'}):
            photo = self.inbox.upload(self.pid, 'image', b'\x89PNG\r\n\x1a\nimage')
        self.assertEqual(set(photo), {'upload_id', 'mime', 'size'})
        self.inbox.mx = Mock()
        with self.assertRaises(EngineError) as err:
            self.inbox.send(self.pid, {'upload_ids': [photo['upload_id'], file['upload_id']], 'client_id': 'album-12345678'})
        self.assertEqual((err.exception.code, err.exception.status), ('invalid_album', 400))
        self.inbox.mx.assert_not_called()

    def test_james_file_caption_follows_filename_and_retries_without_duplicates(self):
        up = self.file_upload()
        payload = {'upload_id': up['upload_id'], 'client_id': 'caption-12345678', 'text': 'Here is the report'}
        self.inbox.mx = Mock(side_effect=[{'event_id': '$file'}, {'event_id': '$caption'}])
        out = self.inbox.send(self.pid, payload)
        self.assertEqual(self.inbox.mx.call_args_list[0].args[2]['body'], 'report.pdf')
        self.assertEqual(self.inbox.mx.call_args_list[1].args[2], {'msgtype': 'm.text', 'body': payload['text']})
        self.assertTrue(self.inbox.mx.call_args_list[1].args[0].endswith('/caption-12345678.caption'))
        self.assertEqual([r['msgtype'] for r in out['messages']], ['m.file', 'm.text'])
        self.assertEqual(self.inbox.store.message('$caption')['original'], payload['text'])
        again = self.inbox.send(self.pid, payload)
        self.assertEqual(again, out)
        self.assertEqual(self.inbox.mx.call_count, 2)

    def test_james_file_caption_failure_can_retry_after_sync_wins_receipt(self):
        up = self.file_upload()
        payload = {'upload_id': up['upload_id'], 'client_id': 'retry-12345678', 'text': 'Report'}
        paths = []
        fail_caption = True
        def send(path, method, content):
            paths.append(path)
            caption = path.endswith('.caption')
            if caption and fail_caption:
                raise EngineError('upstream_unavailable', 'Unavailable', 503)
            event = '$caption' if caption else '$file'
            self.ingest(self.event(event, content, sender=self.inbox.owner))
            return {'event_id': event}
        self.inbox.mx = send
        with self.assertRaises(EngineError): self.inbox.send(self.pid, payload)
        self.assertIn(up['upload_id'], self.inbox.uploads)
        fail_caption = False
        out = self.inbox.send(self.pid, payload)
        self.assertEqual(paths[:2], paths[2:])
        self.assertEqual(self.inbox.send(self.pid, payload), out)
        self.assertEqual(len(paths), 4)
        self.assertEqual(len(self.inbox.timeline(self.pid)['messages']), 2)

    def test_james_file_upload_limit_person_binding_expiry_and_networks(self):
        self.inbox.matrix_upload = Mock(return_value={'content_uri': 'mxc://messenger.internal/file'})
        with patch('unified.UPLOAD_MAX', 5):
            self.inbox.upload(self.pid, 'file', b'12345', 'limit.bin')
            for data in (b'', b'123456'):
                with self.assertRaises(EngineError) as err: self.inbox.upload(self.pid, 'file', data)
                self.assertEqual((err.exception.code, err.exception.status), ('too_large', 413))
        for network in ('whatsapp', 'signal'):
            peer = self.inbox.store.identity(network, '!' + network, network)
            up = self.inbox.upload(peer['person_id'], 'file', b'data', 'x.bin')
            self.inbox.mx = Mock(return_value={'event_id': '$' + network})
            self.assertEqual(self.inbox.send(peer['person_id'], {'upload_id': up['upload_id'], 'client_id': network + '-12345678'})['message']['msgtype'], 'm.file')
        up = self.file_upload()
        peer = self.inbox.store.identity('telegram', '!other', 'Other')
        with self.assertRaises(EngineError) as err:
            self.inbox.send(peer['person_id'], {'upload_id': up['upload_id'], 'client_id': 'other-12345678'})
        self.assertEqual(err.exception.code, 'upload_expired')
        self.inbox.uploads[up['upload_id']]['expires'] = time.time() - 1
        with self.assertRaises(EngineError) as err:
            self.inbox.send(self.pid, {'upload_id': up['upload_id'], 'client_id': 'expired-12345678'})
        self.assertEqual((err.exception.code, err.exception.status), ('upload_expired', 409))
        marmot = self.inbox.store.identity('messenger', 'abc', 'Marmot')
        # Issue 847: Wizard chats take voice notes too (a private copy for the engine, nothing on Synapse).
        voice = self.inbox.upload(marmot['person_id'], 'voice', b'OggS' + b'\0' * 10)
        self.assertEqual(Path(self.inbox.uploads[voice['upload_id']]['path']).name, 'voice-message.ogg')
        # A bridge-only upload has no local copy for the Wizard engine: attach again instead of sending nothing.
        up = self.file_upload()
        with self.inbox.store.db() as db:
            db.execute("UPDATE identity SET network='messenger' WHERE id=?", (self.a['id'],))
        with self.assertRaises(EngineError) as err:
            self.inbox.send(self.pid, {'upload_id': up['upload_id'], 'client_id': 'network-12345678'})
        self.assertEqual(err.exception.code, 'upload_expired')

    def test_james_uploaded_active_content_is_attachment_only(self):
        import io
        for n, (data, mime) in enumerate([(b'<html><script>alert(1)</script>', 'text/html'),
                                         (b'<svg onload="alert(1)">', 'image/svg+xml'),
                                         (b'alert(1)', 'application/javascript'), (b'%PDF-1.7\ndata', 'application/pdf')]):
            with self.subTest(mime=mime):
                up = self.file_upload(data, 'active.html')
                # Different media per send avoids a previous iteration's cache.
                self.inbox.uploads[up['upload_id']]['mxc'] += str(n)
                self.inbox.mx = Mock(return_value={'event_id': '$file%d' % n})
                out = self.inbox.send(self.pid, {'upload_id': up['upload_id'], 'client_id': 'active-12345678-%d' % n})
                response = io.BytesIO(data)
                response.headers = {'Content-Type': mime}
                with patch('unified.urlopen', return_value=response):
                    blob = self.inbox.media(out['event_id'], 'full')
                # Active content stays an opaque download; real PDF bytes keep their type so phones save a .pdf, never .bin.
                self.assertEqual((blob.mime, blob.inline), ('application/pdf' if data.startswith(b'%PDF') else 'application/octet-stream', False))
                self.assertEqual(blob.path.read_bytes(), data)

    def test_read_marks_chat_read_and_posts_receipt(self):
        self.ingest(self.event('$1', {'msgtype': 'm.text', 'body': 'a'}, ts=10), self.event('$2', {'msgtype': 'm.text', 'body': 'b'}, ts=20))
        self.assertEqual(self.inbox.store.people()[0]['unread'], 2)
        self.inbox.mx = Mock(return_value={})
        self.inbox.read(self.pid, {'timestamp': 20})
        self.assertEqual(self.inbox.store.people()[0]['unread'], 0)
        time.sleep(0.2)
        self.assertIn('/receipt/m.read/%242', self.inbox.mx.call_args.args[0])

    def receipts(self):
        time.sleep(0.2)
        return [c.args[0].rsplit('/', 1)[1] for c in self.inbox.mx.call_args_list if '/receipt/m.read/' in c.args[0]]

    def test_reaction_to_my_message_sends_one_receipt_on_open(self):
        # Issue 674: a reaction newer than the read mark, no newer incoming message: one receipt, on the reaction.
        self.ingest(self.event('$in', {'msgtype': 'm.text', 'body': 'hi'}, ts=10))
        self.inbox.mx = Mock(return_value={})
        self.inbox.read(self.pid, {'timestamp': 10})
        self.inbox.store.add_message('$mine', self.a, '@owner:messenger.internal', True, 'my msg', 20)
        react = lambda eid, target, sender='@telegram_1:messenger.internal', live=True: self.inbox.ingest(self.a, self.inbox.rooms['!a'], self.event(
            eid, {'m.relates_to': {'rel_type': 'm.annotation', 'event_id': target, 'key': '👍'}}, etype='m.reaction', sender=sender, ts=30), live=live)
        react('$r', '$mine')
        self.assertTrue(self.inbox.store.person(self.pid)['identities'][0]['read_due'])
        self.assertEqual(self.receipts(), ['%24in'])
        self.inbox.mx = Mock(return_value={})
        self.inbox.read(self.pid, {'timestamp': 10})
        self.inbox.read(self.pid, {'timestamp': 10})
        self.assertEqual(self.receipts(), ['%24r'])  # once, then nothing new: no receipt
        self.assertIsNone(self.inbox.store.person(self.pid)['identities'][0]['read_due'])
        # Not news the network notifies about: my own reaction, a reaction to their message, backfilled history.
        react('$r2', '$mine', sender='@owner:messenger.internal')
        react('$r3', '$in')
        react('$r4', '$mine', live=False)
        self.inbox.mx = Mock(return_value={})
        self.inbox.read(self.pid, {'timestamp': 10})
        self.assertEqual(self.receipts(), [])

    def test_unseen_mention_sends_receipt_after_read_mark_passed_it(self):
        # Issue 674: an @mention the network still counts as unseen reads even when my own reply moved the mark.
        self.inbox.is_me = lambda sender: sender == '@owner:messenger.internal'
        self.inbox.ingest(self.a, self.inbox.rooms['!a'], self.event('$m', {'msgtype': 'm.text', 'body': 'hey owner', 'm.mentions': {'user_ids': ['@owner:messenger.internal']}}, ts=10), live=True)
        self.assertEqual(self.inbox.store.person(self.pid)['identities'][0]['read_due'], '$m')
        self.inbox.store.add_message('$reply', self.a, '@owner:messenger.internal', True, 'ok', 20)
        self.inbox.mx = Mock(return_value={})
        self.inbox.read(self.pid, {'timestamp': 10})
        self.assertEqual(self.receipts(), ['%24m'])

    def test_bridge_error_notice_marks_send_failed_not_a_chat_line(self):
        self.inbox.store.add_message('$mine', self.a, '@owner:messenger.internal', True, 'yo', 50000)
        self.ingest(self.event('$n', {'msgtype': 'm.notice', 'body': 'Failed to bridge'}, sender='@telegrambot:messenger.internal', ts=51000))
        rows = self.inbox.timeline(self.pid)['messages']
        self.assertEqual([r['id'] for r in rows], ['$mine'])
        self.assertTrue(rows[0]['failed'])

    def test_peer_read_receipt_and_typing(self):
        self.inbox.store.add_message('$mine', self.a, '@owner:messenger.internal', True, 'yo', 50)
        self.inbox.ephemeral(dict(self.a), [{'type': 'm.receipt', 'content': {'$mine': {'m.read': {'@telegram_1:messenger.internal': {'ts': 60}}}}},
                                            {'type': 'm.typing', 'content': {'user_ids': ['@telegram_1:messenger.internal']}}])
        self.assertEqual(self.inbox.store.people()[0]['peer_read_ts'], 50)
        self.assertEqual(self.inbox.timeline(self.pid)['typing'], ['Alice'])

    def test_opened_chat_carries_the_contacts_read_mark(self):
        # Issue 715: the chat the view opens says how far the contact read (each account its own), not only the list.
        self.inbox.store.add_message('$mine', self.a, '@owner:messenger.internal', True, 'yo', 50)
        self.inbox.store.add_message('$mine2', self.a, '@owner:messenger.internal', True, 'still there?', 70)
        # As mautrix bridgev2 relays it (handleRemoteReadReceipt -> the ghost's m.read on our event).
        self.inbox.ephemeral(dict(self.a), [{'type': 'm.receipt', 'content': {'$mine': {'m.read': {'@whatsapp_lid-81234:messenger.internal': {'ts': 1765270000000}}}}}])
        person = self.inbox.timeline(self.pid)['person']
        self.assertEqual(person['peer_read_ts'], 50)
        self.assertEqual([i['peer_read_ts'] for i in person['identities'] if i['id'] == self.a['id']], [50])

    def test_list_row_names_the_account_its_latest_line_went_out_on(self):
        # Issue 978: in a merged chat the list judges the latest line by its own account's read mark only.
        store = self.inbox.store
        other = store.identity('signal', '!signal', 'Alice')
        store.merge(self.pid, other['person_id'])
        store.add_message('$older', self.a, '@owner:messenger.internal', True, 'on telegram', 50)
        store.add_message('$newest', other, '@owner:messenger.internal', True, 'on signal', 70)
        self.inbox.ephemeral(dict(self.a), [{'type': 'm.receipt', 'content': {'$older': {'m.read': {'@telegram_1:messenger.internal': {'ts': 90}}}}}])
        row = store.people()[0]
        self.assertEqual((row['last']['text'], row['last']['identity_id']), ('on signal', other['id']))
        self.assertEqual({i['id']: i['peer_read_ts'] for i in row['identities'] if i['id'] in (self.a['id'], other['id'])}, {self.a['id']: 50, other['id']: 0})

    def test_contacts_read_on_an_event_without_a_row_counts_on_a_live_sync(self):
        # Issue 715: a read pointing at an event Messenger keeps no row for (an edit, a skipped line) is looked up.
        self.inbox.store.add_message('$mine', self.a, '@owner:messenger.internal', True, 'yo', 50)
        receipt = [{'type': 'm.receipt', 'content': {'$edit': {'m.read': {'@telegram_1:messenger.internal': {'ts': 90}}}}}]
        self.inbox.mx = Mock(return_value={'origin_server_ts': 60})
        self.inbox.ephemeral(dict(self.a), receipt)  # the first (whole) sync: no lookups
        self.assertEqual(self.inbox.store.people()[0]['peer_read_ts'], 0)
        self.assertEqual(self.inbox.mx.call_count, 0)
        self.inbox.ephemeral(dict(self.a), receipt, live=True)
        # Issue 997: up to that event's own time, so a line whose history is still loading counts once it is stored.
        self.assertEqual(self.inbox.store.people()[0]['peer_read_ts'], 60)
        self.assertIn('/event/%24edit', self.inbox.mx.call_args.args[0])


    def test_delivered_answer_moves_the_contacts_delivered_mark(self):
        # Issue 721: bridgev2 handleRemoteDeliveryReceipt answers a send again with SUCCESS + delivered_to_users once
        # the contact's phone has it; that moves the account's delivered mark up to that message, never the read one.
        self.inbox.store.add_message('$mine', self.a, '@owner:messenger.internal', True, 'yo', 50)
        self.inbox.store.add_message('$mine2', self.a, '@owner:messenger.internal', True, 'still there?', 70)
        bot = '@telegrambot:messenger.internal'
        status = lambda eid, ts, **extra: self.ingest(self.event(eid, {'status': 'SUCCESS', 'm.relates_to': {'rel_type': 'm.reference', 'event_id': '$mine'}, **extra},
                                                                  etype='com.beeper.message_send_status', sender=bot, ts=ts))
        status('$s1', 51)  # the network took it: not delivered yet
        mark = lambda: [i['peer_delivered_ts'] for i in self.inbox.timeline(self.pid)['person']['identities'] if i['id'] == self.a['id']]
        self.assertEqual(mark(), [0])
        status('$s2', 52, delivered_to_users=['@owner:messenger.internal'])  # only me: nothing
        self.assertEqual(mark(), [0])
        status('$s3', 60, delivered_to_users=['@telegram_1:messenger.internal'])
        self.assertEqual(mark(), [50])
        self.assertEqual(self.inbox.store.people()[0]['identities'][0]['peer_delivered_ts'], 50)
        self.assertEqual(self.inbox.store.people()[0]['peer_read_ts'], 0)
        rows = self.inbox.timeline(self.pid)['messages']
        self.assertEqual([r['id'] for r in rows], ['$mine', '$mine2'])  # never a chat line

if __name__ == '__main__': unittest.main()
