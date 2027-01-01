"""Stdlib-only FTS5 mirror for normalized stored messages, never a provider client.

Caller authenticates and derives account/thread scope; IDs are not authorization.
Text queries are literal AND words, not FTS syntax. Results are plain text.

Issue 979: a word finds every word that starts with it ("meet" finds "meetings"), ignoring case and accents. Thai,
Chinese, Japanese and other text written without spaces, and emoji, are found anywhere in a message. `extra` holds what
a message also says: its file name, its links' titles and addresses, a voice note's transcript.
"""
from __future__ import annotations
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
import unicodedata


def identifier(value):
    if not isinstance(value, str) or not value or len(value) > 512 or any(ord(c) < 32 for c in value):
        raise ValueError('invalid identifier')
    return value


# Scripts written without spaces between words: Thai, Lao, Tibetan, Myanmar, Khmer, kana, CJK.
NO_SPACES = ((0x0E00, 0x0FFF), (0x1000, 0x109F), (0x1780, 0x17FF), (0x3040, 0x30FF), (0x3400, 0x9FFF), (0xF900, 0xFAFF),
             (0xFF66, 0xFF9D), (0x20000, 0x3FFFF))
KINDS = ('media', 'file', 'voice', 'link')
MAX_TIME = 9223372036854775807


def query_terms(query):
    """[(word, anywhere)]: a word matches the start of a word, or anywhere in the text (no-space scripts, words the
    index would cut at a combining mark, emoji). static/unified.js searchTerms() is the same rule for highlights."""
    terms, word = [], ''
    for char in unicodedata.normalize('NFC', query) + ' ':
        kind = unicodedata.category(char)
        if kind[0] in 'LNM':
            word += char
            continue
        if word and not all(unicodedata.category(c)[0] == 'M' for c in word):  # an emoji's own variation mark is no word
            terms.append((word, any(unicodedata.category(c)[0] == 'M' or any(a <= ord(c) <= b for a, b in NO_SPACES) for c in word)))
        word = ''
        if kind == 'So':
            terms.append((char, True))
    return list(dict.fromkeys(terms))


