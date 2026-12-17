#!/usr/bin/env python3
"""Issue 884: two-account Wizard-chat canary over the default relays with one relay blocked.

Starts two Messenger containers from IMAGE (default wizard-messenger:i884) with BLOCK (default the EU WhiteNoise
relay) pointed at 127.0.0.1 inside each container (a hosts deny), makes two fresh addresses, then: invitation,
a text before acceptance, accept, reply, restart both containers, unlock, one more text each way. Also prints wnd's
process arguments and the kind 10002 / 10050 / 30443 events each account has on the relays.
Every name it makes ends in -{TAG} (containers, volumes). Run: python3 tools/relay_canary.py
"""
import json, os, secrets, subprocess, sys, time, urllib.error, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMAGE = os.environ.get('IMAGE', 'wizard-messenger:i884')
BLOCK = [h for h in os.environ.get('BLOCK', 'relay.eu.whitenoise.chat').split(',') if h]
PASS = 'relay-canary-passphrase-' + secrets.token_hex(6)
TAG = os.environ.get('TAG', '884')  # names: canary-a-<TAG>; ports PORT, PORT+1
PORT = int(os.environ.get('PORT', '18884'))
NODES = {'a': PORT, 'b': PORT + 1}
SECOND = os.environ.get('SECOND', 'wss://nostr.21crypto.ch')  # the relay whose events are listed
RELAYS = os.environ.get('RELAYS', '')  # optional MESSENGER_RELAYS for both containers


def sh(*argv, check=True):
    return subprocess.run(argv, check=check, capture_output=True, text=True).stdout.strip()


def start(name, port, block=None, relays=None):
    block = BLOCK if block is None else block
    relays = RELAYS if relays is None else relays
    hosts = [f'--add-host={h}:127.0.0.1' for h in block]
    sh('docker', 'run', '-d', '--name', f'canary-{name}-{TAG}', '--init', '--read-only', '--cap-drop', 'ALL', '--user', '1000:1000',
       '--tmpfs', '/tmp:rw,size=64m,uid=1000,gid=1000', '--tmpfs', '/run/messenger:rw,size=64m,mode=0700,uid=1000,gid=1000',
       '-v', f'canary-{name}-{TAG}:/data', '-p', f'127.0.0.1:{port}:8765', *hosts,
       '-v', f'{ROOT / "tools"}:/canary:ro', *(['-e', f'MESSENGER_RELAYS={relays}'] if relays else []), '--entrypoint', 'dbus-run-session', IMAGE, '--', 'python3', '/canary/relay_canary_driver.py')


