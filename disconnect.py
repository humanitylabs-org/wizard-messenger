"""Disconnect does what its question says, for every network (issue 967): the network's chats leave Messages and the copies
on the Wizard are removed. Nothing changes on the network itself.

A bridge that signs out only leaves its rooms (at best); Synapse keeps every message and file. So after the sign-out:
  1. the chats leave the list at once (PeopleStore), and sync brings none of them back;
  2. the bridge starts over with an empty database (plumbing/bridge_start.sh), or it would keep pointing at rooms that are
     gone and a new sign-in would show no chats;
  3. once the old bridge has stopped (until then it may still be making rooms), in the background, the rooms this bridge ever made and the files it uploaded are deleted from Synapse with its admin
     API, with Messenger's cached copies of them. A picture that was forwarded into another network's chat stays there.
The work left is kept in the store, so a restart in the middle carries on. A new sign-in waits until 2 is done and the old
rooms are listed, so nothing of the new sign-in is ever touched.
"""
import hashlib
import json
import threading
import time
from urllib.parse import quote, urlencode

import synapse_postgres
from connectors import MATRIX_NETWORKS, PROVIDERS, SERVER
from engine import EngineError
from unified import PDF_PREVIEW_SIDE, PHOTO_THUMB_SIDE, PHOTO_VIEW_SIDE, fail, http

MARKER = 'disconnected'  # plumbing/bridge_start.sh waits for it
BRIDGE_WAIT = 25  # seconds Disconnect waits for the bridge to be back, so Accounts can offer Connect again
RETRY = 20
STOPPING = 0.5  # seconds between looks while the old bridge stops
ADMIN = '/_synapse/admin'


def bridge_user(network, user):
    """Is this Matrix user the network's bridge bot or one of its contacts?"""
    return isinstance(user, str) and (user == '@%sbot:%s' % (network, SERVER)
                                      or user.startswith('@%s_' % network) and user.endswith(':' + SERVER))


def cache_names(mxc):
    """Every name one file can have in Messenger's media cache: as fetched, and the copies made from those."""
    digest = lambda text: hashlib.sha256(text.encode()).hexdigest()
    names = {digest(mxc + '|' + kind) for kind in ('full', 'thumb', 'thumb160', 'pdf-page1-%d' % PDF_PREVIEW_SIDE)}
    for _ in range(2):  # a view copy can be made from a JPEG made from the original
        names |= {digest(name + '|' + made) for name in names
                  for made in ('jpeg', 'thumb%d' % PHOTO_THUMB_SIDE, 'view%d' % PHOTO_VIEW_SIDE)}
    return names


