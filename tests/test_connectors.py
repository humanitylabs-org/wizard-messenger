"""Offline contracts only: synthetic fixtures are never live-account evidence."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import EngineError
from unified_setup import setup
from connector_setup import setup_connectors
from connectors import Connectors, MATRIX_NETWORKS, room_network
from connector_inbox import ConnectorInbox


class ConnectorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR'))
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        with patch.dict(os.environ, {'TELEGRAM_API_ID': '', 'TELEGRAM_API_HASH': ''}):
            setup(self.root)
        self.reader = Mock(side_effect=AssertionError('Unexpected network I/O'))

    def test_default_dormant_no_network_no_secrets_exposed(self):
        setup_connectors(self.root)
        providers = Connectors(self.root / 'unified', reader=self.reader)
        self.assertEqual(providers.health()['providers']['signal'], 'not_configured')
        self.assertFalse(providers.health()['account_authentication_attempted'])
        statuses = providers.dispatch('GET', [], {})['providers']
        self.assertEqual(len(statuses), 12)
        self.assertEqual({s['state'] for s in statuses}, {'not_configured', 'unsupported'})
        self.reader.assert_not_called()
        for name in ('whatsapp', 'signal', 'slack'):
            self.assertFalse((self.root / name / 'configured').exists())
            with self.assertRaises(EngineError):
                providers.dispatch('POST', [name, 'start'], {'flow': 'qr'})

    def test_configuration_idempotent_unique_credentials_telegram_unchanged(self):
        old = (self.root / 'telegram' / 'config.yaml').read_bytes()
        setup_connectors(self.root, ('whatsapp', 'signal', 'slack'))
        secrets_path = self.root / 'unified' / 'connector-secrets.json'
        private = secrets_path.read_bytes()
        setup_connectors(self.root, ('whatsapp', 'signal', 'slack'))
        self.assertEqual(private, secrets_path.read_bytes())
        self.assertEqual(old, (self.root / 'telegram' / 'config.yaml').read_bytes())
        keys = json.loads(private)
        self.assertEqual(len({keys[n]['provisioning'] for n in keys}), 11)
        for name in ('whatsapp', 'signal', 'slack'):
            conf = json.loads((self.root / name / 'config.yaml').read_text())
            self.assertEqual(conf['bridge']['permissions']['*'], 'block')
            self.assertFalse(conf['encryption']['default'])
            self.assertFalse(conf['matrix']['federate_rooms'])
            self.assertFalse(conf['provisioning']['allow_matrix_auth'])
            self.assertEqual(secrets_path.stat().st_mode & 0o777, 0o600)
            reg = json.loads((self.root / 'matrix' / (name + '-registration.yaml')).read_text())
            self.assertEqual(reg['as_token'], conf['appservice']['as_token'])
        setup_connectors(self.root)
        matrix = json.loads((self.root / 'matrix' / 'homeserver.yaml').read_text())
        self.assertEqual(len(matrix['app_service_config_files']), 13)  # + issue 445's call token service
        self.assertFalse((self.root / 'signal' / 'configured').exists())

    def test_owner_enable_wakes_only_selected_preinstalled_bridge(self):
        setup_connectors(self.root)
        before = (self.root / 'unified' / 'connector-secrets.json').read_bytes()
        controller = Connectors(self.root / 'unified', writer=Mock())
        self.assertEqual(controller.dispatch('POST', ['signal', 'enable'], {}), {'enabled': True, 'network': 'signal'})
        self.assertTrue((self.root / 'signal' / 'configured').exists())
        self.assertFalse((self.root / 'whatsapp' / 'configured').exists())
        self.assertEqual(before, (self.root / 'unified' / 'connector-secrets.json').read_bytes())
        config = json.loads((self.root / 'matrix' / 'homeserver.yaml').read_text())
        self.assertEqual(len(config['app_service_config_files']), 13)
        self.assertEqual(len(set(config['app_service_config_files'])), 13)
        read_only = Connectors(self.root / 'unified')
        with self.assertRaises(EngineError): read_only.dispatch('POST', ['whatsapp', 'enable'], {})
        self.assertFalse((self.root / 'whatsapp' / 'configured').exists())

    def test_line_enable_validates_private_prerequisites_before_waking(self):
        setup_connectors(self.root)
        controller = Connectors(self.root / 'unified', reader=self.reader, writer=Mock())
        config_path = self.root / 'unified' / 'connectors.json'
        secret_path = self.root / 'unified' / 'connector-secrets.json'
        before = config_path.read_bytes()
        original = secret_path.read_bytes()
        # Inject invalid synthetic configuration in memory; never rewrite credentials.
        read_text = Path.read_text
        for invalid in (None, '', 'too-short', 123):
            fixture = json.dumps({'line': {'provisioning': invalid}})
            def fixture_read(path, *args, **kwargs):
                return fixture if path == secret_path else read_text(path, *args, **kwargs)
            with patch.object(Path, 'read_text', fixture_read), self.subTest(invalid=invalid), self.assertRaises(EngineError) as error:
                controller.dispatch('POST', ['line', 'enable'], {})
            self.assertEqual(error.exception.code, 'connector_not_configured')
            self.assertEqual(config_path.read_bytes(), before)
            self.assertFalse((self.root / 'line' / 'configured').exists())
        self.assertEqual(controller.dispatch('POST', ['line', 'enable'], {}), {'enabled': True, 'network': 'line'})
        self.assertTrue((self.root / 'line' / 'configured').exists())
        self.assertFalse((self.root / 'signal' / 'configured').exists())
        self.assertEqual(secret_path.read_bytes(), original)
        self.reader.assert_not_called()
        self.assertIsNotNone(controller.writer)
        controller.writer.assert_not_called()  # enable cannot perform account login or send

    def test_cookie_step_is_sanitized_for_paste_sign_in(self):
        from connectors import cookie_step
        out = cookie_step({'url': 'https://x.com/i/flow/login', 'extract_js': 'steal()', 'wait_for_url_pattern': '.*',
                           'fields': [{'id': 'ct0', 'required': True, 'sources': [{'type': 'cookie', 'name': 'ct0', 'cookie_domain': 'x.com'}]},
                                      {'id': 'bad id!', 'sources': []}, {'id': 'h', 'sources': [{'type': 'evil', 'name': 'x'}]}]})
        self.assertEqual(out, {'url': 'https://x.com/i/flow/login', 'fields': [
            {'id': 'ct0', 'required': True, 'sources': [{'type': 'cookie', 'name': 'ct0'}]}, {'id': 'h', 'required': True, 'sources': []}]})
        self.assertEqual(cookie_step({'url': 'javascript:alert(1)'})['url'], '')

    def test_networks_listed_by_popularity_soon_last(self):
        # Miguel, 16 Dec 2026: WhatsApp first, Google Messages near the end, never alphabetical; Soon after the rest.
        setup_connectors(self.root)
        order = [s['network'] for s in Connectors(self.root / 'unified', reader=self.reader).dispatch('GET', [], {})['providers']]
        self.assertEqual(order[0], 'whatsapp')
        self.assertEqual(order[-1], 'kakaotalk')
        self.assertGreater(order.index('gmessages'), order.index('slack'))
        self.assertLess(order.index('telegram'), order.index('signal'))

    def test_fresh_box_telegram_without_wizard_keys_offers_guided_keys(self):
        # Miguel, 16 Dec 2026: no WizardOS keys = a normal tile that guides the owner to make his own, never Soon.
        setup_connectors(self.root)
        c = Connectors(self.root / 'unified', reader=self.reader, writer=Mock())
        c.telegram_app = self.root / 'no-keys.json'
        status = c.status('telegram')
        self.assertEqual((status['state'], status['supported'], status['needs_keys']), ('not_configured', True, True))
        self.assertNotIn('installation', status['message'])
        self.assertNotIn('Soon', status['message'])
        with self.assertRaises(EngineError) as e:
            c.dispatch('POST', ['telegram', 'enable'], {})
        self.assertEqual(e.exception.code, 'telegram_keys_needed')
        self.assertFalse((self.root / 'telegram' / 'configured').exists())
        # The owner's own keys from the guided setup make it a normal Telegram (no more needs_keys).
        from telegram_application import configure_application
        configure_application(self.root, {'api_id': '1234567', 'api_hash': 'a' * 32})
        c.reader = Mock(return_value={'logins': [], 'login_flows': [{'id': 'qr'}, {'id': 'phone'}]})
        after = c.status('telegram')
        self.assertNotIn('needs_keys', after)
        self.assertEqual([f['id'] for f in after['flows']], ['qr', 'phone'])
        # Never overwritten: a second, different save is refused and the first keys stay.
        with self.assertRaises(EngineError) as again:
            configure_application(self.root, {'api_id': '7654321', 'api_hash': 'b' * 32})
        self.assertEqual(again.exception.code, 'telegram_already_configured')
        self.assertEqual(json.loads((self.root / 'telegram' / 'config.yaml').read_text())['network']['api_id'], 1234567)

    def test_fresh_box_telegram_connect_applies_wizard_keys_once(self):
        setup_connectors(self.root)
        keys = self.root / 'wizard-telegram.json'
        keys.write_text(json.dumps({'api_id': '123456', 'api_hash': 'b' * 32}))  # synthetic, never used against Telegram
        c = Connectors(self.root / 'unified', reader=self.reader, writer=Mock())
        c.telegram_app = keys
        self.assertEqual(c.status('telegram')['state'], 'not_configured')
        self.assertTrue(c.status('telegram')['supported'])
        before = (self.root / 'unified' / 'connector-secrets.json').read_bytes()
        self.assertEqual(c.dispatch('POST', ['telegram', 'enable'], {}), {'enabled': True, 'network': 'telegram'})
        self.assertTrue((self.root / 'telegram' / 'configured').exists())
        self.assertEqual(json.loads((self.root / 'telegram' / 'config.yaml').read_text())['network']['api_id'], 123456)
        self.assertTrue(json.loads((self.root / 'unified' / 'connectors.json').read_text())['telegram']['enabled'])
        self.assertFalse((self.root / 'whatsapp' / 'configured').exists())
        self.assertEqual(before, (self.root / 'unified' / 'connector-secrets.json').read_bytes())
        # A second Connect (or a box whose owner set his own keys) never replaces the keys it has.
        keys.write_text(json.dumps({'api_id': '654321', 'api_hash': 'c' * 32}))
        self.assertEqual(c.dispatch('POST', ['telegram', 'enable'], {}), {'enabled': True, 'network': 'telegram'})
        self.assertEqual(json.loads((self.root / 'telegram' / 'config.yaml').read_text())['network']['api_id'], 123456)
        # Read-only callers can't start it.
        with self.assertRaises(EngineError):
            Connectors(self.root / 'unified').dispatch('POST', ['telegram', 'enable'], {})

    def test_owner_keys_keep_telegram_offered_without_wizard_keys(self):
        from telegram_application import configure_application
        setup_connectors(self.root)
        configure_application(self.root, {'api_id': '777', 'api_hash': 'd' * 32})
        c = Connectors(self.root / 'unified', reader=Mock(return_value={'logins': [], 'login_flows': [{'id': 'qr'}]}), writer=Mock())
        c.telegram_app = self.root / 'no-keys.json'
        self.assertEqual(c.status('telegram')['state'], 'disconnected')

    def test_invalid_network_rejected(self):
        with self.assertRaises(ValueError): setup_connectors(self.root, ('unknown',))

    def test_missing_writer_never_attempts_login(self):
        setup_connectors(self.root, ('signal',))
        p = Connectors(self.root / 'unified', reader=self.reader)
        with self.assertRaises(EngineError) as exc:
            p.dispatch('POST', ['signal', 'start'], {'flow': 'qr'})
        self.assertEqual(exc.exception.code, 'sender_required')
        self.reader.assert_not_called()

    def test_official_login_contract_and_memory_only_state(self):
        setup_connectors(self.root, ('whatsapp',))
        writer = Mock(return_value={'login_id': 'abc123', 'type': 'display_and_wait', 'step_id': 'fi.mau.whatsapp.login.qr', 'display_and_wait': {'type': 'qr', 'data': 'synthetic-qr'}, 'secret_extra': 'do-not-return'})
        p = Connectors(self.root / 'unified', reader=self.reader, writer=writer)
        result = p.dispatch('POST', ['whatsapp', 'start'], {'flow': 'qr'})
        self.assertNotIn('secret_extra', result)
        self.assertTrue(writer.call_args.kwargs['path'].startswith('/_matrix/provision/v3/login/start/qr?user_id='))
        self.assertNotIn('synthetic-qr', repr(p.pending))
        writer.return_value = {'type': 'complete', 'complete': {'access_token': 'not-returned'}}
        result = p.dispatch('POST', ['whatsapp', 'step'], {'login_id': 'abc123', 'step_id': 'fi.mau.whatsapp.login.qr', 'type': 'display_and_wait', 'fields': {}})
        self.assertNotIn('complete', result)
        self.assertFalse(p.pending)
        self.reader.assert_not_called()

    def test_cross_provider_path_and_expired_steps_rejected(self):
        setup_connectors(self.root, ('signal', 'whatsapp'))
        writer = Mock(return_value={'login_id': 'abc123', 'type': 'display_and_wait', 'step_id': 'fi.mau.signal.login.qr'})
        p = Connectors(self.root / 'unified', writer=writer)
        p.dispatch('POST', ['signal', 'start'], {'flow': 'qr'})
        payload = {'login_id': '../evil', 'type': 'display_and_wait', 'step_id': 'fi.mau.signal.login.qr'}
        for name in ('signal', 'whatsapp'):
            with self.assertRaises(EngineError): p.dispatch('POST', [name, 'step'], payload)
        p.pending['signal'] = (0, ('abc123', 'fi.mau.signal.login.qr', 'display_and_wait'))
        payload['login_id'] = 'abc123'
        with self.assertRaises(EngineError): p.dispatch('POST', ['signal', 'step'], payload)
        self.assertEqual(writer.call_count, 1)

    def test_connected_requires_actual_remote_connected_state(self):
        setup_connectors(self.root, ('signal',))
        reader = Mock(return_value={'logins': [{'id': 'synthetic', 'state': {'state_event': 'BAD_CREDENTIALS'}}], 'login_flows': [{'id': 'qr'}, {'id': 'made-up'}]})
        p = Connectors(self.root / 'unified', reader=reader)
        self.assertEqual(p.status('signal')['state'], 'degraded')
        reader.return_value['logins'][0]['state']['state_event'] = 'CONNECTED'
        status = p.status('signal')
        self.assertEqual(status['state'], 'connected')
        self.assertFalse(status['capabilities']['live_parity_verified'])
        self.assertEqual(status['flows'], [{'id': 'qr', 'name': 'qr'}])

    def test_owner_sees_the_bridges_real_state(self):
        # Issue 562: signed out, reconnecting by itself, or stuck and not receiving; each with the bridge's own words.
        setup_connectors(self.root, ('slack',))
        state = {'state_event': 'UNKNOWN_ERROR', 'error': 'slack-unknown-fetch-error',
                 'message': 'Unknown error from Slack: Post "https://slack.com/api/client.userBoot": EOF'}
        reader = Mock(return_value={'logins': [{'id': 'T1-U1', 'state': state}], 'login_flows': [{'id': 'token'}]})
        p = Connectors(self.root / 'unified', reader=reader)
        s = p.status('slack')
        self.assertEqual((s['state'], s['connection']), ('degraded', 'not_receiving'))
        self.assertEqual(s['message'], 'Not receiving Slack messages: Unknown error from Slack: Post "https://slack.com/api/client.userBoot": EOF. Sign in again to restart it.')
        state.update(state_event='TRANSIENT_DISCONNECT', error='slack-connection-error', message='Failed to connect to Slack, retrying')
        s = p.status('slack')
        self.assertEqual((s['state'], s['connection']), ('degraded', 'reconnecting'))
        self.assertEqual(s['message'], 'Failed to connect to Slack, retrying. Reconnecting to Slack by itself; messages that came in meanwhile follow once it is back.')
        state.update(state_event='BAD_CREDENTIALS', error='slack-invalid-auth', message='Invalid credentials, please log in again')
        s = p.status('slack')
        self.assertEqual((s['state'], s['connection'], s['message']), ('degraded', 'signin', 'Invalid credentials, please log in again'))
        state.update(state_event='LOGGED_OUT', message=None)
        self.assertEqual(p.status('slack')['message'], 'Slack signed this account out. Sign in again.')
        state.update(state_event='CONNECTED')
        s = p.status('slack')
        self.assertEqual((s['state'], s['connection'], s['message']), ('connected', 'connected', ''))
        reader.return_value = {'logins': [], 'login_flows': [{'id': 'token'}]}
        self.assertNotIn('connection', p.status('slack'))

    def test_line_outdated_e2ee_keys_ask_for_sign_in(self):
        # Issue 572: beeper/line (since #298/#318) reports a login whose stored E2EE keys are out of date as
        # BAD_CREDENTIALS line-e2ee-key-missing with RELOGIN, worded for Beeper. The LINE card says what to do here.
        setup_connectors(self.root, ('line',))
        state = {'state_event': 'BAD_CREDENTIALS', 'error': 'line-e2ee-key-missing', 'user_action': 'RELOGIN',
                 'message': 'LINE encryption keys are unavailable. Reconnect LINE in Beeper to restore message decryption.'}
        reader = Mock(return_value={'logins': [{'id': 'u0123', 'name': 'James', 'state': state}],
                                    'login_flows': [{'id': 'dev.highest.matrix.line.qr_login'}]})
        p = Connectors(self.root / 'unified', reader=reader)
        s = p.status('line')
        self.assertEqual((s['state'], s['connection']), ('degraded', 'signin'))
        self.assertIn('PIN', s['message'])
        self.assertNotIn('Beeper', s['message'])
        state.update(error='line-logged-out', message='LINE logged this session out after a long period of inactivity. '
                     'Click Reconnect in Beeper to reconnect LINE.')
        self.assertEqual(p.status('line')['message'],
                         'LINE logged this session out after a long period of inactivity. Sign in to LINE again.')
        state.update(state_event='CONNECTED', error=None, message=None)
        self.assertEqual(p.status('line')['connection'], 'connected')

    def test_line_bridge_pin_has_e2ee_key_fixes(self):
        # Issue 572: the LINE bridge is built from upstream beeper/line 6ea0619 (2 Dec 2026), which carries the E2EE
        # reconnect fixes (#298, #309, #318, #346, #348, #350, #351, #366); the workflow, provenance and Dockerfile agree.
        root = Path(__file__).resolve().parents[1]
        commit = '6ea0619b1b51c8f613a2b450b583facc9ac8b5b7'
        line = json.loads((root / 'plumbing/connectors-provenance.json').read_text())['line']
        self.assertEqual(line['source_commit'], commit)
        self.assertIn('LINE_COMMIT: ' + commit, (root / '.github/workflows/bridges.yml').read_text())
        self.assertIn(commit, (root / 'plumbing/line.Dockerfile').read_text())
        patch_file = root / line['patches'][0]['file']
        self.assertEqual(hashlib.sha256(patch_file.read_bytes()).hexdigest(), line['patches'][0]['sha256'])
        # Upstream bridges the owner's own reads itself now (#317); our patch keeps only the photo groups.
        self.assertNotIn('own_read.go', patch_file.read_text())
        # The bridge saves its E2EE secure file under data/ relative to its working directory /data.
        compose = (root / 'runtipi/docker-compose.yml').read_text()
        self.assertIn('mkdir -p /data/tmp /data/data && rm -rf /data/tmp/*; exec /usr/bin/matrix-line', compose)
        # The recipe runs the image bridges.yml built from it (revision label 6ea0619), not the 72c7a51 one. Issue 637:
        # sha-8c83de7 carried the patch's key-ID logging and the retry of messages that failed to decrypt; sha-2e2a35d
        # (reopened 637) adds the account key watch; sha-b336087 (issue 728) the photos of shared LINE posts.
        self.assertNotIn('wizard-line-bridge:sha-b1c581236bc09568bf781ab54b0d88da7576343e', compose)
        self.assertNotIn('wizard-line-bridge:sha-098d1c03508f40dfe721302bc39b9c396c2a386d', compose)
        self.assertNotIn('wizard-line-bridge:sha-8c83de733a4e296eee4be0f0be33ea21724f9c18', compose)
        self.assertNotIn('wizard-line-bridge:sha-2e2a35d004e54376be9ca1d7426cbcfde5136de8', compose)
        self.assertIn('wizard-line-bridge:sha-b336087c5a9669f736c9ffa38e283aa434799ebc@sha256:3b7945b0', compose)
        self.assertIn('func (h *Handler) convertPostWithPhotos', patch_file.read_text())
        self.assertIn('LINE account E2EE key changed', patch_file.read_text())
        self.assertIn('getE2EEPublicKeysEx', patch_file.read_text())
        self.assertIn('LINE E2EE keys at bridge start', patch_file.read_text())
        self.assertIn('func (lc *LineClient) retryUndecrypted', patch_file.read_text())

    def test_slack_bridge_retries_and_catches_up(self):
        # Issue 562: v0.2610.0 gave up for good after one failed start-up request and lost what came in while its
        # socket reconnected; v0.2611.0 retries and fetches the gap. Pinned by digest in the recipe and provenance.
        root = Path(__file__).resolve().parents[1]
        pin = json.loads((root / 'plumbing/connectors-provenance.json').read_text())['slack']
        self.assertEqual(pin['tag'], 'v0.2611.0')
        compose = (root / 'runtipi/docker-compose.yml').read_text()
        self.assertIn('image: ' + pin['image'], compose)
        self.assertEqual(compose.count('mautrix-slack@'), 1)  # GHCR copy of upstream_image (issue 584)
        self.assertEqual(pin['image'].split('@')[1], pin['upstream_image'].split('@')[1])

    def test_slack_personal_flow_not_bot_app(self):
        setup_connectors(self.root, ('slack',))
        writer = Mock()
        p = Connectors(self.root / 'unified', writer=writer)
        for flow in ('app', 'qr'):  # token & cookie is a personal login (browser sign-in); app is bot-only
            with self.assertRaises(EngineError): p.dispatch('POST', ['slack', 'start'], {'flow': flow})
        writer.assert_not_called()

    def test_unsupported_honest(self):
        p = Connectors(self.root / 'unified')
        for name in ('kakaotalk',):
            self.assertEqual(p.status(name)['state'], 'unsupported')
            with self.assertRaises(EngineError) as exc: p.dispatch('POST', [name, 'start'], {'flow': 'qr'})
            self.assertEqual(exc.exception.code, 'unsupported_network')

    def test_telegram_pending_step_is_owner_view_only_not_machine_status(self):
        setup_connectors(self.root, ('signal',))
        inbox = ConnectorInbox(self.root, Mock(), sender=Mock())
        inbox.connectors.remember('telegram', {'login_id': 'local', 'step_id': 'code', 'type': 'user_input', 'user_input': {'fields': []}})
        self.assertNotIn('pending_login', inbox.telegram_status())
        view = inbox.dispatch('GET', '/api/unified/telegram/status', {})
        self.assertEqual(view['pending_login']['login_id'], 'local')
        self.assertNotIn('local', json.dumps(inbox.connectors.health()))
        inbox.close()

    def test_metadata_allowlist_and_ambiguous_rejection(self):
        event = lambda network, bot=None: {'type': 'm.bridge', 'sender': '@%sbot:messenger.internal' % (bot or network), 'content': {'protocol': {'id': network}}}
        for name in MATRIX_NETWORKS: self.assertEqual(room_network([event(name)]), name)
        self.assertIsNone(room_network([event('unknown')]))
        self.assertIsNone(room_network([event('signal'), event('telegram')]))

    def inbox(self, sender=None):
        engine = Mock()
        engine.status.return_value = {'state': 'dormant'}
        inbox = ConnectorInbox(self.root, engine, sender)
        self.addCleanup(inbox.close)
        self.addCleanup(inbox.store._conn.close)
        inbox.store.put('matrix_token', 'synthetic-read-token')
        return inbox

    def test_ingest_and_sender_routing_all_matrix_networks(self):
        writer = Mock(side_effect=lambda **kw: {'event_id': '$synthetic-' + kw['path'].split('/')[-1]})
        inbox = self.inbox(writer)
        for index, name in enumerate(sorted(MATRIX_NETWORKS)):
            identity = inbox.store.identity(name, '!room-' + name + ':messenger.internal', name)
            inbox.ingest(identity, {}, {'type': 'm.room.message', 'event_id': '$incoming-' + name, 'sender': '@peer:messenger.internal', 'origin_server_ts': 1, 'content': {'msgtype': 'm.text', 'body': 'synthetic'}})
            self.assertEqual(inbox.store.messages(identity['person_id'])[0]['network'], name)
            result = inbox.send(identity['person_id'], {'client_id': 'client00' + str(index), 'text': 'offline test'})
            self.assertEqual(result['state'], 'sent')
            self.assertEqual(writer.call_args.kwargs['network'], 'matrix')
            self.assertEqual(writer.call_args.kwargs['method'], 'PUT')
        inbox.engine.send.assert_not_called()

    def test_no_writer_blocks_text_media_typing_edit_delete_reaction(self):
        inbox = self.inbox()
        identity = inbox.store.identity('signal', '!room:messenger.internal', 'Synthetic')
        pid = identity['person_id']
        inbox.store.add_message('$test', identity, inbox.owner, True, 'test', 1)
        operations = [lambda: inbox.send(pid, {'client_id': 'client000', 'text': 'test'}),
                      lambda: inbox.upload(pid, 'image', b'\x89PNG\r\n\x1a\n' + b'0' * 16),
                      lambda: inbox.set_typing(pid, {'typing': True}),
                      lambda: inbox.edit('$test', {'text': 'changed'}),
                      lambda: inbox.delete('$test', {'everyone': True}),
                      lambda: inbox.react('$test', {'key': 'x'})]
        with patch('connector_inbox.urlopen', side_effect=AssertionError('Network forbidden')):
            for operation in operations:
                with self.assertRaises(EngineError) as exc: operation()
                self.assertEqual(exc.exception.code, 'sender_required')
        inbox.engine.send.assert_not_called()

    def test_upload_routes_binary_through_sender(self):
        writer = Mock(return_value={'content_uri': 'mxc://messenger.internal/synthetic'})
        inbox = self.inbox(writer)
        identity = inbox.store.identity('whatsapp', '!room:messenger.internal', 'Synthetic')
        data = b'\x89PNG\r\n\x1a\n' + b'0' * 16
        inbox.upload(identity['person_id'], 'image', data)
        self.assertEqual(writer.call_args.kwargs['body'], data)
        self.assertEqual(writer.call_args.kwargs['content_type'], 'image/png')

    def test_matrix_read_cannot_bootstrap_owner(self):
        inbox = self.inbox()
        inbox.store.put('matrix_token', '')
        with patch('connector_inbox.http', side_effect=AssertionError('Network forbidden')):
            with self.assertRaises(EngineError) as exc: inbox.mx('/sync')
        self.assertEqual(exc.exception.code, 'owner_bootstrap_required')

    def test_room_meta_network_and_trusted_invites(self):
        setup_connectors(self.root, ('signal',))
        inbox = self.inbox()
        self.assertTrue(inbox.trusted_inviter('@signal_uuid:messenger.internal'))
        self.assertFalse(inbox.trusted_inviter('@signal_uuid:evil.example'))
        self.assertFalse(inbox.trusted_inviter('@whatsapp_123:messenger.internal'))
        for name in MATRIX_NETWORKS:
            state = [{'type': 'm.bridge', 'sender': '@%sbot:messenger.internal' % name, 'content': {'protocol': {'id': name}, 'com.beeper.room_type.v2': 'dm'}}]
            with patch.object(inbox, 'mx', return_value=state):
                self.assertEqual(inbox.room_meta('!' + name, {})['network'], name)

    def test_sync_ingests_every_supported_network_without_account_credentials(self):
        inbox = self.inbox()
        joined = {('!room-' + n): {'timeline': {'events': [{'type': 'm.room.message', 'event_id': '$' + n, 'sender': '@peer:messenger.internal', 'content': {'msgtype': 'm.text', 'body': 'synthetic ' + n}}]}} for n in MATRIX_NETWORKS}
        def matrix(path, *args, **kwargs):
            if path.startswith('/sync?'):
                return {'next_batch': 'offline-next', 'rooms': {'join': joined}}
            if path.endswith('/state'):
                network = next(n for n in MATRIX_NETWORKS if ('room-' + n) in path)
                return [{'type': 'm.bridge', 'sender': '@%sbot:messenger.internal' % network, 'content': {'protocol': {'id': network}, 'com.beeper.room_type.v2': 'dm'}}]
            if '/messages?' in path:
                return {'chunk': []}
            raise AssertionError('Unexpected Matrix request ' + path)
        inbox.history_sync = True
        with patch.object(inbox, 'mx', side_effect=matrix):
            self.assertEqual(inbox.sync()['state'], 'ready')
        self.assertEqual({i['network'] for p in inbox.store.people() for i in p['identities']}, set(MATRIX_NETWORKS))

    def test_transaction_id_forwarding_and_stale_rejection(self):
        setup_connectors(self.root, ('signal',))
        writer = Mock(return_value={'login_id': 'abc', 'step_id': 'qr', 'txn_id': 'bls_current', 'type': 'display_and_wait'})
        p = Connectors(self.root / 'unified', writer=writer)
        p.dispatch('POST', ['signal', 'start'], {'flow': 'qr'})
        payload = {'login_id': 'abc', 'step_id': 'qr', 'type': 'display_and_wait'}
        with self.assertRaises(EngineError): p.dispatch('POST', ['signal', 'step'], payload)
        payload['txn_id'] = 'bls_current'
        writer.return_value = {'type': 'complete'}
        p.dispatch('POST', ['signal', 'step'], payload)
        self.assertIn('&txn_id=bls_current', writer.call_args.kwargs['path'])

    def test_templates_and_digest_provenance(self):
        root = Path(__file__).resolve().parents[1]
        proof = json.loads((root / 'plumbing/connectors-provenance.json').read_text())
        for name, evidence in proof.items():
            raw = (root / 'plumbing' / (name + '-template.json')).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), evidence['template_sha256'])
            if name == 'line':
                self.assertEqual(len(evidence['source_commit']), 40)
                self.assertEqual(evidence['license'], 'MIT')
            elif evidence.get('custom_build'):
                # Locally built bridge: pinned local image ID plus the upstream registry digest it was built from.
                self.assertRegex(evidence['image'], r'^sha256:[0-9a-f]{64}$')
                self.assertIn('@sha256:', evidence['upstream_image'])
                self.assertEqual({m['platform']['architecture'] for m in evidence['upstream_manifest']['manifests']}, {'amd64', 'arm64'})
                self.assertEqual(len(evidence['built_from_source_revision']), 40)
            else:
                self.assertIn('@sha256:', evidence['image'])
                self.assertEqual({m['platform']['architecture'] for m in evidence['manifest']['manifests']}, {'amd64', 'arm64'})


if __name__ == '__main__': unittest.main()
