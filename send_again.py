"""wizard-os issue 1930: a message the bridge refused only because the account is reconnecting is sent by itself later.

After a restart a bridge takes a moment (or, with the network slow to answer, an hour) to get the account back. A message
sent meanwhile is refused with bridgev2's ErrNotLoggedIn ("You're not logged in (receiver login is not logged in)"), the
same words it uses for an account the network signed out. The bridge's /whoami tells the two apart:
- the chat's login is coming back: the bubble says the network is reconnecting, and the message is sent again (the same
  way as its Retry) as soon as that login is CONNECTED;
- the network ended that login: the bubble says the account is signed out, and nothing is sent.
A message still waiting after WINDOW stays not delivered with its Retry, so nothing goes out long after it was meant.
What waits is kept in the store, so a restart of Messages carries on.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time

import signed_out_login
from engine import EngineError

KV = 'send_again'
POLL = 5  # seconds between two looks at the bridge while a message waits
WINDOW = 6 * 3600  # seconds after which a waiting message is left to the owner
TRIES = 5  # a bridge that says CONNECTED and still refuses is not asked for ever
UNSEEN = 60  # the bridge can answer before the sent message is stored
NOT_YET = re.compile(r'not logged in \((?:receiver login is not logged in|no logins found that are in portal|no usable logins found)\)', re.I)


def words(label):
    return '%s is reconnecting. This sends by itself once it is back' % label


def too_late(label):
    return '%s did not reconnect in time' % label


class SendAgain:
    def __init__(self, inbox):
        self.inbox = inbox
        self.lock = threading.Lock()
        self.worker = None
        # event id -> {'at': when it was first sent (s), 'tries': times sent again}
        self.waiting = json.loads(inbox.store.get(KV) or '{}')
        self.resent = {}  # the same, for a message just sent again whose answer is not in yet

    def waits(self, identity, content):
        """Is this refusal (com.beeper.message_send_status) about an account that is only reconnecting?"""
        said = content.get('message')
        return isinstance(said, str) and bool(NOT_YET.search(said)) \
            and signed_out_login.check(self.inbox, identity, ask=False) is None

    def hold(self, event_id):
        with self.lock:
            if event_id not in self.waiting:
                self.waiting[event_id] = self.resent.pop(event_id, None) or {'at': time.time(), 'tries': 0}
                self.save()
        self.start()

    def start(self):
        """Look after what waits; also called when Messages starts."""
        with self.lock:
            if self.waiting and self.worker is None:
                self.worker = threading.Thread(target=self.run, name='send-again', daemon=True)
                self.worker.start()

    def run(self):
        while not self.inbox.stop.wait(POLL):
            try:
                self.look()
            except Exception as error:  # the next look tries again
                print('messenger: waiting messages not looked at: %s' % type(error).__name__, flush=True)
            with self.lock:
                if not self.waiting:
                    self.worker = None
                    return

    def save(self):
        self.inbox.store.put(KV, json.dumps(self.waiting) if self.waiting else '')

    def drop(self, event_id):
        with self.lock:
            entry = self.waiting.pop(event_id, None)
            self.save()
        return entry

    def look(self):
        """One pass over the waiting messages, oldest first."""
        from unified import net_label
        with self.lock:
            waiting = sorted(self.waiting.items(), key=lambda item: item[1]['at'])
        answers = {}
        for event_id, entry in waiting:
            try:
                message = self.inbox.store.message(event_id)
            except EngineError:  # sent again or deleted by the owner, or not stored yet
                if time.time() - entry['at'] > UNSEEN:
                    self.drop(event_id)
                continue
            if message['deleted'] or not message['failed']:
                self.drop(event_id)
                continue
            network, label = message['network'], net_label(message['network'])
            if network not in answers:
                answers[network] = self.logins(network)
            state = self.state(message, answers[network])
            sent = min(entry['at'], message['timestamp'] / 1000) if not entry['tries'] else entry['at']
            if state == 'signed_out':
                self.give_up(message, signed_out_login.words(label))
            elif time.time() - sent > WINDOW:
                self.give_up(message, too_late(label))
            elif state == 'connected' and entry['tries'] >= TRIES:
                self.give_up(message, label + ' did not accept it')
            elif state == 'connected':
                try:
                    self.send(event_id, entry)
                except EngineError as error:  # the next look asks again; the others are not held up
                    print('messenger: waiting message not sent yet: %s' % error.code, flush=True)

    def give_up(self, message, reason):
        self.drop(message['id'])
        self.inbox.store.send_answer(message['identity_id'], message['id'], False, reason)

    def send(self, event_id, entry):
        # One transaction per refused message: when the answer to this send is lost, asking again posts nothing twice.
        txn = 'again.' + hashlib.sha256(event_id.encode()).hexdigest()[:32]
        event = self.inbox.retry_send(event_id, txn)['event_id']
        again = {'at': entry['at'], 'tries': entry['tries'] + 1}
        with self.lock:
            self.waiting.pop(event_id, None)
            if event in self.waiting:  # refused again before this line
                self.waiting[event] = again
            else:
                self.resent = {event: again, **dict(list(self.resent.items())[:99])}
            self.save()

    def logins(self, network):
        """The bridge's logins, or None while it does not answer."""
        try:
            return self.inbox.connectors.request(network, '/whoami', timeout=5).get('logins') or []
        except EngineError:
            return None

    def state(self, message, logins):
        """'connected', 'signed_out' or 'waiting' for the login this message's chat belongs to (a chat without its own
        login: any of the network's)."""
        if logins is None:
            return 'waiting'
        receiver = signed_out_login.room_meta(self.inbox, message['address']).get('receiver')
        states = [signed_out_login.login_state(l) for l in logins if not receiver or str(l.get('id')) == receiver]
        if 'CONNECTED' in states:
            return 'connected'
        return 'signed_out' if all(s in signed_out_login.SIGN_IN_STATES for s in states) else 'waiting'
