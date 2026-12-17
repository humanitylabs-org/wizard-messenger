#!/usr/bin/env python3
"""Issue 887: two-account safety-number canary on the real engine (patched wn/wnd, patch 0005) over real relays.

Starts two Messenger containers from IMAGE (default wizard-messenger:i887), makes two fresh addresses, a DM (invite,
accept, one text each way), then reads each side's roster (`group_roster`: every member with its MLS leaf signature
key) and checks both sides see the same leaf keys and derive the same 60-digit safety number (safety_numbers.py).
Names end in -{TAG}.
Run: IMAGE=wizard-messenger:i887 TAG=887 PORT=18887 python3 tools/safety_canary.py
"""
import json, os, secrets, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / 'tools'))
os.environ.setdefault('IMAGE', 'wizard-messenger:i887')
os.environ.setdefault('TAG', '887')
os.environ.setdefault('PORT', '18887')
os.environ.setdefault('BLOCK', '')
import relay_canary as rc  # noqa: E402
import safety_numbers as sn  # noqa: E402


def main():
    ids = {}
    for n in rc.NODES:
        rc.sh('docker', 'rm', '-f', f'canary-{n}-{rc.TAG}', check=False); rc.sh('docker', 'volume', 'rm', '-f', f'canary-{n}-{rc.TAG}', check=False)
    try:
        for n in rc.NODES:
            rc.start(n, rc.NODES[n], block=[])
        for n in rc.NODES:
            rc.wait_up(n)
            rc.call(n, 'setup', {'action': 'create', 'vault_password': rc.PASS, 'display_name': f'Safety {n.upper()} {rc.TAG}'})
            ids[n] = rc.call(n, 'identity')['identity']
        for n in rc.NODES:  # the key package must be on a reachable relay before anyone can invite
            rc.until(f'{n} key package', lambda: (lambda r: r if any(e['kind'] in (30443, 443) for e in r['events']) else None)(
                json.loads(rc.sh('node', str(ROOT / 'tools/relay_events.cjs'), rc.SECOND, ids[n]['account_id']))), 90)
        dm = rc.call('a', 'create_dm', {'pubkey': ids['b']['npub']})
        group_a = dm.get('group_id') or dm['dm']['group_id']
        invite = rc.until('b sees the invitation', lambda: (rc.call('b', 'invites') or {}).get('invites') or None, 150)[0]
        group_b = invite['group_id']
        rc.call('b', 'invite_action', group_b, 'accept')
        rc.call('b', 'send', group_b, {'text': 'hello safety', 'request_id': secrets.token_hex(16)})
        rc.until('a reads b', lambda: 'hello safety' in rc.texts('a', group_a), 150)
        rosters = {n: rc.call(n, 'group_roster', g) for n, g in (('a', group_a), ('b', group_b))}
        for n, r in rosters.items():
            print(n, 'own', r['own'][:16], [(m['member_id'][:16], (m.get('signature_key') or '')[:16]) for m in r['members']])
            assert len(r['members']) == 2 and all(m.get('signature_key') for m in r['members']), 'every member has a leaf key'
        numbers = {}
        for n, r in rosters.items():
            sheet = sn.SafetyNumbers(Path(os.environ.get('TMPDIR', '/tmp')) / f'safety-canary-{n}-{rc.TAG}.json').sheet(group_a if n == 'a' else group_b, r['own'], r['members'])
            numbers[n] = sheet['members'][0]['number']
            print(n, 'safety number', numbers[n])
        assert numbers['a'] == numbers['b'], 'both sides show the same safety number'
        key_a = {m['member_id']: m['signature_key'] for m in rosters['a']['members']}
        key_b = {m['member_id']: m['signature_key'] for m in rosters['b']['members']}
        assert key_a == key_b, 'both sides see the same leaf keys'
        print('PASS same 60-digit number on both sides; leaf keys agree')
    finally:
        for n in rc.NODES:
            rc.sh('docker', 'rm', '-f', f'canary-{n}-{rc.TAG}', check=False)
            rc.sh('docker', 'volume', 'rm', '-f', f'canary-{n}-{rc.TAG}', check=False)


if __name__ == '__main__':
    main()
