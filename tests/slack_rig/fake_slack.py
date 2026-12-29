"""A stand-in Slack (web API + RTM websocket) for the issue 562 rig (tests/slack_rig/rig.py). Never talks to the real Slack.

Port 443 (TLS, names slack.com / *.slack.com): the API the bridge calls and the RTM websocket.
Port 8562 (plain http): controls for the rig:
  POST /ctl/send {"text": ..., "thread_ts"?: ..., "picture"?: true}   Bob sends James a DM (pushed live over every open
       websocket); with a picture it carries a PNG file (issue 967)
  POST /ctl/fail {"method": "client.userBoot", "count": N, "mode": "ratelimited"|"500"|"reset"|"timeout"|"odd"}
       (reset: the connection drops with no answer; odd: Slack answers an error code the bridge doesn't know)
  POST /ctl/drop {"refuse": seconds, "silent": bool}  cut every websocket (no close frame) and refuse new ones a while
  POST /ctl/mute {"on": bool}  keep sockets open but stop pushing messages (no pongs either)
  GET  /ctl/log    every API call so far
"""
import asyncio
import json
import ssl
import struct
import time
import zlib

from aiohttp import web, WSMsgType

TEAM, ME, BOB, DM = 'T0562TEAM', 'U0562JAMES', 'U0562BOB', 'D0562DM'
state = {'messages': [], 'sockets': set(), 'fail': {}, 'refuse_until': 0, 'mute': False, 'log': [], 'ts': 0}


def png(shade, side=64):
    """A plain grey PNG: Bob's profile picture and the pictures he sends."""
    chunk = lambda kind, data: struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    rows = b''.join(b'\0' + bytes([shade]) * side for _ in range(side))
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', side, side, 8, 0, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b'')


async def picture(request):
    return web.Response(body=png(int(request.match_info['shade']) % 256), content_type='image/png')


def now_ts():
    t = max(time.time(), state['ts'] + 0.0001)
    state['ts'] = t
    return '%.6f' % t


def user(uid):
    name = {'U0562JAMES': 'James', 'U0562BOB': 'Bob'}[uid]
    return {'id': uid, 'team_id': TEAM, 'name': name.lower(), 'real_name': name, 'deleted': False, 'is_bot': False,
            'profile': {'display_name': name, 'real_name': name, 'email': name.lower() + '@example.invalid', 'team': TEAM,
                        'avatar_hash': 'g' + uid.lower(), 'image_192': 'https://files.slack.com/pic/90', 'image_512': 'https://files.slack.com/pic/90',
                        'image_original': 'https://files.slack.com/pic/90'}, 'tz': 'Asia/Bangkok'}


def team():
    return {'id': TEAM, 'name': 'Wizard 562', 'domain': 'wizard562', 'url': 'https://wizard562.slack.com/', 'icon': {}}


def channel():
    return {'id': DM, 'is_im': True, 'user': BOB, 'created': 1764000000, 'is_open': True, 'is_member': True,
            'latest': latest(), 'last_read': '0000000000.000000',
            'context_team_id': TEAM, 'is_org_shared': False}


def latest():
    top = [m for m in state['messages'] if 'thread_ts' not in m or m['thread_ts'] == m['ts']]
    return top[-1]['ts'] if top else '0000000000.000000'


async def api(request):
    method = request.match_info['method']
    form = dict(await request.post()) if request.can_read_body else {}
    form.update(request.query)
    state['log'].append({'t': round(time.time(), 3), 'method': method})
    fail = state['fail'].get(method)
    if fail and fail['count'] > 0:
        fail['count'] -= 1
        mode = fail['mode']
        if mode == 'ratelimited':
            return web.json_response({'ok': False, 'error': 'ratelimited'}, status=429, headers={'Retry-After': '1'})
        if mode == '500':
            return web.Response(status=503, text='Service Unavailable')
        if mode == 'timeout':
            await asyncio.sleep(120)
        if mode == 'reset':
            request.transport.abort()
            return web.Response(status=500)
        if mode == 'odd':
            return web.json_response({'ok': False, 'error': 'team_migration_in_progress'})
    ok = {'ok': True}
    if method in ('client.userBoot',):
        return web.json_response({**ok, 'self': user(ME), 'team': team(), 'ims': [channel()], 'channels': [],
                                  'is_open': [DM], 'starred': [], 'workspaces': [team()], 'prefs': {}})
    if method == 'auth.test':
        return web.json_response({**ok, 'url': 'https://wizard562.slack.com/', 'team': 'Wizard 562', 'user': 'james',
                                  'team_id': TEAM, 'user_id': ME})
    if method == 'client.counts':
        return web.json_response({**ok, 'channels': [], 'mpims': [],
                                  'ims': [{'id': DM, 'latest': latest(), 'last_read': '0000000000.000000',
                                           'updated': latest(), 'has_unreads': True}]})
    if method == 'users.info':
        return web.json_response({**ok, 'user': user(form.get('user', BOB))})
    if method in ('users.list', 'users.getPresence'):
        return web.json_response({**ok, 'members': [user(ME), user(BOB)], 'presence': 'active'})
    if method == 'team.info':
        return web.json_response({**ok, 'team': team()})
    if method == 'conversations.info':
        return web.json_response({**ok, 'channel': channel()})
    if method in ('conversations.list', 'users.conversations'):
        return web.json_response({**ok, 'channels': [channel()], 'response_metadata': {'next_cursor': ''}})
    if method == 'conversations.members':
        return web.json_response({**ok, 'members': [ME, BOB], 'response_metadata': {'next_cursor': ''}})
    if method in ('conversations.history', 'conversations.replies'):
        oldest = form.get('oldest') or '0'
        newest = form.get('latest') or '9999999999.999999'
        limit = int(form.get('limit') or 100)
        if method == 'conversations.replies':
            root = form.get('ts')
            msgs = [m for m in state['messages'] if m.get('thread_ts') == root or m['ts'] == root]
        else:
            msgs = [m for m in state['messages'] if 'thread_ts' not in m or m['thread_ts'] == m['ts']]
        msgs = [m for m in msgs if oldest < m['ts'] < newest]
        msgs = sorted(msgs, key=lambda m: m['ts'], reverse=method == 'conversations.history')[:limit]
        return web.json_response({**ok, 'messages': msgs, 'has_more': False, 'response_metadata': {'next_cursor': ''}})
    if method == 'emoji.list':
        return web.json_response({**ok, 'emoji': {}})
    if method == 'chat.postMessage':
        ts = now_ts()
        msg = {'type': 'message', 'user': ME, 'text': form.get('text', ''), 'ts': ts, 'team': TEAM}
        state['messages'].append(msg)
        return web.json_response({**ok, 'channel': DM, 'ts': ts, 'message': msg})
    return web.json_response(ok)