def call(name, method, *args, timeout=150):
    req = urllib.request.Request(f'http://127.0.0.1:{NODES[name]}/', method='POST', data=json.dumps({'method': method, 'args': list(args)}).encode(),
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.loads(r.read())
    if not out['ok']: raise RuntimeError(f'{name} {method}: {out["error"]}')
    return out['result']


def wait_up(name):
    for _ in range(120):
        try:
            call(name, 'status', timeout=3); return
        except Exception:
            time.sleep(1)
    raise RuntimeError(f'{name} never came up')


def until(what, fn, seconds=120):
    end = time.time() + seconds
    while time.time() < end:
        try:
            got = fn()
            if got: return got
        except Exception:
            pass
        time.sleep(3)
    raise RuntimeError(f'timed out: {what}')


def wnd_args(name):
    out = sh('docker', 'exec', f'canary-{name}-{TAG}', 'sh', '-c', "for p in /proc/[0-9]*; do tr '\\0' ' ' < $p/cmdline 2>/dev/null; echo; done | grep '^wnd '")
    return out.splitlines()[0] if out else ''


def texts(name, group):
    return [m.get('text') or m.get('body') for m in call(name, 'messages', group, 50).get('messages', [])]


def step(label, value: object = ''):
    print(json.dumps({'step': label, 'value': value}), flush=True)


def main():
    for n in NODES: sh('docker', 'rm', '-f', f'canary-{n}-{TAG}', check=False); sh('docker', 'volume', 'rm', '-f', f'canary-{n}-{TAG}', check=False)
    try:
        for n, p in NODES.items(): start(n, p)
        for n in NODES: wait_up(n)
        ids = {}
        for n in NODES:
            call(n, 'setup', {'action': 'create', 'vault_password': PASS, 'display_name': f'Canary {n.upper()} 884'})
            ids[n] = call(n, 'identity')['identity']
            step(f'{n} address', ids[n]['npub'])
            step(f'{n} wnd args', wnd_args(n))
        for n in NODES:  # the key package must be on a reachable relay before anyone can invite
            out = until(f'{n} key package', lambda: (lambda r: r if any(e['kind'] in (30443, 443) for e in r['events']) else None)(
                json.loads(sh('node', str(ROOT / 'tools/relay_events.cjs'), SECOND, ids[n]['account_id']))), 90)
            step(f'{n} events on {SECOND}', out['events'])
        dm = call('a', 'create_dm', {'pubkey': ids['b']['npub']})
        group_a = dm['dm']['group_id']
        step('invitation sent (a)', group_a)
        call('a', 'send', group_a, {'text': 'before acceptance 884', 'request_id': secrets.token_hex(16)})
        invite = until('b sees the invitation', lambda: (call('b', 'invites') or {}).get('invites') or None, 120)[0]
        group_b = invite['group_id']
        call('b', 'invite_action', group_b, 'accept')
        step('b accepted', group_b)
        until('b reads the pre-acceptance text', lambda: 'before acceptance 884' in texts('b', group_b), 120)
        step('pre-acceptance text arrived', 'before acceptance 884')
        call('b', 'send', group_b, {'text': 'reply 884', 'request_id': secrets.token_hex(16)})
        until('a reads the reply', lambda: 'reply 884' in texts('a', group_a), 120)
        step('reply arrived', 'reply 884')
        for n in NODES: sh('docker', 'restart', f'canary-{n}-{TAG}')
        for n in NODES:
            wait_up(n); call(n, 'setup', {'action': 'unlock', 'vault_password': PASS})
        step('both restarted and unlocked', [wnd_args(n) for n in NODES])
        call('a', 'send', group_a, {'text': 'after restart a 884', 'request_id': secrets.token_hex(16)})
        until('b reads after restart', lambda: 'after restart a 884' in texts('b', group_b), 120)
        call('b', 'send', group_b, {'text': 'after restart b 884', 'request_id': secrets.token_hex(16)})
        until('a reads after restart', lambda: 'after restart b 884' in texts('a', group_a), 120)
        step('history after restart (b)', texts('b', group_b))
        # Settings: add a third relay, see it reachable, remove it, reset; wnd's arguments follow each change and the
        # key package reaches the new relay. Identity and history stay.
        THIRD = os.environ.get('THIRD', 'wss://nostr.mom')  # not one of MDK's own indexer relays
        before = call('a', 'identity')['identity']['account_id']
        state = call('a', 'change_relays', 'add', THIRD)
        step('a added a third relay', {'relays': state['relays'], 'wnd': wnd_args('a')})
        assert THIRD in wnd_args('a').split('--default-account-relays ')[1], 'wnd restarted with the third relay'
        until('a key package on the third relay', lambda: 30443 in {e['kind'] for e in json.loads(
            sh('node', str(ROOT / 'tools/relay_events.cjs'), THIRD, before))['events']}, 150)
        until('a account lists name the third relay', lambda: call('a', 'relay_settings')['published'], 150)
        step(f'{THIRD}: key package there', json.loads(sh('node', str(ROOT / 'tools/relay_events.cjs'), THIRD, before))['events'])
        step(f'{SECOND}: relay lists name the third relay', json.loads(sh('node', str(ROOT / 'tools/relay_events.cjs'), SECOND, before))['events'])
        state = call('a', 'change_relays', 'remove', THIRD)
        assert THIRD not in wnd_args('a'), 'wnd restarted without it'
        step('a removed it', {'relays': state['relays'], 'wnd': wnd_args('a')})
        call('a', 'change_relays', 'add', THIRD); state = call('a', 'change_relays', 'reset')
        step('a reset to defaults', {'relays': state['relays'], 'customized': state['customized'], 'wnd': wnd_args('a')})
        assert call('a', 'identity')['identity']['account_id'] == before, 'identity unchanged'
        call('a', 'send', group_a, {'text': 'after relay changes 884', 'request_id': secrets.token_hex(16)})
        until('b reads after the relay changes', lambda: 'after relay changes 884' in texts('b', group_b), 150)
        step('history after relay changes (a)', texts('a', group_a))
        print('PASS', flush=True)
    finally:
        if os.environ.get('KEEP') != '1':
            for n in NODES: sh('docker', 'rm', '-f', f'canary-{n}-{TAG}', check=False); sh('docker', 'volume', 'rm', '-f', f'canary-{n}-{TAG}', check=False)


def existing_chat():
    """A chat made on the old defaults (both IPF relays) keeps working once both IPF relays are gone, after the owners
    moved to a list with another operator: the chat now also travels over the account's relays."""
    old = 'wss://relay.eu.whitenoise.chat,wss://relay.us.whitenoise.chat'
    for n in NODES: sh('docker', 'rm', '-f', f'canary-{n}-{TAG}', check=False); sh('docker', 'volume', 'rm', '-f', f'canary-{n}-{TAG}', check=False)
    try:
        for n, p in NODES.items(): start(n, p, block=[], relays=old)
        for n in NODES: wait_up(n)
        ids = {}
        for n in NODES:
            call(n, 'setup', {'action': 'create', 'vault_password': PASS, 'display_name': f'Old {n.upper()} 884'})
            ids[n] = call(n, 'identity')['identity']
        until('b key package', lambda: call('a', 'create_dm', {'pubkey': ids['b']['npub']}), 120)
        group_a = call('a', 'dms')['dms'][0]['group_id']
        call('a', 'send', group_a, {'text': 'on the old relays 884', 'request_id': secrets.token_hex(16)})
        group_b = until('b sees the invitation', lambda: (call('b', 'invites') or {}).get('invites') or None, 150)[0]['group_id']
        call('b', 'invite_action', group_b, 'accept')
        until('b reads it', lambda: 'on the old relays 884' in texts('b', group_b), 150)
        step('chat made on the two IPF relays', texts('b', group_b))
        for n in NODES:  # the owners move to a list with another operator (Settings › Relays)
            call(n, 'change_relays', 'add', SECOND); call(n, 'change_relays', 'remove', 'wss://relay.us.whitenoise.chat')
            until(f'{n} lists published', lambda: call(n, 'relay_settings')['published'], 150)
        for n, p in NODES.items():  # both IPF relays gone: same data, hosts deny both
            sh('docker', 'rm', '-f', f'canary-{n}-{TAG}')
            start(n, p, block=['relay.eu.whitenoise.chat', 'relay.us.whitenoise.chat'], relays='')
        for n in NODES:
            wait_up(n); call(n, 'setup', {'action': 'unlock', 'vault_password': PASS})
        step('restarted with both IPF relays blocked', [wnd_args(n) for n in NODES])
        call('a', 'send', group_a, {'text': 'with IPF gone a 884', 'request_id': secrets.token_hex(16)})
        until('b reads with IPF gone', lambda: 'with IPF gone a 884' in texts('b', group_b), 180)
        call('b', 'send', group_b, {'text': 'with IPF gone b 884', 'request_id': secrets.token_hex(16)})
        until('a reads with IPF gone', lambda: 'with IPF gone b 884' in texts('a', group_a), 180)
        step('existing chat over the second operator', texts('a', group_a))
        print('PASS', flush=True)
    finally:
        if os.environ.get('KEEP') != '1':
            for n in NODES: sh('docker', 'rm', '-f', f'canary-{n}-{TAG}', check=False); sh('docker', 'volume', 'rm', '-f', f'canary-{n}-{TAG}', check=False)


if __name__ == '__main__':
    sys.exit(existing_chat() if '--existing-chat' in sys.argv else main())