class Disconnector:
    def __init__(self, inbox):
        self.inbox = inbox
        self.lock = threading.RLock()
        self.worker = None
        self.token = ''
        # network -> {'at': ms of the disconnect, 'rooms': [room ids left to delete] or None until the old bridge has
        # stopped and they are listed, 'before': ms of that listing (a file uploaded later is a new sign-in's)}
        self.jobs = {}
        for network in MATRIX_NETWORKS:
            saved = inbox.store.get('disconnect:' + network)
            if saved:
                self.jobs[network] = json.loads(saved)

    # ---------- what the rest of Messenger asks ----------
    def disconnect(self, network):
        result = self.inbox.connectors.request(network, '/logout/all', 'POST', {})
        self.save(network, {'at': int(time.time() * 1000), 'rooms': None})
        self.inbox.connectors.linked.keep(network, [])  # its restart is not an account reconnecting
        if (self.folder(network) / 'bridge_start.sh').is_file():
            (self.folder(network) / MARKER).touch(mode=0o600)
        self.forget(network, self.inbox.store.addresses(network))
        self.inbox.store.forget_translations()
        self.start()
        self.wait_for_bridge(network)
        return result

    def ready_for_sign_in(self, network):
        """Refuses a new sign-in while the old one's bridge data is still being cleared."""
        with self.lock:
            job = self.jobs.get(network)
        if job and job['rooms'] is None or self.bridge_stopping(network):
            fail('still_disconnecting', '%s is still being disconnected. Try again in a minute.' % PROVIDERS[network].label, 409)

    def covers(self, network, room):
        """Is this room on its way out? Its last events must not bring the chat back."""
        with self.lock:
            job = self.jobs.get(network)
            return bool(job) and (job['rooms'] is None or room in job['rooms'])

    def start(self):
        """Carry on with whatever is left; also called when Messenger starts."""
        with self.lock:
            if not self.jobs or self.worker is not None:
                return
            self.worker = threading.Thread(target=self.run, daemon=True, name='disconnect')
            self.worker.start()

    # ---------- the work ----------
    def folder(self, network):
        return self.inbox.root.parent / network

    def bridge_stopping(self, network):
        return (self.folder(network) / MARKER).exists()

    def save(self, network, job):
        with self.lock:
            self.jobs[network] = job
            self.inbox.store.put('disconnect:' + network, json.dumps(job))

    def left(self, job, network, rooms):
        """Keep only `rooms` to do; None: all done. False when a newer disconnect took over: that one lists again."""
        with self.lock:
            if self.jobs.get(network, {}).get('at') != job['at']:
                return False
            if rooms is None:
                del self.jobs[network]
                self.inbox.store.put('disconnect:' + network, '')
            else:
                job['rooms'] = rooms
                self.save(network, job)
            return True

    def wait_for_bridge(self, network):
        end = time.monotonic() + BRIDGE_WAIT
        while time.monotonic() < end:
            if not self.bridge_stopping(network):
                try:
                    self.inbox.connectors.request(network, '/whoami', timeout=5)
                    return
                except EngineError:
                    pass  # starting again
            time.sleep(0.5)

    def run(self):
        while not self.inbox.stop.is_set():
            with self.lock:
                networks = list(self.jobs)
                if not networks:
                    self.worker = None
                    return
            pause = 0
            for network in networks:
                try:
                    if self.jobs[network]['rooms'] is None and self.bridge_stopping(network):
                        pause = max(pause, STOPPING)
                        continue
                    self.clear(network)
                except Exception as error:  # Synapse is away or busy: the job stays and is tried again
                    pause = RETRY
                    print('messenger: %s copies not removed yet: %s' % (network, getattr(error, 'message', type(error).__name__)), flush=True)
            self.inbox.stop.wait(pause)

    def clear(self, network):
        with self.lock:
            job = dict(self.jobs[network])
        self.token = self.inbox.admin_token()
        if job['rooms'] is None:
            job['before'] = int(time.time() * 1000)
            self.inbox.peer_reads.forget(network)  # issue 997
            if not self.left(job, network, self.rooms(network)):
                return
        kept = self.inbox.store.media_in_use()
        for room in list(job['rooms']):
            for mxc in self.admin('/v1/room/%s/media' % quote(room, safe=''), gone={}).get('local') or []:
                self.delete_media(mxc, kept)
            self.delete_room(room)
            self.forget(network, [room])
            if not self.left(job, network, [r for r in job['rooms'] if r != room]):
                return
        for user in self.uploaders(network):
            for item in self.pages('/v1/users/%s/media' % quote(user, safe=''), 'media'):
                if item['created_ts'] <= job['before']:
                    self.delete_media('mxc://%s/%s' % (SERVER, item['media_id']), kept)
        self.inbox.forget_stickers(network)
        synapse_postgres.drop_backup(self.inbox.root.parent)  # it still holds the messages from before the move
        self.left(job, network, None)

    def forget(self, network, rooms):
        """Messenger's own rows, pictures and drafts of these chats."""
        people = self.inbox.store.forget_rooms(network, rooms)
        for room in rooms:
            self.inbox.rooms.pop(room, None)
        if people and callable(self.inbox.drafts_forget):
            self.inbox.drafts_forget(people)
        self.inbox.store.next_seq()
        self.inbox.notify()

    # ---------- Synapse ----------
    def admin(self, path, method='GET', body=None, gone=None):
        """One admin call. `gone`: the answer when Synapse no longer has the thing asked about."""
        try:
            return http(self.inbox.matrix, ADMIN + path, method, body, self.token, 60)
        except EngineError as error:
            if gone is not None and '(M_NOT_FOUND)' in error.message:
                return gone
            raise

    def pages(self, path, key, **query):
        """Every item of a paged admin list, read to the end before anything is deleted from it."""
        found, start = [], 0
        while start is not None:
            page = self.admin(path + '?' + urlencode({**query, 'from': start, 'limit': 500}))
            found += page.get(key) or []
            start = page.get('next_token', page.get('next_batch'))
        return found

    def rooms(self, network):
        """Every room this bridge made: chats, spaces, and rooms it left at an earlier disconnect."""
        return [r['room_id'] for r in self.pages('/v1/rooms', 'rooms') if bridge_user(network, r.get('creator'))]

    def uploaders(self, network):
        """The bridge bot and contacts with files in Synapse (profile pictures, received files)."""
        users = self.pages('/v1/statistics/users/media', 'users', search_term=network)
        return [u['user_id'] for u in users if bridge_user(network, u['user_id'])]

    def delete_media(self, mxc, kept):
        if mxc in kept:
            return
        server, media = mxc.removeprefix('mxc://').split('/', 1)
        self.admin('/v1/media/%s/%s' % (quote(server, safe=''), quote(media, safe='')), 'DELETE', gone={})
        cache = self.inbox.root / 'media-cache'
        for name in cache_names(mxc):
            for ending in ('', '.type', '.thumb', '.view'):
                (cache / (name + ending)).unlink(missing_ok=True)

    def delete_room(self, room):
        started = self.admin('/v2/rooms/' + quote(room, safe=''), 'DELETE', {'purge': True, 'force_purge': True}, gone={})
        while started.get('delete_id'):
            status = self.admin('/v2/rooms/delete_status/' + quote(started['delete_id'], safe=''), gone={'status': 'complete'})
            if status.get('status') == 'complete':
                return
            if status.get('status') == 'failed':
                fail('upstream_rejected', 'Synapse could not delete a room', 502)
            if self.inbox.stop.wait(0.2):
                fail('upstream_unavailable', 'Messages is stopping', 503)
