"""Issue 895: each side of a Wizard chat sees which kind of AI (none, private Tinfoil, cloud) reads the other side,
told inside the encrypted chat, with a thread line whenever it changes. A fake wnd stands in for the daemon."""
import os, sys, tempfile, time, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ['MESSENGER_WND_GUARD'] = '0'
import agent_disclosure as ad
import agent_label
import chat_profile
from test_chat_profile import FakeWnd, GROUP, PASS, PEER
from wizard_agents import WizardAgents


class Format(unittest.TestCase):
    def test_round_trip_words_and_ordinary_messages(self):
        cloud = ad.state('cloud', 'openai', 1900000000)
        text = ad.message_text(cloud)
        self.assertTrue(text.startswith('Wizard agent: Cloud agent · ChatGPT'))
        self.assertEqual(ad.read(text), {'class': 'cloud', 'provider': 'ChatGPT', 'until': 1900000000})
        self.assertEqual(ad.read(ad.message_text(ad.state())), {'class': 'none', 'provider': '', 'until': None})
        self.assertEqual(ad.short(ad.state('private')), 'Private · Tinfoil')
        self.assertEqual(ad.short(ad.state('cloud', 'gpt-5.1-mini')), 'Cloud agent')  # never a model name
        self.assertIsNone(ad.read('Wizard agent: No agent'))  # no field: an ordinary message
        self.assertIsNone(ad.read(chat_profile.message_text('James')))
        self.assertIsNone(chat_profile.read(text))
        agent = agent_label.wizard_text('hi', 'Archimedes', 'a' * 64, 'James')
        self.assertIsNone(ad.read(agent))
        self.assertIsNone(agent_label.read(text, PEER['account_id'])[1])  # issue 877: not an agent-sent label

    def test_own_state(self):
        self.assertEqual(ad.own_state([{'level': 'no_access'}]), ad.state())
        self.assertEqual(ad.own_state([{'level': 'no_access'}], tinfoil_chat=True), ad.state('private', 'Tinfoil'))
        # A 24 h Catch me up grant's expiry travels as until; an 'always' grant has none.
        self.assertEqual(ad.own_state([], tinfoil_chat={'until': 2000000000}), ad.state('private', 'Tinfoil', 2000000000))
        self.assertEqual(ad.own_state([], tinfoil_chat={'until': None}), ad.state('private', 'Tinfoil'))
        self.assertEqual(ad.own_state([{'level': 'read_only', 'provider': 'tinfoil'}]), ad.state('private', 'Tinfoil'))
        self.assertEqual(ad.own_state([{'level': 'draft_only', 'provider': 'anthropic'}]), ad.state('cloud', 'Claude'))
        # Fail honest: an agent whose provider is unknown makes it plain "Cloud agent", even beside a known one.
        self.assertEqual(ad.own_state([{'level': 'read_only', 'provider': 'anthropic'}, {'level': 'read_only'}]), ad.state('cloud'))
        self.assertEqual(ad.own_state([{'level': 'read_only', 'until': 2000000000}]), ad.state('cloud', '', 2000000000))
        self.assertEqual(ad.strictest([ad.state(), ad.state('cloud', 'Claude'), ad.state('private')])['class'], 'cloud')

    def test_provider_reaches_the_agent_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            agents = WizardAgents(tmp)
            agents.caller('hermes', 'Archimedes', 'Anthropic')
            agents.set_level('hermes', 'read_only')
            self.assertEqual(WizardAgents(tmp).list()[0]['provider'], 'anthropic')  # kept across a restart
            agents.caller('hermes', None, 'not a provider!')
            self.assertEqual(agents.list()[0]['provider'], 'anthropic')


class OwnSide(unittest.TestCase):
    """web.ViewServer.agent_read: every agent above No access, else a Catch me up grant for that chat."""
    def box(self, levels=(), app_mode="no_access", until=None, catchup=None):
        from types import SimpleNamespace
        import web
        tmp = tempfile.mkdtemp()
        agents = WizardAgents(tmp)
        for ident, level, provider in levels:
            agents.caller(ident, None, provider)
            agents.set_level(ident, level)
        fake = SimpleNamespace(wizard_agents=agents, agent_keys=SimpleNamespace(list=lambda: []),
                               agent_access=SimpleNamespace(effective_mode=lambda: app_mode, until=until),
                               unified=SimpleNamespace(tinfoil_chat=lambda group: catchup))
        return web.ViewServer.agent_read(fake, GROUP)

    def test_classes(self):
        self.assertEqual(self.box(), ad.state())
        self.assertEqual(self.box(catchup={"until": None}), ad.state("private", "Tinfoil"))
        self.assertEqual(self.box(catchup={"until": 2000000000}), ad.state("private", "Tinfoil", 2000000000))
        self.assertEqual(self.box([('hermes', 'read_only', 'claude')], catchup={"until": None}), ad.state("cloud", "Claude"))
        self.assertEqual(self.box([('hermes', 'read_only', 'tinfoil')]), ad.state('private', 'Tinfoil'))
        self.assertEqual(self.box([('hermes', 'draft_only', None)]), ad.state('cloud'))
        self.assertEqual(self.box(app_mode='read_only', until=2000000000), ad.state('cloud', '', 2000000000))


