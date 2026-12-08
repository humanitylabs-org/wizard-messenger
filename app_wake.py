"""Messenger's door to the box's wake (wizard-os issue 634, spec/APP_WAKE.md, wizard.app-wake/1).

The Agent Service answers GET /wizard/v1/agent-events with the agents Messenger may wake, and a POST there starts one
hidden turn for one agent with an event named `messenger.<event>`. Messenger calls it with its own Agent Service app
token (MESSENGER_AGENT_INBOX_TOKEN or the file in MESSENGER_AGENT_INBOX_TOKEN_FILE). No token, the box's wake off
(404) or no answer: nothing is woken, and the agent finds the work on its next look.

Used by Draft a reply (issue 566): the owner asks for one draft in a chat and every Wizard agent he gives Draft-only
or higher is woken with event `draft_request`. The Agent chat that used to carry this wake is gone (issue 571).

Issue 706: the Wizard app key is the box's own agent reached through the Wizard gateway without a per-agent header, so
when the owner gives it Draft-only the main agent is woken too (it used to wake nobody, silently). Every owner tap
logs one line saying who was woken or why nobody was.
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = 'http://wizard-agent-service:8787'
PATH = '/wizard/v1/agent-events'
TIMEOUT = 6
PROBE_EVERY = 180    # seconds between probes; a refused wake probes again at the next one
LEVELS = ('draft_only', 'draft_and_send')
MAIN = 'hermes'      # the Agent Service's main agent id (wizard-agent-service MAIN_AGENT_ID)
APP_KEY = 'app-key'  # wake_levels' row for the Wizard app key: the box's own agent through the gateway (issue 706)
RETRY_AFTER = 5      # seconds before the one retry of a wake that got no answer


def token():
    value = os.environ.get('MESSENGER_AGENT_INBOX_TOKEN', '').strip()
    if value:
        return value
    path = os.environ.get('MESSENGER_AGENT_INBOX_TOKEN_FILE', '').strip()
    if path:
        try:
            return Path(path).read_text().strip()
        except OSError:
            return ''
    return ''


def http_call(base, bearer, method, path, body=None):
    """(status, json or None). status 0 = no answer."""
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(base.rstrip('/') + path, data=data, method=method, headers={
        'Authorization': 'Bearer ' + bearer, 'Accept': 'application/json',
        **({'Content-Type': 'application/json'} if data is not None else {})})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            status, raw = response.status, response.read(1024 * 1024)
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read(64 * 1024) if e.fp else b''
    except (OSError, ValueError):
        return 0, None
    try:
        return status, json.loads(raw or b'null')
    except ValueError:
        return status, None


class BoxWake:
    """One per UnifiedInbox (`unified.app_wake`). `call(method, path, body)` -> (status, json) is swappable for tests."""

    def __init__(self, call=None, now=time.monotonic):
        self.call, self.now = call, now
        self.lock, self.at, self.agents = threading.Lock(), None, None

    def _call(self, method, path, body=None):
        if self.call is not None:
            return self.call(method, path, body)
        bearer = token()
        if not bearer:
            return 0, None
        return http_call(os.environ.get('MESSENGER_AGENT_SERVICE', '').strip() or BASE, bearer, method, path, body)

    def possible(self):
        """Cheap: could the box wake anyone at all (a test call, or Messenger holds its app token)?"""
        return self.call is not None or bool(token())

    def wakeable(self, fresh=False):
        """The Agent Service agent ids the box lets Messenger wake, or None when the box offers no wake."""
        with self.lock:
            if not fresh and self.at is not None and self.now() - self.at < PROBE_EVERY:
                return self.agents
        status, body = self._call('GET', PATH)
        agents = None
        if status == 200 and isinstance(body, dict) and body.get('on') is True and isinstance(body.get('agents'), list):
            agents = {a for a in body['agents'] if isinstance(a, str)}
        with self.lock:
            self.at, self.agents = self.now(), agents
        return agents

    def wake(self, agent, event, data):
        """True when the box took the wake (a new turn, or merged into the one it just started)."""
        return self.attempt(agent, event, data)[0]

    def attempt(self, agent, event, data):
        """(woken, status) for one wake: status 0 = no answer."""
        status, body = self._call('POST', PATH, {'event': event, 'agent': agent, 'data': data})
        if status in (200, 202) and isinstance(body, dict) and body.get('woken') is True:
            return True, status
        if status in (0, 403, 404):
            with self.lock:
                self.at = None   # switched off, grant taken away or no answer: ask again next time
        return False, status


def box(unified):
    found = unified.__dict__.get('app_wake')
    if found is None:
        found = unified.__dict__.setdefault('app_wake', BoxWake())
    return found


def box_agent(ident):
    """Messenger's id for a Wizard agent ('wizard-<id>') -> the Agent Service agent id; the Wizard app key -> the main
    agent (issue 706); else None (agent keys belong to agents outside the box)."""
    if ident == APP_KEY:
        return MAIN
    return ident[len('wizard-'):] if isinstance(ident, str) and ident.startswith('wizard-') else None


def targets(levels):
    """The Agent Service agents the owner's current levels ask to wake, in order, once each."""
    out = []
    for ident, level in (levels or {}).items():
        agent = box_agent(ident) if level in LEVELS else None
        if agent and agent not in out:
            out.append(agent)
    return out


def wake_now(unified, event, data, sleep=time.sleep):
    """Wake every Wizard agent the owner gives Draft-only or higher that the box lets Messenger wake. Returns
    (how many the box took, why: 'woken', 'no_token', 'no_draft_agent', 'box_wake_off', 'not_granted', 'refused',
    'no_answer')."""
    found = box(unified)
    if not found.possible():
        return 0, 'no_token'
    levels_fn = getattr(unified, 'wake_levels', None)
    levels = levels_fn() if callable(levels_fn) else None
    wanted = targets(levels if isinstance(levels, dict) else None)
    if not wanted:
        return 0, 'no_draft_agent'
    allowed = found.wakeable()
    if allowed is None or not set(wanted) & allowed:
        allowed = found.wakeable(fresh=True)   # an owner's tap: don't trust a cached "nobody" from minutes ago
    if allowed is None:
        return 0, 'box_wake_off'
    wanted = [agent for agent in wanted if agent in allowed]
    if not wanted:
        return 0, 'not_granted'
    woken, statuses = 0, []
    for agent in wanted:
        ok, status = found.attempt(agent, event, data)
        if not ok and (status == 0 or status >= 500):
            sleep(RETRY_AFTER)                   # no answer or a failed start: try once more
            ok, status = found.attempt(agent, event, data)
        woken += ok
        statuses.append(status)
    if woken:
        return woken, 'woken'
    return 0, 'no_answer' if all(s == 0 for s in statuses) else 'refused'


def wake(unified, event, data):
    """Best effort, in the background: a wake never slows or fails the owner's tap. Logs one line either way."""
    def run():
        try:
            woken, why = wake_now(unified, event, data)
        except Exception as e:
            woken, why = 0, 'error %s' % type(e).__name__
        print('messenger: app wake %s: %s' % (event, 'woke %d agent(s)' % woken if woken else 'nobody woken (%s)' % why),
              flush=True)
    threading.Thread(target=run, name='app-wake', daemon=True).start()
