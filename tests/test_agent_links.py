"""wizard-os#2017: every item an agent tool returns carries a link that opens exactly that item in the app."""
from urllib.parse import parse_qs, urlsplit

import agent_tools


def test_a_chat_and_its_draft_link_to_that_chat():
    chat = agent_tools._chat({'id': 'p_12-ab', 'display_name': 'Ana', 'identities': []})
    draft = agent_tools._draft({'id': 'd1', 'revision': 1, 'state': 'draft', 'person_id': 'p_12-ab', 'text': 'Hi'})
    assert chat['link'] == draft['link']
    u = urlsplit(chat['link'])
    assert u.path == '/wizard-os-home/' and parse_qs(u.query) == {'open': ['messenger'], 'page': ['#chat=p_12-ab']}


def test_no_link_for_an_id_the_page_cannot_open():
    # static/unified.js takeChatLink opens #chat=<[A-Za-z0-9_-]{1,64}> only.
    for chat_id in ('wizard:abc', '', None, 'a b'):
        assert 'link' not in agent_tools._chat({'id': chat_id, 'identities': []})