class Chat(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.e = FakeWnd(self.tmp.name)
        self.e.setup({'action': 'unlock', 'vault_password': PASS})
        self.mine = ad.state()
        self.e.agent_read = lambda group: self.mine

    def tearDown(self):
        self.tmp.cleanup()

    def declarations(self):
        return [ad.read(t) for g, t in self.e.sent if ad.read(t)]

    def test_sends_once_then_on_change_then_daily(self):
        now = [10000.0]
        self.e.disclosure.clock = lambda: now[0]
        self.assertTrue(self.e.sync_agent_disclosure())
        self.assertFalse(self.e.sync_agent_disclosure())
        self.assertEqual(self.declarations(), [ad.state()])
        self.mine = ad.state('cloud', 'ChatGPT', 20000)
        self.assertTrue(self.e.sync_agent_disclosure())
        now[0] += ad.REFRESH - 1
        self.assertFalse(self.e.sync_agent_disclosure())
        now[0] += 2
        self.assertTrue(self.e.sync_agent_disclosure())  # the daily refresh
        self.assertEqual(len(self.declarations()), 3)
        page = self.e.messages(GROUP)
        self.assertEqual(page['messages'], [])  # own declarations are never bubbles
        self.assertEqual(page['notices'], [])   # and never a line about the other side

    def test_other_side_changes_show_lines_and_survive_restart(self):
        self.e.receive('Hello', 100)
        self.e.receive(ad.message_text(ad.state()), 101)
        page = self.e.messages(GROUP)
        self.assertEqual(len(page['messages']), 1)  # only "Hello": the declaration is never a bubble
        self.assertEqual(page['notices'], [])  # "No agent" first: nothing changed, no line
        self.e.receive(ad.message_text(ad.state('cloud', 'openai', int(time.time()) + 3600)), 200)
        self.e.receive(ad.message_text(ad.state('cloud', 'openai', int(time.time()) + 3600)), 300)  # a refresh: no line
        self.e.receive(ad.message_text(ad.state()), 400)
        self.e.receive(ad.message_text(ad.state('private')), 500)
        page = self.e.messages(GROUP)
        texts = [n['text'] for n in page['notices']]
        self.assertEqual(len(texts), 3)
        self.assertTrue(texts[0].endswith("agent now reads this chat via ChatGPT"), texts)
        self.assertTrue(texts[1].endswith("agent stopped reading this chat"), texts)
        self.assertTrue(texts[2].endswith("agent is now private (Tinfoil)"), texts)
        view = self.e.agent_read_view(GROUP)
        self.assertEqual(view['strictest']['class'], 'private')
        self.assertEqual(view['yours'], ad.state())
        again = FakeWnd(self.tmp.name)  # restart: the declared state is still there
        self.assertEqual(again.disclosure.theirs(GROUP)[PEER['account_id']]['class'], 'private')

    def test_ended_grant_reads_as_no_agent(self):
        self.e.receive(ad.message_text(ad.state('cloud', 'anthropic', int(time.time()) - 5)), 100)
        self.e.messages(GROUP)
        self.assertEqual(self.e.agent_read_view(GROUP)['strictest']['class'], 'none')


if __name__ == '__main__':
    unittest.main()


class TinfoilChat(unittest.TestCase):
    """unified.UnifiedInbox.tinfoil_chat: only a Catch me up grant for that Wizard chat counts, with its expiry."""
    def test_grant(self):
        from pathlib import Path
        from types import SimpleNamespace
        import catchup
        import unified
        tmp = tempfile.mkdtemp()
        store = unified.PeopleStore(Path(tmp) / 'people.db')
        ident = store.identity('messenger', GROUP, 'Alex')
        svc = catchup.CatchUpService(store, lambda *a: '', lambda *a: None, lambda: [])
        inbox = SimpleNamespace(store=store, catchup=svc)
        self.assertIsNone(unified.UnifiedInbox.tinfoil_chat(inbox, GROUP))
        svc.grant(ident['person_id'], 'day')
        until = unified.UnifiedInbox.tinfoil_chat(inbox, GROUP)['until']
        self.assertTrue(until and until > time.time() + 23 * 3600)
        svc.grant(ident['person_id'], 'always')
        self.assertEqual(unified.UnifiedInbox.tinfoil_chat(inbox, GROUP), {'until': None})
        self.assertIsNone(unified.UnifiedInbox.tinfoil_chat(inbox, 'f' * 64))
