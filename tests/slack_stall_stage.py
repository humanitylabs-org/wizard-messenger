"""Usage: RIG_ROOT=<rig root> AGENT_STAGE_DIR=<dir> python tests/slack_stall_stage.py <port>  (issue 562)

Messenger on top of tests/slack_rig/rig.py: the real ViewServer + the real ConnectorInbox on the rig's data folder
(made by Messenger's own unified_setup + connector_setup), reading the rig's real Synapse and asking the rig's real
mautrix-slack bridge for its state, as Messenger does on a box. Nothing is faked on Messenger's side; only Slack itself is
the rig's stand-in. Writes <dir>/state.json (port, origin, owner cookie).
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.environ.get('REPO_DIR') or os.path.dirname(HERE))  # REPO_DIR: run another checkout's Messenger
sys.path[:0] = [ROOT, os.path.join(ROOT, 'tests'), HERE]
OUT = os.environ.get('AGENT_STAGE_DIR') or tempfile.mkdtemp(prefix='slack-stall-stage-')
os.makedirs(OUT, exist_ok=True)
os.environ['MESSENGER_COOKIE_SECURE'] = '0'
data = Path(os.environ['RIG_ROOT']).resolve()
rig = json.loads(subprocess.check_output([sys.executable, os.path.join(HERE, 'slack_rig', 'rig.py'), 'info', str(data)]))
os.environ['MATRIX_URL'] = rig['matrix']

import test_web as fx  # noqa: E402
from web import ViewServer  # noqa: E402
from connector_web import ConnectorViewHandler  # noqa: E402
from connector_inbox import ConnectorInbox  # noqa: E402

conf_path = data / 'unified' / 'connectors.json'
conf = json.loads(conf_path.read_text())
conf['slack']['url'] = rig['slack']  # on a box: http://slack:29335 on the app's own network
conf_path.write_text(json.dumps(conf))

engine = fx.FakeEngine(); engine.ready = True; engine.data = str(data)
engine.dms = lambda: {'dms': []}; engine.invites = lambda: {'invites': []}; engine.messages = lambda *a, **k: {'messages': []}
port = int(sys.argv[1]) if len(sys.argv) > 1 else 18562
origin = 'http://127.0.0.1:%d' % port
server = ViewServer(('127.0.0.1', port), engine, fx.TOKEN, [origin])
server.RequestHandlerClass = ConnectorViewHandler
from unified import http  # noqa: E402


def sender(network, base, path, method, body, token, timeout):
    """The box's owner sender (isolated_sender) as far as Matrix goes: the owner's own writes (joins, sends)."""
    return http(base, path, method, body, token, timeout)


inbox = ConnectorInbox(str(data), engine, sender=sender)
inbox.store.put('matrix_token', rig['owner_token'])
inbox.history_sync = True
server.unified = inbox
inbox.start()
token, session = server.auth.create()
open(os.path.join(OUT, 'state.json'), 'w').write(json.dumps({'port': port, 'origin': origin, 'cookie': token, 'data': str(data)}))
print('ready', flush=True)
server.serve_forever()
