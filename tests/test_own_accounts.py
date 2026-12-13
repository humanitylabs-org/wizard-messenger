"""Other Wizard apps read the owner's own X and Instagram usernames (wizard-social issue 11): Wizard Social's Connect
screen says "Found you as @handle" from them. Only an app's App Manager grant opens it (never the gateway's row, a
browser, a bearer or a cookie), and the answer holds usernames only.

Real loopback handlers, fake bridge logins. No accounts, networks or real messages.
"""
import hashlib
import unittest
from pathlib import Path
from unittest.mock import Mock

import test_wizard_agents as gw
from web import own_accounts
from wizard_agents import AppGrant, GatewayGrant

APP_KEY = 's1' * 32
LOGINS = [
    ('twitter', {'id': '7', 'state': {'state_event': 'CONNECTED'}, 'profile': {'username': 'fixture_me', 'name': 'Me', 'phone': '+15550100'}}),
    ('instagram', {'id': '9', 'state_event': 'CONNECTED', 'profile': {'username': '@fixture.me_ig'}}),
    ('instagram', {'id': '10', 'state': {'state_event': 'BAD_CREDENTIALS'}, 'profile': {'username': 'gone'}}),
    ('whatsapp', {'id': '1555', 'profile': {'phone': '+15550101'}}),
    ('telegram', {'id': '3', 'profile': {'username': 'tg_me'}}),
]


class OwnAccounts(unittest.TestCase):
    # The same loopback Messenger as the gateway tests (test_wizard_agents.WizardAgentGateway).
    setUp_base = gw.WizardAgentGateway.setUp_base
    request = gw.WizardAgentGateway.request
    session = gw.WizardAgentGateway.session
    owner_headers = gw.WizardAgentGateway.owner_headers
    agent = gw.WizardAgentGateway.agent
    level = gw.WizardAgentGateway.level
    mcp = gw.WizardAgentGateway.mcp
    tearDown = gw.WizardAgentGateway.tearDown

    def setUp(self):
        gw.WizardAgentGateway.setUp(self)
        gw.grants_file(self.grants, [
            {'from': 'wizard-social', 'sha256': hashlib.sha256(APP_KEY.encode()).hexdigest()},
            {'from': 'host:agent-service', 'sha256': hashlib.sha256(gw.KEY.encode()).hexdigest()}])
        self.server.app_grants = AppGrant(self.grants)
        self.server.gateway_grant = GatewayGrant(self.grants)
        self.server.unified = Mock(own_profiles=Mock(return_value=LOGINS))
        self.server.own_accounts_cache = None

    def ask(self, headers):
        status, _, data = self.request('GET', '/consumer/v1/own-accounts', headers=headers)
        return status, data

    def test_pure_helper_keeps_connected_usernames_only(self):
        self.assertEqual(own_accounts(LOGINS), [{'network': 'x', 'username': 'fixture_me'},
                                                {'network': 'instagram', 'username': 'fixture.me_ig'}])
        self.assertEqual(own_accounts([('twitter', {'profile': {'username': 'not valid!'}}), ('twitter', 'x')]), [])

    def test_an_app_grant_reads_them_and_nothing_else_gets_in(self):
        status, data = self.ask({'X-Wizard-Grant': APP_KEY})
        self.assertEqual(status, 200, data)
        self.assertEqual(data['accounts'], [{'network': 'x', 'username': 'fixture_me'}, {'network': 'instagram', 'username': 'fixture.me_ig'}])
        self.assertNotIn('+1555', str(data))
        self.server.own_accounts_cache = None
        self.assertEqual(self.ask({'X-Wizard-Grant': gw.KEY})[0], 401)  # the gateway's row is not an app grant
        self.assertEqual(self.ask({'X-Wizard-Grant': 'z9' * 32})[0], 401)
        self.assertEqual(self.ask({})[0], 401)
        for extra in ({'Origin': 'http://127.0.0.1'}, {'Cookie': 'a=b'}, {'Authorization': 'Bearer ' + 'x' * 40}, {'Sec-Fetch-Site': 'same-origin'}):
            self.assertEqual(self.ask({'X-Wizard-Grant': APP_KEY, **extra})[0], 403, extra)
        self.assertEqual(self.request('POST', '/consumer/v1/own-accounts', {}, {'X-Wizard-Grant': APP_KEY})[0], 405)

    def test_gateway_grant_still_only_reads_the_gateway_row(self):
        self.assertTrue(self.server.gateway_grant.matches(gw.KEY))
        self.assertFalse(self.server.gateway_grant.matches(APP_KEY))
        self.assertEqual(self.server.app_grants.caller(APP_KEY), 'wizard-social')
        self.assertIsNone(self.server.app_grants.caller(gw.KEY))

    def test_answer_is_cached_for_a_minute(self):
        for _ in range(3):
            self.assertEqual(self.ask({'X-Wizard-Grant': APP_KEY})[0], 200)
        self.assertEqual(self.server.unified.own_profiles.call_count, 1)

    def test_no_bridges_answers_an_empty_list(self):
        self.server.unified = None
        status, data = self.ask({'X-Wizard-Grant': APP_KEY})
        self.assertEqual((status, data['accounts']), (200, []))


if __name__ == '__main__':
    unittest.main()