class SearchStore:
    MAX_PAGE = 100
    COLUMNS = (('extra', "TEXT NOT NULL DEFAULT ''"), ('sender', "TEXT NOT NULL DEFAULT ''"), ('outgoing', 'INTEGER NOT NULL DEFAULT 0'),
               ('kind', "TEXT NOT NULL DEFAULT ''"), ('link', 'INTEGER NOT NULL DEFAULT 0'))

    def __init__(self, path, *, connection=None, lock=None):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lock = lock if lock is not None else threading.RLock()
        self.db = connection if connection is not None else sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        os.chmod(path, 0o600)
        self.db.executescript('''
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS normalized_message(
                rowid INTEGER PRIMARY KEY,
                account TEXT NOT NULL, network TEXT NOT NULL, thread TEXT NOT NULL,
                message_id TEXT NOT NULL, timestamp INTEGER NOT NULL,
                original TEXT NOT NULL, translated TEXT NOT NULL,
                UNIQUE(account, network, thread, message_id));
            CREATE INDEX IF NOT EXISTS normalized_scope
                ON normalized_message(account,network,thread,timestamp,rowid);
        ''')
        have = {row[1] for row in self.db.execute('PRAGMA table_info(normalized_message)')}
        with self.db:
            for column, decl in self.COLUMNS:
                if column not in have:
                    self.db.execute('ALTER TABLE normalized_message ADD COLUMN %s %s' % (column, decl))
        # An index made before `extra` is made again with it. An older Messenger keeps working on the new one: these
        # triggers stay in the database and name every column themselves.
        fresh = 'extra' not in {row[1] for row in self.db.execute('PRAGMA table_info(message_fts)')}
        if fresh:
            self.db.executescript('''
            DROP TRIGGER IF EXISTS normalized_insert;
            DROP TRIGGER IF EXISTS normalized_delete;
            DROP TRIGGER IF EXISTS normalized_update;
            DROP TABLE IF EXISTS message_fts;
            ''')
        self.db.executescript('''
            CREATE INDEX IF NOT EXISTS normalized_thread ON normalized_message(thread,timestamp,rowid);
            CREATE INDEX IF NOT EXISTS normalized_kind ON normalized_message(kind,timestamp,rowid) WHERE kind!='';
            CREATE INDEX IF NOT EXISTS normalized_link ON normalized_message(timestamp,rowid) WHERE link=1;
            CREATE VIRTUAL TABLE IF NOT EXISTS message_fts USING fts5(
                original,translated,extra,content='normalized_message',content_rowid='rowid',
                tokenize='unicode61 remove_diacritics 2');
            CREATE TRIGGER IF NOT EXISTS normalized_insert AFTER INSERT ON normalized_message BEGIN
                INSERT INTO message_fts(rowid,original,translated,extra) VALUES(new.rowid,new.original,new.translated,new.extra);
            END;
            CREATE TRIGGER IF NOT EXISTS normalized_delete AFTER DELETE ON normalized_message BEGIN
                INSERT INTO message_fts(message_fts,rowid,original,translated,extra)
                VALUES('delete',old.rowid,old.original,old.translated,old.extra);
            END;
            CREATE TRIGGER IF NOT EXISTS normalized_update AFTER UPDATE ON normalized_message BEGIN
                INSERT INTO message_fts(message_fts,rowid,original,translated,extra)
                VALUES('delete',old.rowid,old.original,old.translated,old.extra);
                INSERT INTO message_fts(rowid,original,translated,extra) VALUES(new.rowid,new.original,new.translated,new.extra);
            END;
        ''')
        if fresh:
            with self.db:
                self.db.execute("INSERT INTO message_fts(message_fts) VALUES('rebuild')")

    def close(self):
        with self.lock:
            self.db.close()

    def upsert(self, *, account, network, thread, message_id, timestamp, original, translated='', deleted=False):
        scope = tuple(identifier(x) for x in (account, network, thread, message_id))
        if type(timestamp) is not int or not 0 <= timestamp <= 9223372036854775807:
            raise ValueError('invalid timestamp')
        if not all(isinstance(x, str) and len(x) <= 100000 for x in (original, translated)):
            raise ValueError('invalid message text')
        if type(deleted) is not bool:
            raise ValueError('invalid tombstone')
        with self.lock, self.db:
            if deleted:
                self.db.execute('DELETE FROM normalized_message WHERE account=? AND network=? AND thread=? AND message_id=?', scope)
            else:
                self.db.execute('''INSERT INTO normalized_message(account,network,thread,message_id,timestamp,original,translated)
                    VALUES(?,?,?,?,?,?,?) ON CONFLICT(account,network,thread,message_id) DO UPDATE SET
                    timestamp=excluded.timestamp,original=excluded.original,translated=excluded.translated''',
                    (*scope, timestamp, original, translated))

    def forget_account(self, account):
        with self.lock, self.db:
            self.db.execute('DELETE FROM normalized_message WHERE account=?', (identifier(account),))

    def forget_thread(self, *, account, network, thread):
        scope = tuple(identifier(x) for x in (account, network, thread))
        with self.lock, self.db:
            self.db.execute('DELETE FROM normalized_message WHERE account=? AND network=? AND thread=?', scope)

    def search(self, *, account, query='', network=None, thread=None, threads=None, kind=None, senders=None, outgoing=None,
               since=None, until=None, oldest=False, count=False, limit=50, cursor=None):
        """Newest first (`oldest`: oldest first). `threads`: any of these. `kind`: media, file, voice or link.
        `senders`: any of these names, incoming only; `outgoing`: only mine. `since` <= timestamp < `until` (ms). Without
        words, a kind, a thread or a time is needed. `count` adds `total`, the number of matches on every page."""
        identifier(account)
        for value in (network, thread, *(threads or ()), *(senders or ())):
            if value is not None:
                identifier(value)
        if type(limit) is not int or not 1 <= limit <= self.MAX_PAGE:
            raise ValueError('limit must be 1..100')
        if kind is not None and kind not in KINDS:
            raise ValueError('unknown kind')
        if any(x is not None and (type(x) is not int or not 0 <= x <= MAX_TIME) for x in (since, until)):
            raise ValueError('invalid time')
        if not isinstance(query, str) or len(query) > 512:
            raise ValueError('query must be 1..512 characters')
        terms = query_terms(query)
        if len(terms) > 32 or (not terms and (query.strip() or all(x is None for x in (kind, thread, threads, since, until)))):
            raise ValueError('query requires 1..32 words')
        match = ' AND '.join('"' + word + '"*' for word, anywhere in terms if not anywhere)
        scope = [account, network, thread, threads, kind, senders, outgoing, since, until, oldest, terms]
        binding = hashlib.sha256(json.dumps(scope, ensure_ascii=False).encode()).hexdigest()
        before = None
        if cursor is not None:
            try:
                if not isinstance(cursor, str) or len(cursor) > 512:
                    raise ValueError()
                data = json.loads(base64.b64decode(cursor, altchars=b'-_', validate=True))
                if (not isinstance(data, list) or len(data) != 3 or data[0] != binding
                        or any(type(x) is not int or not 0 <= x <= MAX_TIME for x in data[1:])):
                    raise ValueError()
                before = data[1:]
            except (ValueError, TypeError, UnicodeError):
                raise ValueError('invalid or differently scoped cursor') from None
        where, args = ['m.account=?'], [account]
        if match:
            where.append('message_fts MATCH ?')
            args.append(match)
        for word, anywhere in terms:
            if anywhere:
                like = '%' + word + '%'  # letters, marks, digits or one symbol: never a LIKE wildcard
                where.append('(m.original LIKE ? OR m.translated LIKE ? OR m.extra LIKE ?)')
                args.extend((like, like, like))
        for column, values in (('network', network and [network]), ('thread', thread and [thread]), ('thread', threads), ('sender', senders)):
            if values is not None:
                where.append('m.%s IN (%s)' % (column, ','.join('?' * len(values))))
                args.extend(values)
        if senders is not None or outgoing is not None:
            where.append('m.outgoing=%d' % bool(outgoing))
        if kind == 'link':
            where.append('m.link=1')
        elif kind is not None:
            where.append("m.kind=? AND m.kind!=''")
            args.append(kind)
        if since is not None:
            where.append('m.timestamp>=?')
            args.append(since)
        if until is not None:
            where.append('m.timestamp<?')
            args.append(until)
        source = ' FROM normalized_message m' + (' JOIN message_fts ON message_fts.rowid=m.rowid' if match else '') + ' WHERE '
        with self.lock:
            total = self.db.execute('SELECT COUNT(*)' + source + ' AND '.join(where), args).fetchone()[0] if count else None
            if before is not None:
                where.append('(m.timestamp,m.rowid)%s(?,?)' % ('>' if oldest else '<'))
                args.extend(before)
            order = 'ASC' if oldest else 'DESC'
            rows = self.db.execute('SELECT m.*' + source + ' AND '.join(where) + ' ORDER BY m.timestamp %s,m.rowid %s LIMIT ?' % (order, order),
                                   (*args, limit + 1)).fetchall()
        more = len(rows) > limit
        rows = [dict(r) for r in rows[:limit]]
        next_cursor = None
        if more:
            last = rows[-1]
            next_cursor = base64.urlsafe_b64encode(json.dumps([binding, last['timestamp'], last['rowid']]).encode()).decode()
        for row in rows:
            for column in ('rowid', *(name for name, _ in self.COLUMNS)):
                row.pop(column)
        return {'messages': rows, 'next_cursor': next_cursor, 'has_more': more, **({'total': total} if count else {})}