async def websocket(request):
    if time.time() < state['refuse_until']:
        return web.Response(status=503)
    ws = web.WebSocketResponse(heartbeat=None)
    await ws.prepare(request)
    state['sockets'].add(ws)
    state['log'].append({'t': round(time.time(), 3), 'method': 'websocket', 'query': sorted(request.query)})
    await ws.send_json({'type': 'hello'})
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            data = json.loads(msg.data)
            if data.get('type') == 'ping' and not state['mute']:
                await ws.send_json({'type': 'pong', 'reply_to': data.get('id'), 'time': data.get('time')})
    finally:
        state['sockets'].discard(ws)
    return ws


async def edge(request):
    """edgeapi.slack.com/cache/<team>/users/info: the bridge's user lookup (names for Bob and James)."""
    try:
        body = await request.json()
    except ValueError:
        body = {}
    state['log'].append({'t': round(time.time(), 3), 'method': 'edge ' + request.match_info['path']})
    if request.match_info['path'] == 'users/info':
        ids = list(body.get('updated_ids') or {}) or [BOB, ME]
        return web.json_response({'ok': True, 'results': [user(i) for i in ids if i in (BOB, ME)], 'failed_ids': []})
    return web.json_response({'ok': True, 'results': []})


async def other(request):
    state['log'].append({'t': round(time.time(), 3), 'method': 'unknown ' + request.path})
    return web.Response(status=404)


async def ctl_send(request):
    body = await request.json()
    ts = now_ts()
    msg = {'type': 'message', 'user': BOB, 'text': body['text'], 'ts': ts, 'team': TEAM}
    if body.get('picture'):
        shade = len(state['messages']) % 200
        url = 'https://files.slack.com/pic/%d' % shade
        msg['subtype'] = 'file_share'
        msg['files'] = [{'id': 'F0562%03d' % shade, 'name': 'pic.png', 'title': 'pic.png', 'mimetype': 'image/png', 'filetype': 'png',
                         'user': BOB, 'size': len(png(shade)), 'mode': 'hosted', 'url_private': url, 'url_private_download': url,
                         'original_w': 64, 'original_h': 64}]
    if body.get('thread_ts'):
        msg['thread_ts'] = body['thread_ts']
    state['messages'].append(msg)
    pushed = 0
    if not state['mute']:
        for ws in list(state['sockets']):
            try:
                await ws.send_json({**msg, 'channel': DM, 'channel_type': 'im', 'event_ts': ts})
                pushed += 1
            except Exception:
                pass
    return web.json_response({'ts': ts, 'pushed_to_sockets': pushed})


async def ctl_fail(request):
    body = await request.json()
    state['fail'][body['method']] = {'count': int(body.get('count', 1)), 'mode': body.get('mode', 'ratelimited')}
    return web.json_response(state['fail'])


async def ctl_drop(request):
    body = await request.json() if request.can_read_body else {}
    state['refuse_until'] = time.time() + float(body.get('refuse', 0))
    n = 0
    for ws in list(state['sockets']):
        # Cut the TCP connection without a close frame, like a network blip or a NAT timeout.
        try:
            ws._req.transport.abort()
        except Exception:
            pass
        n += 1
    state['sockets'].clear()
    return web.json_response({'dropped': n})


async def ctl_mute(request):
    body = await request.json()
    state['mute'] = bool(body.get('on'))
    return web.json_response({'mute': state['mute']})


async def ctl_log(request):
    return web.json_response({'log': state['log'], 'sockets': len(state['sockets']), 'messages': state['messages']})


def main():
    slack = web.Application()
    slack.router.add_route('*', '/api/{method}', api)
    slack.router.add_get('/', websocket)
    slack.router.add_get('/pic/{shade:[0-9]+}', picture)
    slack.router.add_post('/cache/{team}/{path:.*}', edge)
    slack.router.add_route('*', '/{tail:.*}', other)
    ctl = web.Application()
    ctl.router.add_post('/ctl/send', ctl_send)
    ctl.router.add_post('/ctl/fail', ctl_fail)
    ctl.router.add_post('/ctl/drop', ctl_drop)
    ctl.router.add_post('/ctl/mute', ctl_mute)
    ctl.router.add_get('/ctl/log', ctl_log)
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain('/tls/slack.pem', '/tls/slack.key')

    async def run():
        r1, r2 = web.AppRunner(slack), web.AppRunner(ctl)
        await r1.setup()
        await r2.setup()
        await web.TCPSite(r1, '0.0.0.0', 443, ssl_context=ctx).start()
        await web.TCPSite(r2, '0.0.0.0', 8562).start()
        await asyncio.Event().wait()
    asyncio.run(run())


if __name__ == '__main__':
    main()
