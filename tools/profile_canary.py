#!/usr/bin/env python3
"""Issue 885: two-account check that a Wizard-chat name stays inside the encrypted chat (switch private-profiles).

Starts two Messenger containers from IMAGE (default wizard-messenger:i885; tools/relay_canary.py does the plumbing),
then: A is an existing identity with its name published (switch off); B is a fresh one with the switch on. A turns
the switch on: its published profile (kind 0) is emptied. A invites B: B's invitation names A. Both see each other's
names; A renames and B sees it within a minute; both restart and the names stay; each chat has its one system line.
Prints each account's kind 0 on both default relays. Run: TAG=885 PORT=18985 python3 tools/profile_canary.py
"""
import json, os, secrets, subprocess, sys, time
from pathlib import Path

os.environ.setdefault('IMAGE', 'wizard-messenger:i885')
os.environ.setdefault('TAG', '885')
os.environ.setdefault('PORT', '18985')
os.environ.setdefault('BLOCK', '')
import relay_canary as rc
from relay_canary import NODES, PASS, call, sh, start, step, until, wait_up

ROOT = Path(__file__).resolve().parents[1]
RELAYS = ('wss://relay.eu.whitenoise.chat', 'wss://nostr.21crypto.ch')
SWITCH = 'private-profiles'
LINE = 'Names and pictures now stay inside this chat'


def profiles(account):
    """The newest kind 0 content each default relay holds for `account` (None: no kind 0 there)."""
    out = {}
    for relay in RELAYS:
        events = json.loads(sh('node', str(ROOT / 'tools/relay_events.cjs'), relay, account))['events']
        zeros = sorted((e for e in events if e['kind'] == 0), key=lambda e: e['created_at'])
        out[relay] = json.loads(zeros[-1]['content']) if zeros else None
    return out


def named(content):
    return bool(content) and any(content.get(k) for k in ('name', 'display_name', 'about', 'picture'))


def peer_name(node, group):
    me = call(node, 'identity')['identity']
    dm = next((d for d in call(node, 'dms')['dms'] if d['group_id'] == group), None)
    if not dm: return None
    mine = {me['account_id'], me['npub']}
    return next((m.get('display_name') for m in dm['members'] if not mine.intersection(m.get(k) for k in ('account_id', 'member_id', 'npub'))), None)


def main():
    for n in NODES: sh('docker', 'rm', '-f', f'canary-{n}-{rc.TAG}', check=False); sh('docker', 'volume', 'rm', '-f', f'canary-{n}-{rc.TAG}', check=False)
    try:
        for n, p in NODES.items(): start(n, p, block=[])
        for n in NODES: wait_up(n)
        call('a', 'setup', {'action': 'create', 'vault_password': PASS, 'display_name': 'Alice 885'})
        a = call('a', 'identity')['identity']
        until('a name published (switch off, as before)', lambda: any(named(c) for c in profiles(a['account_id']).values()), 120)
        step('a (switch off): kind 0 on the relays', profiles(a['account_id']))
        call('b', 'switch', SWITCH, True)
        call('b', 'setup', {'action': 'create', 'vault_password': PASS, 'display_name': 'Bob 885'})
        b = call('b', 'identity')['identity']
        step('b identity (fresh, switch on)', b)
        call('a', 'switch', SWITCH, True)
        until('a kind 0 emptied', lambda: not any(named(c) for c in profiles(a['account_id']).values()), 180)
        until('b key package', lambda: any(e['kind'] in (30443, 443) for e in json.loads(sh('node', str(ROOT / 'tools/relay_events.cjs'), RELAYS[1], b['account_id']))['events']), 120)
        # wnd gives a fresh address a made-up name ("Young Pony"); the emptied profile replaces it on every relay.
        until('b kind 0 emptied', lambda: not any(named(c) for c in profiles(b['account_id']).values()), 180)
        step('a after switch on: kind 0', profiles(a['account_id']))
        step('b fresh: kind 0', profiles(b['account_id']))
        group_a = until('a invites b', lambda: call('a', 'create_dm', {'pubkey': b['npub']}), 120)['dm']['group_id']
        invite = until('b sees the invitation', lambda: (call('b', 'invites') or {}).get('invites') or None, 150)[0]
        inviter = next(m.get('display_name') for m in invite['members'] if not {b['account_id'], b['npub']}.intersection(m.get(k) for k in ('account_id', 'member_id', 'npub')))
        step('b invitation sheet names', inviter)
        assert inviter == 'Alice 885', inviter
        group_b = invite['group_id']
        call('b', 'invite_action', group_b, 'accept')
        until('b sees a\'s name', lambda: (call('b', 'messages', group_b, 50), peer_name('b', group_b))[1] == 'Alice 885', 120)
        until('a sees b\'s name', lambda: (call('a', 'messages', group_a, 50), peer_name('a', group_a))[1] == 'Bob 885', 120)
        step('names', {'a sees': peer_name('a', group_a), 'b sees': peer_name('b', group_b)})
        texts = [m.get('text') for m in call('b', 'messages', group_b, 50)['messages']]
        step('b chat bubbles (no profile message among them)', texts)
        assert not any((t or '').startswith('Wizard profile:') for t in texts)
        call('a', 'setup', {'action': 'create', 'vault_password': PASS, 'display_name': 'Alice Renamed 885'})
        started = time.time()
        until('b sees the new name', lambda: (call('b', 'messages', group_b, 50), peer_name('b', group_b))[1] == 'Alice Renamed 885', 60)
        step('rename reached b in seconds', round(time.time() - started, 1))
        step('a kind 0 after rename', profiles(a['account_id']))
        assert not any(named(c) for c in profiles(a['account_id']).values()), 'rename not published'
        for n in NODES: sh('docker', 'restart', f'canary-{n}-{rc.TAG}')
        for n in NODES:
            wait_up(n); call(n, 'setup', {'action': 'unlock', 'vault_password': PASS})
        step('after restart', {'a sees': peer_name('a', group_a), 'b sees': peer_name('b', group_b)})
        assert (peer_name('a', group_a), peer_name('b', group_b)) == ('Bob 885', 'Alice Renamed 885')
        for n, g in (('a', group_a), ('b', group_b)):
            notices = [x['text'] for x in call(n, 'messages', g, 50)['notices']]
            step(f'{n} system line', notices)
            assert LINE in notices
        call('a', 'send', group_a, {'text': 'hello 885', 'request_id': secrets.token_hex(16)})
        until('b reads a text', lambda: 'hello 885' in [m.get('text') for m in call('b', 'messages', group_b, 50)['messages']], 120)
        print('PASS', flush=True)
    finally:
        if os.environ.get('KEEP') != '1':
            for n in NODES: sh('docker', 'rm', '-f', f'canary-{n}-{rc.TAG}', check=False); sh('docker', 'volume', 'rm', '-f', f'canary-{n}-{rc.TAG}', check=False)


if __name__ == '__main__':
    sys.exit(main())
