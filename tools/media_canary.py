#!/usr/bin/env python3
"""Issue 886: two-account Wizard-chat media canary. Photos and voice notes go to the media server, nowhere else.

Starts two Messenger containers (tools/relay_canary.py helpers) with MESSENGER_MEDIA_SERVERS=MEDIA, makes a chat,
then: the new chat's group record names MEDIA (not MDK's public defaults); a sends a photo and a voice note; every
locator wnd published points at MEDIA; the blob there is ciphertext (not the photo's bytes or hash); b downloads,
decrypts and gets the same bytes. With OTHER set, also Use/Reset of the owner's own server on a. With EXPIRE=<seconds>
(the server's blob lifetime in a test deployment), a photo b opens only after it expired says "No longer available".
Run: MEDIA=https://blossom.example python3 tools/media_canary.py   (TAG/PORT/IMAGE as in relay_canary.py)
"""
import base64, hashlib, json, os, secrets, sys, time, urllib.request
os.environ.setdefault('TAG', '886'); os.environ.setdefault('PORT', '18886'); os.environ.setdefault('IMAGE', 'wizard-messenger:i886')
os.environ.setdefault('BLOCK', '')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import relay_canary as rc  # noqa: E402

MEDIA = os.environ.get('MEDIA', 'https://blossom.aiwizards.com').rstrip('/')
OTHER = os.environ.get('OTHER', '')
EXPIRE = int(os.environ.get('EXPIRE', '0') or 0)
PUBLIC = ('blossom.divine.video', 'blossom.ditto.pub', 'cdn.hzrd149.com')
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==') + secrets.token_bytes(64)
OGG = (b'OggS\x00\x02' + bytes(20) + b'OpusHead\x01\x01' + (312).to_bytes(2, 'little') + bytes(10)
       + b'OggS\x00\x04' + (2000 * 48 + 312).to_bytes(8, 'little') + bytes(12) + secrets.token_bytes(64))


def start(name, port):
    rc.sh('docker', 'run', '-d', '--name', f'canary-{name}-{rc.TAG}', '--init', '--read-only', '--cap-drop', 'ALL', '--user', '1000:1000',
          '--tmpfs', '/tmp:rw,size=64m,uid=1000,gid=1000', '--tmpfs', '/run/messenger:rw,size=64m,mode=0700,uid=1000,gid=1000',
          '-v', f'canary-{name}-{rc.TAG}:/data', '-p', f'127.0.0.1:{port}:8765', '-e', f'MESSENGER_MEDIA_SERVERS={MEDIA}',
          '-v', f'{rc.ROOT / "tools"}:/canary:ro', '--entrypoint', 'dbus-run-session', rc.IMAGE, '--', 'python3', '/canary/relay_canary_driver.py')


def clean():
    for n in rc.NODES:
        rc.sh('docker', 'rm', '-f', f'canary-{n}-{rc.TAG}', check=False); rc.sh('docker', 'volume', 'rm', '-f', f'canary-{n}-{rc.TAG}', check=False)


def main():
    step, call, until = rc.step, rc.call, rc.until
    clean()
    try:
        for n, p in rc.NODES.items(): start(n, p)
        for n in rc.NODES: rc.wait_up(n)
        ids = {}
        for n in rc.NODES:
            call(n, 'setup', {'action': 'create', 'vault_password': rc.PASS, 'display_name': f'Media {n.upper()} 886'})
            ids[n] = call(n, 'identity')['identity']
        step('media server (a)', call('a', 'media_settings'))
        until('b key package', lambda: call('a', 'create_dm', {'pubkey': ids['b']['npub']}), 150)
        group_a = call('a', 'dms')['dms'][0]['group_id']
        record = (call('a', 'raw_group', group_a) or {}).get('encrypted_media') or {}
        step('new chat media record (a)', record)
        endpoints = [(e.get('base_url') or '').rstrip('/') for e in record.get('default_blob_endpoints', [])]
        assert endpoints == [MEDIA], f'group record names {endpoints}'
        group_b = until('b sees the invitation', lambda: (call('b', 'invites') or {}).get('invites') or None, 150)[0]['group_id']
        call('b', 'invite_action', group_b, 'accept')
        call('a', 'send', group_a, {'text': 'hello 886', 'request_id': secrets.token_hex(16)})
        until('b reads the text', lambda: 'hello 886' in rc.texts('b', group_b), 150)
        sent = {}
        for name, data in (('photo.png', PNG), ('voice.ogg', OGG)):
            path = call('a', 'put_file', name, base64.b64encode(data).decode())
            receipt = call('a', 'send_media', group_a, {'paths': [path], 'request_id': secrets.token_hex(16)}, timeout=320)
            sent[name] = receipt['attachments'][0]['sha256']
            step(f'a sent {name}', receipt['attachments'])
        raw = call('a', 'raw_media', group_a)
        locs = sorted({s for s in json.dumps(raw).split('"') if s.startswith('http')})
        step('locators wnd published', locs)
        assert locs and all(loc.startswith(MEDIA + '/') for loc in locs), 'every upload went to the media server'
        assert not any(h in loc for loc in locs for h in PUBLIC), 'no public default'
        blob = urllib.request.urlopen(urllib.request.Request(locs[0], headers={'User-Agent': 'canary'}), timeout=30).read()
        assert hashlib.sha256(blob).hexdigest() not in sent.values() and PNG[:8] not in blob and b'OggS' not in blob[:8], 'stored blob is ciphertext'
        step('blob on the server', {'url': locs[0], 'bytes': len(blob), 'starts_like_png_or_ogg': blob[:4] in (PNG[:4], b'OggS')})
        for name, data in (('photo.png', PNG), ('voice.ogg', OGG)):
            until(f'b has {name}', lambda: any(a.get('sha256') == sent[name] for m in call('b', 'messages', group_b, 50)['messages']
                                                for a in m.get('attachments') or []), 150)
            out = f'/tmp/got-{name}'
            call('b', 'media_download', group_b, sent[name], out, timeout=320)
            got = rc.sh('docker', 'exec', f'canary-b-{rc.TAG}', 'sha256sum', out).split()[0]
            assert got == hashlib.sha256(data).hexdigest(), f'{name} decrypted to the same bytes'
            step(f'b decrypted {name}', got)
        if EXPIRE:
            # Server run with a short blob lifetime (zapstore-pilot MEDIA_LIFETIME_SECONDS=EXPIRE): a photo b never
            # opened in time comes back as "No longer available", not an error or a spinner.
            path = call('a', 'put_file', 'late.png', base64.b64encode(PNG + b'late').decode())
            late = call('a', 'send_media', group_a, {'paths': [path], 'request_id': secrets.token_hex(16)}, timeout=320)['attachments'][0]['sha256']
            until('b has late.png', lambda: any(a.get('sha256') == late for m in call('b', 'messages', group_b, 50)['messages']
                                                for a in m.get('attachments') or []), 150)
            time.sleep(EXPIRE + 5)
            try:
                call('b', 'media_download', group_b, late, '/tmp/got-late.png', timeout=320)
                raise AssertionError('an expired blob still downloaded')
            except RuntimeError as error:
                assert 'media_expired' in str(error) and 'No longer available' in str(error), str(error)
                step('b opens late.png after the server deleted it', str(error))
        if OTHER:
            step('a set its own server', call('a', 'change_media_server', 'set', OTHER, timeout=60))
            step('a reset', call('a', 'change_media_server', 'reset'))
        print('PASS', flush=True)
    finally:
        if os.environ.get('KEEP') != '1': clean()


if __name__ == '__main__':
    sys.exit(main())
