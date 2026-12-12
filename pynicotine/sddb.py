# SPDX-FileCopyrightText: 2026 Nicotine+ Contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Souldigger's own database (decision D-152).

One SQLite file, souldigger.db, in the data folder. It keeps the data that
grows and that relates to each other: people, groups, locks per path,
access grants, access requests, bans, transfer history, wishes, tags and the
activity center. The config file only keeps options.

Rules (see documentacio/fitxa-dades.md):
- One connection, writes inside transactions.
- Paths are compared in Python, never with LIKE ("_" and "%" are wildcards
  in SQL, and folder names have them).
- On Windows, paths don't distinguish upper and lower case, so they are
  stored normalized.
- The weekly backup (D-155) uses SQLite's backup command, never a plain copy
  of a file that may be half written.
"""

import json
import os
import sqlite3
import sys
import threading
import time

from contextlib import contextmanager
from enum import Enum

from pynicotine.config import config
from pynicotine.core import core
from pynicotine.events import events
from pynicotine.logfacility import log
from pynicotine.slskmessages import AddThingILike
from pynicotine.slskmessages import RemoveThingILike
from pynicotine.slskmessages import UserStatus
from pynicotine.utils import encode_path

DATABASE_FILE_NAME = "souldigger.db"
BACKUP_FILE_PREFIX = "souldigger-"
BACKUP_FILE_SUFFIX = ".db"
BACKUP_INTERVAL = 7 * 24 * 60 * 60           # D-155: once a week
MAINTENANCE_INTERVAL = 60 * 60               # Check expiries and the backup every hour
ACTIVITY_DAYS = 30                           # D-150: the activity center keeps 30 days
REQUEST_EXPIRY_DAYS = 30                     # D-025: unanswered requests expire after 30 days
DENIED_WAIT_DAYS = 7                         # D-031: after a "no", wait 7 days before asking again
PUBLIC_NOTE_MAX_LENGTH = 80                  # D-032
DAY = 24 * 60 * 60
TO_LISTEN_TAG = "to_listen"  # «Per escoltar» (D-090), set aside for v2 (D-329)


class PathMode(str, Enum):
    PUBLIC = "public"
    LOCKED = "locked"
    INVISIBLE = "invisible"


class Access(str, Enum):
    """Answer to "can this person download this path?"."""

    ALLOWED = "allowed"                  # Public, or the person has a grant
    LOCKED = "locked"                    # Locked, and no grant: it becomes an access request
    INVISIBLE = "invisible"              # Invisible, and no grant: they don't even see it
    WAIT = "wait"                        # Denied less than 7 days ago (D-031)
    BANNED = "banned"                    # Banned with "Can't download anything from me"


# Each entry upgrades the database by one version. Never change an entry that
# has been released: add a new one at the end.
SCHEMA_MIGRATIONS = (
    # Version 1: the schema of fitxa-dades.md (proves/dades/souldigger.sql)
    """
    CREATE TABLE meta (
        key   TEXT PRIMARY KEY,
        value TEXT
    );

    CREATE TABLE people (
        username           TEXT PRIMARY KEY,
        following          INTEGER NOT NULL DEFAULT 0,
        followed_at        INTEGER,
        follows_me         INTEGER,
        notify_status      INTEGER NOT NULL DEFAULT 0,
        stars              INTEGER CHECK (stars BETWEEN 0 AND 5),
        private_note       TEXT,
        souldigger         INTEGER NOT NULL DEFAULT 0,
        souldigger_seen_at INTEGER
    );

    CREATE TABLE groups (
        id         INTEGER PRIMARY KEY,
        name       TEXT NOT NULL UNIQUE,
        created_at INTEGER NOT NULL
    );

    CREATE TABLE group_members (
        group_id   INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
        username   TEXT NOT NULL,
        added_at   INTEGER NOT NULL,
        notified   INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (group_id, username)
    );
    CREATE INDEX group_members_user ON group_members(username);

    CREATE TABLE path_rules (
        path        TEXT PRIMARY KEY,
        mode        TEXT NOT NULL CHECK (mode IN ('public', 'locked', 'invisible')),
        public_note TEXT CHECK (length(public_note) <= 80),
        updated_at  INTEGER NOT NULL
    );

    CREATE TABLE access_requests (
        id           INTEGER PRIMARY KEY,
        username     TEXT NOT NULL,
        created_at   INTEGER NOT NULL,
        message      TEXT,
        state        TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'answered', 'expired')),
        answered_at  INTEGER,
        reply        TEXT
    );
    CREATE INDEX access_requests_user ON access_requests(username);

    CREATE TABLE access_request_items (
        request_id   INTEGER NOT NULL REFERENCES access_requests(id) ON DELETE CASCADE,
        path         TEXT NOT NULL,
        result       TEXT NOT NULL DEFAULT 'pending' CHECK (result IN ('pending', 'granted', 'denied')),
        PRIMARY KEY (request_id, path)
    );

    CREATE TABLE grants (
        id          INTEGER PRIMARY KEY,
        path        TEXT NOT NULL,
        group_id    INTEGER REFERENCES groups(id) ON DELETE CASCADE,
        username    TEXT,
        granted_at  INTEGER NOT NULL,
        expires_at  INTEGER,
        single_use  INTEGER NOT NULL DEFAULT 0,
        used_at     INTEGER,
        request_id  INTEGER REFERENCES access_requests(id) ON DELETE SET NULL,
        CHECK ((group_id IS NULL) <> (username IS NULL))
    );
    CREATE INDEX grants_user ON grants(username);
    CREATE INDEX grants_path ON grants(path);

    CREATE TABLE sent_requests (
        id          INTEGER PRIMARY KEY,
        username    TEXT NOT NULL,
        path        TEXT NOT NULL,
        created_at  INTEGER NOT NULL,
        state       TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'granted', 'denied', 'expired')),
        retry_after INTEGER
    );

    CREATE TABLE bans (
        username        TEXT PRIMARY KEY,
        banned_at       INTEGER NOT NULL,
        expires_at      INTEGER,
        note            TEXT,
        hide_messages   INTEGER NOT NULL DEFAULT 0,
        block_downloads INTEGER NOT NULL DEFAULT 1,
        ip_address      TEXT
    );

    CREATE TABLE transfer_history (
        id           INTEGER PRIMARY KEY,
        direction    TEXT NOT NULL CHECK (direction IN ('up', 'down')),
        username     TEXT NOT NULL,
        virtual_path TEXT NOT NULL,
        local_path   TEXT,
        size         INTEGER,
        quality      TEXT,
        started_at   INTEGER,
        finished_at  INTEGER,
        result       TEXT NOT NULL CHECK (result IN ('done', 'failed', 'cancelled', 'denied', 'banned')),
        locked       INTEGER NOT NULL DEFAULT 0,
        check_result TEXT CHECK (check_result IN ('ok', 'suspect', 'broken', 'not_checked'))
    );
    CREATE INDEX history_user ON transfer_history(username, direction);
    CREATE INDEX history_time ON transfer_history(finished_at);

    CREATE TABLE wishes (
        id             INTEGER PRIMARY KEY,
        query          TEXT NOT NULL UNIQUE,
        state          TEXT NOT NULL DEFAULT 'pending'
                       CHECK (state IN ('pending', 'found', 'downloaded', 'discarded')),
        auto_download  INTEGER NOT NULL DEFAULT 0,
        created_at     INTEGER NOT NULL,
        last_search_at INTEGER,
        found_at       INTEGER,
        done_at        INTEGER
    );

    CREATE TABLE tags (
        local_path TEXT NOT NULL,
        tag        TEXT NOT NULL,
        added_at   INTEGER NOT NULL,
        PRIMARY KEY (local_path, tag)
    );

    CREATE TABLE browse_snapshots (
        username  TEXT PRIMARY KEY,
        taken_at  INTEGER NOT NULL,
        file_name TEXT NOT NULL
    );

    CREATE TABLE activity (
        id     INTEGER PRIMARY KEY,
        time   INTEGER NOT NULL,
        kind   TEXT NOT NULL,
        data   TEXT NOT NULL,
        seen   INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX activity_time ON activity(time);
    """,

    # Version 2: the name of what was asked for, with its real case (on Windows,
    # paths are stored without case), for the screens and the messages (D-222)
    """
    ALTER TABLE access_request_items ADD COLUMN name TEXT;
    """,

    # Version 3: public notes (D-032) get their own table, so that a thing can have a
    # note without having its own lock rule (it keeps inheriting the lock of the
    # folder above it). path_rules.public_note is no longer used.
    """
    CREATE TABLE public_notes (
        path       TEXT PRIMARY KEY,
        note       TEXT NOT NULL CHECK (length(note) BETWEEN 1 AND 80),
        updated_at INTEGER NOT NULL
    );
    INSERT INTO public_notes (path, note, updated_at)
        SELECT path, public_note, updated_at FROM path_rules WHERE public_note IS NOT NULL AND public_note != '';
    UPDATE path_rules SET public_note = NULL;
    """,

    # Version 4: wishes (D-068) get a minimum quality, and remember where the
    # automatic download came from, to know when it's whole
    """
    ALTER TABLE wishes ADD COLUMN min_quality TEXT NOT NULL DEFAULT 'any';
    ALTER TABLE wishes ADD COLUMN source_user TEXT;
    ALTER TABLE wishes ADD COLUMN source_folder TEXT;
    """,

    # Version 5: why an upload didn't happen, for the history (D-336): 'no_share' (shares
    # less than the minimum, D-041), 'locked' (asked for something locked), 'banned', or
    # 'them' (cancelled on their side)
    """
    ALTER TABLE transfer_history ADD COLUMN reason TEXT;
    """,
)

SCHEMA_VERSION = len(SCHEMA_MIGRATIONS)


class DatabaseError(Exception):
    pass


def _now() -> int:
    return int(time.time())


def normalize_path(path: str, case_insensitive: bool) -> str:
    """Real paths are stored like this, so that the same folder always has the same key.
    The shares scanner runs in another process, and uses this too."""

    path = os.path.normpath(path)

    if case_insensitive:
        path = path.replace("/", "\\").casefold()

    return path


def path_is_inside(path: str, folder_path: str, case_insensitive: bool) -> bool:
    """True if path is folder_path or something inside it. Both must be normalized."""

    if path == folder_path:
        return True

    separator = "\\" if case_insensitive else os.sep
    prefix = folder_path if folder_path.endswith(separator) else folder_path + separator
    return path.startswith(prefix)


# How each mode is stored by the shares scanner (pynicotine.shares.PermissionLevel):
# public files go to the public database, locked files to the "buddy" database (sent
# to everyone as private folders), and invisible files to the "trusted" database
# (never sent, unless the person has access).
SCAN_LEVELS = {
    "public": "public",
    "locked": "buddy",
    "invisible": "trusted"
}


class SouldiggerDatabase:  # pylint: disable=too-many-public-methods
    """The data layer. Knows nothing about the network or the GUI."""

    __slots__ = ("file_path", "case_insensitive_paths", "_connection", "_lock", "_transaction_depth")

    def __init__(self, file_path: str, case_insensitive_paths: bool | None = None):

        if case_insensitive_paths is None:
            case_insensitive_paths = (sys.platform == "win32")

        self.file_path = file_path
        self.case_insensitive_paths = case_insensitive_paths
        self._connection = None
        self._lock = threading.RLock()
        self._transaction_depth = 0

    # Opening and closing #

    @property
    def is_open(self) -> bool:
        return self._connection is not None

    def open(self) -> None:

        if self._connection is not None:
            return

        if self.file_path != ":memory:":
            folder_path = os.path.dirname(self.file_path)

            if folder_path:
                os.makedirs(encode_path(folder_path), exist_ok=True)

        # isolation_level=None: we start and end transactions ourselves
        connection = sqlite3.connect(self.file_path, isolation_level=None, check_same_thread=False)
        connection.row_factory = sqlite3.Row

        try:
            connection.execute("PRAGMA foreign_keys = ON")

            if self.file_path != ":memory:":
                connection.execute("PRAGMA journal_mode = WAL")

            self._connection = connection
            self._migrate()

        except Exception:
            self._connection = None
            connection.close()
            raise

    def close(self) -> None:

        with self._lock:
            if self._connection is None:
                return

            self._connection.close()
            self._connection = None

    def _check_open(self) -> sqlite3.Connection:

        if self._connection is None:
            raise DatabaseError("The Souldigger database is not open")

        return self._connection

    @property
    def schema_version(self) -> int:
        return self._check_open().execute("PRAGMA user_version").fetchone()[0]

    def _migrate(self) -> None:

        version = self.schema_version

        if version > SCHEMA_VERSION:
            raise DatabaseError(
                f"The database is from a newer version of Souldigger (schema {version}, "
                f"this version knows up to {SCHEMA_VERSION})")

        for new_version in range(version + 1, SCHEMA_VERSION + 1):
            script = SCHEMA_MIGRATIONS[new_version - 1]

            with self.transaction() as connection:
                for statement in self._split_statements(script):
                    connection.execute(statement)

                connection.execute(f"PRAGMA user_version = {new_version:d}")

            log.add_debug("Souldigger database upgraded to schema version %s", new_version)

    @staticmethod
    def _split_statements(script: str) -> list[str]:
        """executescript() commits on its own, so run each statement inside our transaction."""

        statements = []
        current = ""

        for line in script.splitlines(keepends=True):
            current += line

            if sqlite3.complete_statement(current):
                statements.append(current.strip())
                current = ""

        if current.strip():
            statements.append(current.strip())

        return statements

    @contextmanager
    def transaction(self):
        """Everything inside is written at once, or not at all. Can be nested."""

        with self._lock:
            connection = self._check_open()
            is_outer = (self._transaction_depth == 0)

            if is_outer:
                connection.execute("BEGIN IMMEDIATE")

            self._transaction_depth += 1

            try:
                yield connection

            except BaseException:
                self._transaction_depth -= 1

                if is_outer:
                    connection.execute("ROLLBACK")
                raise

            self._transaction_depth -= 1

            if is_outer:
                connection.execute("COMMIT")

    def _query(self, sql: str, params=()) -> list[sqlite3.Row]:
        with self._lock:
            return self._check_open().execute(sql, params).fetchall()

    def _query_one(self, sql: str, params=()) -> sqlite3.Row | None:
        with self._lock:
            return self._check_open().execute(sql, params).fetchone()

    # Meta #

    def get_meta(self, key: str, default: str | None = None) -> str | None:
        row = self._query_one("SELECT value FROM meta WHERE key = ?", (key,))
        return row["value"] if row is not None else default

    def set_meta(self, key: str, value: str | None) -> None:
        with self.transaction() as connection:
            connection.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value))

    # Paths #

    def normalize_path(self, path: str) -> str:
        return normalize_path(path, self.case_insensitive_paths)

    def is_inside(self, path: str, folder_path: str) -> bool:
        return path_is_inside(path, folder_path, self.case_insensitive_paths)

    # People (D-014, D-065, D-172) #

    def get_person(self, username: str) -> sqlite3.Row | None:
        return self._query_one("SELECT * FROM people WHERE username = ?", (username,))

    def _ensure_person(self, connection: sqlite3.Connection, username: str) -> None:
        connection.execute("INSERT OR IGNORE INTO people (username) VALUES (?)", (username,))

    def follow(self, username: str, note: str | None = None, notify_status: bool = False) -> None:

        with self.transaction() as connection:
            self._ensure_person(connection, username)
            connection.execute(
                """UPDATE people SET following = 1, followed_at = COALESCE(followed_at, ?), notify_status = ?,
                   private_note = COALESCE(?, private_note) WHERE username = ?""",
                (_now(), int(notify_status), note, username))

    def unfollow(self, username: str) -> None:
        with self.transaction() as connection:
            connection.execute(
                "UPDATE people SET following = 0, followed_at = NULL WHERE username = ?", (username,))

    def get_following(self) -> list[str]:
        return [row["username"] for row in self._query(
            "SELECT username FROM people WHERE following = 1 ORDER BY username COLLATE NOCASE")]

    def set_private_note(self, username: str, note: str | None) -> None:
        with self.transaction() as connection:
            self._ensure_person(connection, username)
            connection.execute("UPDATE people SET private_note = ? WHERE username = ?", (note or None, username))

    def set_stars(self, username: str, stars: int | None) -> None:

        if stars is not None and not 0 <= stars <= 5:
            raise ValueError("Stars go from 0 to 5")

        with self.transaction() as connection:
            self._ensure_person(connection, username)
            connection.execute("UPDATE people SET stars = ? WHERE username = ?", (stars, username))

    def mark_souldigger(self, username: str, uses_souldigger: bool = True) -> None:
        with self.transaction() as connection:
            self._ensure_person(connection, username)
            connection.execute(
                "UPDATE people SET souldigger = ?, souldigger_seen_at = ? WHERE username = ?",
                (int(uses_souldigger), _now() if uses_souldigger else None, username))

    # Groups (D-016, D-026) #

    def create_group(self, name: str) -> int:

        name = name.strip()

        if not name:
            raise ValueError("A group needs a name")

        with self.transaction() as connection:
            cursor = connection.execute("INSERT INTO groups (name, created_at) VALUES (?, ?)", (name, _now()))
            return cursor.lastrowid

    def get_group_id(self, name: str) -> int | None:
        row = self._query_one("SELECT id FROM groups WHERE name = ?", (name,))
        return row["id"] if row is not None else None

    def get_or_create_group(self, name: str) -> int:

        with self.transaction():
            group_id = self.get_group_id(name)

            if group_id is None:
                group_id = self.create_group(name)

            return group_id

    def rename_group(self, group_id: int, new_name: str) -> None:
        with self.transaction() as connection:
            connection.execute("UPDATE groups SET name = ? WHERE id = ?", (new_name.strip(), group_id))

    def delete_group(self, group_id: int) -> None:
        """Its members and the access given to the group go away with it."""

        with self.transaction() as connection:
            connection.execute("DELETE FROM groups WHERE id = ?", (group_id,))

    def get_groups(self) -> list[sqlite3.Row]:
        return self._query(
            """SELECT g.id, g.name, g.created_at, COUNT(m.username) AS num_members
               FROM groups g LEFT JOIN group_members m ON m.group_id = g.id
               GROUP BY g.id ORDER BY g.name COLLATE NOCASE""")

    def add_group_member(self, group_id: int, username: str, notified: bool = False) -> bool:
        """Returns False if the person was already in the group."""

        with self.transaction() as connection:
            cursor = connection.execute(
                "INSERT OR IGNORE INTO group_members (group_id, username, added_at, notified) VALUES (?, ?, ?, ?)",
                (group_id, username, _now(), int(notified)))
            return cursor.rowcount > 0

    def remove_group_member(self, group_id: int, username: str) -> None:
        with self.transaction() as connection:
            connection.execute("DELETE FROM group_members WHERE group_id = ? AND username = ?", (group_id, username))

    def get_group_members(self, group_id: int) -> list[str]:
        return [row["username"] for row in self._query(
            "SELECT username FROM group_members WHERE group_id = ? ORDER BY username COLLATE NOCASE", (group_id,))]

    def get_all_group_members(self) -> set[str]:
        """Everyone who is in at least one of your groups."""
        return {row["username"] for row in self._query("SELECT DISTINCT username FROM group_members")}

    def get_user_groups(self, username: str) -> list[int]:
        return [row["group_id"] for row in self._query(
            "SELECT group_id FROM group_members WHERE username = ?", (username,))]

    # Locks per path (D-010, D-015, D-020, D-032, D-171) #

    def set_path_mode(self, path: str, mode: PathMode | str, public_note: str | None = None) -> None:
        """Changing the lock never removes the public note. public_note: set a note
        at the same time (see set_public_note)."""

        mode = PathMode(mode)

        with self.transaction() as connection:
            connection.execute(
                """INSERT INTO path_rules (path, mode, updated_at) VALUES (?, ?, ?)
                   ON CONFLICT(path) DO UPDATE SET mode = excluded.mode, updated_at = excluded.updated_at""",
                (self.normalize_path(path), mode.value, _now()))

            if public_note is not None:
                self.set_public_note(path, public_note)

    # Public notes (D-032) #

    def set_public_note(self, path: str, note: str | None) -> None:
        """Up to 80 characters. An empty note removes it."""

        note = (note or "").strip()

        if len(note) > PUBLIC_NOTE_MAX_LENGTH:
            raise ValueError(f"The public note can have up to {PUBLIC_NOTE_MAX_LENGTH} characters")

        with self.transaction() as connection:
            if not note:
                connection.execute("DELETE FROM public_notes WHERE path = ?", (self.normalize_path(path),))
                return

            connection.execute(
                """INSERT INTO public_notes (path, note, updated_at) VALUES (?, ?, ?)
                   ON CONFLICT(path) DO UPDATE SET note = excluded.note, updated_at = excluded.updated_at""",
                (self.normalize_path(path), note, _now()))

    def get_public_note(self, path: str) -> str | None:

        row = self._query_one("SELECT note FROM public_notes WHERE path = ?", (self.normalize_path(path),))
        return row["note"] if row is not None else None

    def get_public_notes(self) -> dict[str, str]:
        """{normalized path: note}"""
        return {row["path"]: row["note"] for row in self._query("SELECT path, note FROM public_notes")}

    def remove_path_rule(self, path: str) -> None:
        """The path inherits again from the closest folder above it."""

        with self.transaction() as connection:
            connection.execute("DELETE FROM path_rules WHERE path = ?", (self.normalize_path(path),))

    def get_path_rules(self) -> list[sqlite3.Row]:
        return self._query("SELECT * FROM path_rules ORDER BY path")

    def get_path_mode(self, path: str) -> PathMode | None:
        """The rule of exactly this path, or None if it inherits."""

        row = self._query_one("SELECT mode FROM path_rules WHERE path = ?", (self.normalize_path(path),))
        return PathMode(row["mode"]) if row is not None else None

    def get_scan_levels(self) -> dict[str, str]:
        """{normalized path: shares permission level} for the shares scanner."""
        return {row["path"]: SCAN_LEVELS[row["mode"]] for row in self._query("SELECT path, mode FROM path_rules")}

    def get_effective_rule(self, path: str) -> tuple[str | None, PathMode, str | None]:
        """Returns (folder the rule comes from, mode, public note).

        A path without a rule inherits the rule of the closest folder above
        it. Without any rule, it's public."""

        path = self.normalize_path(path)
        best = None

        for row in self._query("SELECT path, mode FROM path_rules"):
            if self.is_inside(path, row["path"]) and (best is None or len(row["path"]) > len(best["path"])):
                best = row

        if best is None:
            return None, PathMode.PUBLIC, None

        return best["path"], PathMode(best["mode"]), self.get_public_note(best["path"])

    def get_paths_with_rules(self) -> set[str]:
        """Every path that has a rule, an access or a request: what has to follow a
        folder that is moved or renamed (D-030)."""

        paths = set()

        for table in ("path_rules", "public_notes", "grants", "access_request_items"):
            paths.update(row["path"] for row in self._query(f"SELECT DISTINCT path FROM {table}"))

        return paths

    def move_path(self, old_path: str, new_path: str) -> int:
        """A folder or file was moved or renamed: its rules, accesses and requests go
        with it, and so do those of everything inside it (D-030). Returns how many
        rows changed."""

        old_path = self.normalize_path(old_path)
        new_path = self.normalize_path(new_path)
        num_changed = 0

        with self.transaction() as connection:
            for table, key in (("path_rules", "path"), ("public_notes", "path"), ("grants", "id"),
                               ("access_request_items", "rowid")):
                for row in connection.execute(f"SELECT {key} AS key, path FROM {table}").fetchall():
                    if not self.is_inside(row["path"], old_path):
                        continue

                    moved_path = new_path + row["path"][len(old_path):]

                    if table in {"path_rules", "public_notes"}:
                        # A rule or note already at the new place wins
                        connection.execute(f"DELETE FROM {table} WHERE path = ? AND EXISTS "
                                           f"(SELECT 1 FROM {table} WHERE path = ?)", (row["path"], moved_path))

                    connection.execute(f"UPDATE OR IGNORE {table} SET path = ? WHERE {key} = ?",
                                       (moved_path, row["key"]))
                    num_changed += 1

        return num_changed

    # Access grants (D-016, D-018, D-027, D-030) #

    def grant(self, path: str, username: str | None = None, group_id: int | None = None,
              expires_at: int | None = None, single_use: bool = False, request_id: int | None = None) -> int:

        if (username is None) == (group_id is None):
            raise ValueError("Give access either to a person or to a group")

        with self.transaction() as connection:
            cursor = connection.execute(
                """INSERT INTO grants (path, group_id, username, granted_at, expires_at, single_use, request_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (self.normalize_path(path), group_id, username, _now(), expires_at, int(single_use), request_id))
            return cursor.lastrowid

    def revoke_grant(self, grant_id: int) -> None:
        """Remove access: the row is deleted."""

        with self.transaction() as connection:
            connection.execute("DELETE FROM grants WHERE id = ?", (grant_id,))

    def get_grants(self, path: str | None = None) -> list[sqlite3.Row]:
        """Who has access, for «Qui té accés» (D-018). With a path, only the
        grants that cover it."""

        rows = self._query(
            """SELECT gr.*, g.name AS group_name FROM grants gr LEFT JOIN groups g ON g.id = gr.group_id
               WHERE gr.expires_at IS NULL OR gr.expires_at > ? ORDER BY gr.granted_at""", (_now(),))

        if path is None:
            return rows

        path = self.normalize_path(path)
        return [row for row in rows if self.is_inside(path, row["path"])]

    def get_granted_paths(self, username: str, now: int | None = None, include_groups: bool = True) -> list[str]:
        """Every path this person has access to right now, alone or through a group.

        include_groups=False: only what was given to the person. With the rule
        «Accepta automàticament la gent dels teus grups» off, what's given to a
        group goes through a request too (D-227)."""

        if now is None:
            now = _now()

        return [row["path"] for row in self._query(
            """SELECT DISTINCT gr.path FROM grants gr
               LEFT JOIN group_members m ON m.group_id = gr.group_id AND m.username = ? AND ?
               WHERE (gr.username = ? OR m.username IS NOT NULL)
                 AND (gr.expires_at IS NULL OR gr.expires_at > ?)
                 AND (gr.single_use = 0 OR gr.used_at IS NULL)""",
            (username, int(include_groups), username, now))]

    def _find_grant(self, username: str, path: str, now: int) -> sqlite3.Row | None:

        for row in self._query(
                """SELECT gr.* FROM grants gr
                   LEFT JOIN group_members m ON m.group_id = gr.group_id AND m.username = ?
                   WHERE (gr.username = ? OR m.username IS NOT NULL)
                     AND (gr.expires_at IS NULL OR gr.expires_at > ?)
                     AND (gr.single_use = 0 OR gr.used_at IS NULL)""",
                (username, username, now)):
            if self.is_inside(path, row["path"]):
                return row

        return None

    def must_wait_until(self, username: str, path: str, now: int | None = None) -> int | None:
        """If this person was denied this path (or a folder around it) less than
        7 days ago, the time when they can ask again (D-031)."""

        if now is None:
            now = _now()

        path = self.normalize_path(path)
        wait_until = None

        for row in self._query(
                """SELECT i.path, r.answered_at FROM access_request_items i
                   JOIN access_requests r ON r.id = i.request_id
                   WHERE r.username = ? AND i.result = 'denied' AND r.answered_at > ?""",
                (username, now - DENIED_WAIT_DAYS * DAY)):
            if self.is_inside(path, row["path"]) or self.is_inside(row["path"], path):
                until = row["answered_at"] + DENIED_WAIT_DAYS * DAY
                wait_until = max(wait_until or 0, until)

        return wait_until

    def check_access(self, username: str, path: str, now: int | None = None) -> Access:
        """Can this person download this real path?"""

        if now is None:
            now = _now()

        ban = self.get_ban(username, now=now)

        if ban is not None and ban["block_downloads"]:
            return Access.BANNED

        _folder_path, mode, _note = self.get_effective_rule(path)

        if mode == PathMode.PUBLIC:
            return Access.ALLOWED

        if self._find_grant(username, self.normalize_path(path), now) is not None:
            return Access.ALLOWED

        if self.must_wait_until(username, path, now=now) is not None:
            return Access.WAIT

        return Access.INVISIBLE if mode == PathMode.INVISIBLE else Access.LOCKED

    def use_grant(self, username: str, path: str) -> None:
        """Call when a download that needed a grant starts. A single-use grant is spent."""

        now = _now()
        grant = self._find_grant(username, self.normalize_path(path), now)

        if grant is None or not grant["single_use"]:
            return

        with self.transaction() as connection:
            connection.execute("UPDATE grants SET used_at = ? WHERE id = ?", (now, grant["id"]))

    # Access requests (D-011, D-017, D-023 to D-025, D-031) #

    def add_access_request(self, username: str, paths: list[str], message: str | None = None,
                           names: list[str] | None = None) -> int:
        """A request can ask for several things (D-024). If the person already has a
        pending request, the new paths are added to it. names: how to show each
        path (its real name), if it's not the last part of the path."""

        normalized_paths = [self.normalize_path(path) for path in paths]

        if names is None:
            names = [os.path.basename(os.path.normpath(path)) for path in paths]

        with self.transaction() as connection:
            row = connection.execute(
                "SELECT id FROM access_requests WHERE username = ? AND state = 'pending' ORDER BY id DESC LIMIT 1",
                (username,)).fetchone()

            if row is not None:
                request_id = row["id"]

                if message:
                    connection.execute("UPDATE access_requests SET message = ? WHERE id = ?", (message, request_id))
            else:
                request_id = connection.execute(
                    "INSERT INTO access_requests (username, created_at, message) VALUES (?, ?, ?)",
                    (username, _now(), message or None)).lastrowid

            for path, name in zip(normalized_paths, names):
                connection.execute(
                    "INSERT OR IGNORE INTO access_request_items (request_id, path, name) VALUES (?, ?, ?)",
                    (request_id, path, name))

            return request_id

    def get_access_request(self, request_id: int) -> sqlite3.Row | None:
        return self._query_one("SELECT * FROM access_requests WHERE id = ?", (request_id,))

    def was_requested_since(self, username: str, path: str, since: int) -> bool:
        """True if this person asked for this path after `since` (for «Ignora
        peticions repetides del mateix usuari durant 24 h»)."""

        return self._query_one(
            """SELECT 1 FROM access_request_items i JOIN access_requests r ON r.id = i.request_id
               WHERE r.username = ? AND i.path = ? AND r.created_at >= ?""",
            (username, self.normalize_path(path), since)) is not None

    def has_downloaded_from_me(self, username: str) -> bool:
        """True if this person has downloaded something from us without problems."""

        return self._query_one(
            "SELECT 1 FROM transfer_history WHERE username = ? AND direction = 'up' AND result = 'done' LIMIT 1",
            (username,)) is not None

    def get_access_requests(self, state: str | None = "pending") -> list[sqlite3.Row]:

        if state is None:
            return self._query("SELECT * FROM access_requests ORDER BY created_at DESC")

        return self._query("SELECT * FROM access_requests WHERE state = ? ORDER BY created_at DESC", (state,))

    def get_access_request_items(self, request_id: int) -> list[sqlite3.Row]:
        return self._query("SELECT * FROM access_request_items WHERE request_id = ? ORDER BY path", (request_id,))

    def answer_access_request(self, request_id: int, granted_paths: list[str], reply: str | None = None,
                              expires_at: int | None = None, single_use: bool = False) -> None:
        """What's in granted_paths gets access; everything else in the request is
        saved as denied (D-024)."""

        granted = {self.normalize_path(path) for path in granted_paths}

        with self.transaction() as connection:
            request = connection.execute(
                "SELECT username FROM access_requests WHERE id = ?", (request_id,)).fetchone()

            if request is None:
                raise DatabaseError(f"No access request {request_id}")

            for item in self.get_access_request_items(request_id):
                is_granted = item["path"] in granted
                connection.execute(
                    "UPDATE access_request_items SET result = ? WHERE request_id = ? AND path = ?",
                    ("granted" if is_granted else "denied", request_id, item["path"]))

                if is_granted:
                    self.grant(item["path"], username=request["username"], expires_at=expires_at,
                               single_use=single_use, request_id=request_id)

            connection.execute(
                "UPDATE access_requests SET state = 'answered', answered_at = ?, reply = ? WHERE id = ?",
                (_now(), reply or None, request_id))

    # Requests you sent (W-DemanaAcces) #

    def add_sent_request(self, username: str, virtual_path: str) -> int:
        with self.transaction() as connection:
            return connection.execute(
                "INSERT INTO sent_requests (username, path, created_at) VALUES (?, ?, ?)",
                (username, virtual_path, _now())).lastrowid

    def set_sent_request_state(self, request_id: int, state: str, retry_after: int | None = None) -> None:
        with self.transaction() as connection:
            connection.execute(
                "UPDATE sent_requests SET state = ?, retry_after = ? WHERE id = ?", (state, retry_after, request_id))

    def get_sent_requests(self) -> list[sqlite3.Row]:
        return self._query("SELECT * FROM sent_requests ORDER BY created_at DESC")

    # Bans (D-019, D-022, D-035, D-175) #

    def ban(self, username: str, expires_at: int | None = None, note: str | None = None,
            hide_messages: bool = False, block_downloads: bool = True, ip_address: str | None = None) -> None:

        if not hide_messages and not block_downloads:
            raise ValueError("A ban needs at least one of its two switches on")

        with self.transaction() as connection:
            connection.execute(
                """INSERT INTO bans (username, banned_at, expires_at, note, hide_messages, block_downloads, ip_address)
                   VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(username) DO UPDATE SET banned_at = excluded.banned_at,
                   expires_at = excluded.expires_at, note = excluded.note, hide_messages = excluded.hide_messages,
                   block_downloads = excluded.block_downloads, ip_address = excluded.ip_address""",
                (username, _now(), expires_at, note or None, int(hide_messages), int(block_downloads), ip_address))

    def unban(self, username: str) -> None:
        with self.transaction() as connection:
            connection.execute("DELETE FROM bans WHERE username = ?", (username,))

    def get_ban(self, username: str, now: int | None = None) -> sqlite3.Row | None:
        """The ban of this person, if it's still in force."""

        if now is None:
            now = _now()

        return self._query_one(
            "SELECT * FROM bans WHERE username = ? AND (expires_at IS NULL OR expires_at > ?)", (username, now))

    def get_bans(self) -> list[sqlite3.Row]:
        return self._query(
            "SELECT * FROM bans WHERE expires_at IS NULL OR expires_at > ? ORDER BY username COLLATE NOCASE",
            (_now(),))

    def get_banned_ip_addresses(self) -> dict[str, str]:
        return {row["ip_address"]: row["username"] for row in self._query(
            "SELECT username, ip_address FROM bans WHERE ip_address IS NOT NULL "
            "AND (expires_at IS NULL OR expires_at > ?)", (_now(),))}

    # Transfer history (D-100) #

    def add_transfer(self, direction: str, username: str, virtual_path: str, result: str,
                     local_path: str | None = None, size: int | None = None, quality: str | None = None,
                     started_at: int | None = None, finished_at: int | None = None, locked: bool = False,
                     check_result: str | None = None, reason: str | None = None) -> int:

        with self.transaction() as connection:
            return connection.execute(
                """INSERT INTO transfer_history (direction, username, virtual_path, local_path, size, quality,
                   started_at, finished_at, result, locked, check_result, reason)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (direction, username, virtual_path, local_path, size, quality, started_at,
                 finished_at if finished_at is not None else _now(), result, int(locked), check_result,
                 reason)).lastrowid

    def get_history(self, direction: str, since: int | None = None) -> list[sqlite3.Row]:
        """Everything of one direction since a time, newest first, for Historial and Estadístiques (D-336)."""

        if since is None:
            return self._query("SELECT * FROM transfer_history WHERE direction = ? ORDER BY finished_at DESC, id DESC",
                               (direction,))

        return self._query(
            "SELECT * FROM transfer_history WHERE direction = ? AND finished_at >= ? "
            "ORDER BY finished_at DESC, id DESC", (direction, since))

    def set_check_result(self, local_path: str, check_result: str) -> None:
        """Result of checking a downloaded file (D-187), on its latest history entry."""

        with self.transaction() as connection:
            connection.execute(
                """UPDATE transfer_history SET check_result = ? WHERE id = (
                   SELECT MAX(id) FROM transfer_history WHERE direction = 'down' AND local_path = ?)""",
                (check_result, local_path))

    def get_transfers(self, direction: str | None = None, username: str | None = None,
                      limit: int = 500) -> list[sqlite3.Row]:

        conditions = []
        params = []

        if direction is not None:
            conditions.append("direction = ?")
            params.append(direction)

        if username is not None:
            conditions.append("username = ?")
            params.append(username)

        where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        params.append(limit)
        return self._query(f"SELECT * FROM transfer_history {where} ORDER BY finished_at DESC, id DESC LIMIT ?",
                           params)

    def count_all_finished(self, direction: str) -> int:
        """Every file we uploaded ('up') or downloaded ('down'), for your own profile (D-336)."""

        row = self._query_one(
            "SELECT COUNT(*) AS num FROM transfer_history WHERE direction = ? AND result = 'done'", (direction,))
        return row["num"]

    def count_finished_transfers(self, username: str, direction: str) -> int:
        """How many files this person downloaded from us ('up') or we from them ('down')."""

        row = self._query_one(
            "SELECT COUNT(*) AS num FROM transfer_history WHERE username = ? AND direction = ? AND result = 'done'",
            (username, direction))
        return row["num"]

    # Wishes (D-068) #

    def add_wish(self, query: str, auto_download: bool = False, created_at: int | None = None) -> bool:
        """Returns False if the wish already existed."""

        query = query.strip()

        if not query:
            return False

        with self.transaction() as connection:
            cursor = connection.execute(
                "INSERT OR IGNORE INTO wishes (query, auto_download, created_at) VALUES (?, ?, ?)",
                (query, int(auto_download), created_at if created_at is not None else _now()))
            return cursor.rowcount > 0

    def remove_wish(self, query: str) -> None:
        with self.transaction() as connection:
            connection.execute("DELETE FROM wishes WHERE query = ?", (query,))

    def set_wish_state(self, query: str, state: str) -> None:

        now = _now()

        with self.transaction() as connection:
            connection.execute(
                """UPDATE wishes SET state = ?,
                   found_at = CASE WHEN ? = 'found' THEN ? ELSE found_at END,
                   done_at = CASE WHEN ? IN ('downloaded', 'discarded') THEN ? ELSE done_at END
                   WHERE query = ?""",
                (state, state, now, state, now, query))

    def set_wish_auto_download(self, query: str, auto_download: bool) -> None:
        with self.transaction() as connection:
            connection.execute("UPDATE wishes SET auto_download = ? WHERE query = ?", (int(auto_download), query))

    def set_wish_min_quality(self, query: str, min_quality: str) -> None:
        with self.transaction() as connection:
            connection.execute("UPDATE wishes SET min_quality = ? WHERE query = ?", (min_quality, query))

    def set_wish_source(self, query: str, username: str | None, folder_path: str | None) -> None:
        """Where the automatic download of a wish comes from."""

        with self.transaction() as connection:
            connection.execute("UPDATE wishes SET source_user = ?, source_folder = ? WHERE query = ?",
                               (username, folder_path, query))

    def set_wish_searched(self, query: str, searched_at: int | None = None) -> None:
        with self.transaction() as connection:
            connection.execute("UPDATE wishes SET last_search_at = ? WHERE query = ?",
                               (searched_at if searched_at is not None else _now(), query))

    def get_wish(self, query: str) -> sqlite3.Row | None:
        return self._query_one("SELECT * FROM wishes WHERE query = ?", (query,))

    def get_wishes(self, state: str | None = None) -> list[sqlite3.Row]:

        if state is None:
            return self._query("SELECT * FROM wishes ORDER BY created_at DESC")

        return self._query("SELECT * FROM wishes WHERE state = ? ORDER BY created_at DESC", (state,))

    # Tags, such as «Per escoltar» (D-090) #

    def add_tag(self, local_path: str, tag: str) -> None:
        with self.transaction() as connection:
            connection.execute("INSERT OR IGNORE INTO tags (local_path, tag, added_at) VALUES (?, ?, ?)",
                               (local_path, tag, _now()))

    def remove_tag(self, local_path: str, tag: str) -> None:
        with self.transaction() as connection:
            connection.execute("DELETE FROM tags WHERE local_path = ? AND tag = ?", (local_path, tag))

    def get_tagged(self, tag: str) -> list[str]:
        return [row["local_path"] for row in self._query(
            "SELECT local_path FROM tags WHERE tag = ? ORDER BY added_at DESC", (tag,))]

    # Activity center (D-150) #

    def add_activity(self, kind: str, data: str) -> int:
        with self.transaction() as connection:
            return connection.execute(
                "INSERT INTO activity (time, kind, data) VALUES (?, ?, ?)", (_now(), kind, data)).lastrowid

    def mark_activity_seen(self) -> None:
        with self.transaction() as connection:
            connection.execute("UPDATE activity SET seen = 1 WHERE seen = 0")

    def update_activity(self, activity_id: int, data: str) -> None:
        """New again, with what's new (more messages from the same person)."""

        with self.transaction() as connection:
            connection.execute("UPDATE activity SET data = ?, time = ?, seen = 0 WHERE id = ?",
                               (data, _now(), activity_id))

    def count_unseen_activity(self) -> int:
        return self._query_one("SELECT COUNT(*) AS num FROM activity WHERE seen = 0")["num"]

    def get_activity(self) -> list[sqlite3.Row]:
        return self._query("SELECT * FROM activity ORDER BY time DESC, id DESC")

    # Cleaning #

    def clean_up(self, now: int | None = None) -> dict[str, int]:
        """Remove what has expired. Returns how many rows of each kind went away."""

        if now is None:
            now = _now()

        removed = {}

        with self.transaction() as connection:
            removed["grants"] = connection.execute(
                "DELETE FROM grants WHERE expires_at IS NOT NULL AND expires_at <= ?", (now,)).rowcount
            removed["bans"] = connection.execute(
                "DELETE FROM bans WHERE expires_at IS NOT NULL AND expires_at <= ?", (now,)).rowcount
            removed["activity"] = connection.execute(
                "DELETE FROM activity WHERE time <= ?", (now - ACTIVITY_DAYS * DAY,)).rowcount
            removed["expired_requests"] = connection.execute(
                "UPDATE access_requests SET state = 'expired' WHERE state = 'pending' AND created_at <= ?",
                (now - REQUEST_EXPIRY_DAYS * DAY,)).rowcount
            removed["expired_sent_requests"] = connection.execute(
                "UPDATE sent_requests SET state = 'expired' WHERE state = 'pending' AND created_at <= ?",
                (now - REQUEST_EXPIRY_DAYS * DAY,)).rowcount

        return removed

    # Backups (D-155) #

    @staticmethod
    def list_backups(folder_path: str) -> list[str]:
        """Backup files in the folder, oldest first."""

        folder_path_encoded = encode_path(folder_path)

        if not os.path.isdir(folder_path_encoded):
            return []

        file_names = sorted(
            file_name for file_name in os.listdir(folder_path)
            if file_name.startswith(BACKUP_FILE_PREFIX) and file_name.endswith(BACKUP_FILE_SUFFIX)
        )
        return [os.path.join(folder_path, file_name) for file_name in file_names]

    def backup(self, folder_path: str, keep: int = 4, now: float | None = None) -> str:
        """Copy the database to the folder, and remove the oldest copies so that
        only `keep` stay. Returns the path of the new copy."""

        if now is None:
            now = time.time()

        os.makedirs(encode_path(folder_path), exist_ok=True)

        # The name sorts by date, so the oldest copy is always the first one
        file_name = BACKUP_FILE_PREFIX + time.strftime("%Y-%m-%d-%H%M%S", time.localtime(now)) + BACKUP_FILE_SUFFIX
        file_path = os.path.join(folder_path, file_name)
        temp_file_path = file_path + ".part"

        with self._lock:
            connection = self._check_open()
            target = sqlite3.connect(temp_file_path)

            try:
                connection.backup(target)
            finally:
                target.close()

        os.replace(encode_path(temp_file_path), encode_path(file_path))

        backups = self.list_backups(folder_path)

        for old_file_path in backups[:max(len(backups) - max(keep, 1), 0)]:
            try:
                os.remove(encode_path(old_file_path))

            except OSError as error:
                log.add_debug("Cannot remove old backup %s: %s", (old_file_path, error))

        return file_path

    def restore(self, backup_file_path: str) -> None:
        """Replace everything in the database with what's in the backup.
        The current data is lost, so ask before calling this."""

        source = sqlite3.connect(f"file:{backup_file_path}?mode=ro", uri=True)

        try:
            try:
                tables = {row[0] for row in source.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                version = source.execute("PRAGMA user_version").fetchone()[0]

            except sqlite3.DatabaseError as error:
                raise DatabaseError(f"This file is not a Souldigger backup: {error}") from error

            if "people" not in tables or "path_rules" not in tables or version < 1:
                raise DatabaseError("This file is not a Souldigger backup")

            if version > SCHEMA_VERSION:
                raise DatabaseError("This backup is from a newer version of Souldigger")

            with self._lock:
                source.backup(self._check_open())

        finally:
            source.close()

        # An older backup is brought up to date
        self._migrate()


class Souldigger:
    """Core component: opens the database at start, closes it at quit, and
    does the hourly maintenance and the weekly backup."""

    __slots__ = ("db", "watcher", "_maintenance_timer_id", "_notified_locked_downloads", "_refused_uploads")

    def __init__(self):

        self.db = None
        self._maintenance_timer_id = None

        self._notified_locked_downloads = set()
        self._refused_uploads = set()
        self.watcher = None

        if "shares" in core.enabled_components:
            # Watcher of the shared folders (D-151)
            from pynicotine.sdwatcher import FolderWatcher
            self.watcher = FolderWatcher()

        for event_name, callback in (
            ("quit", self._quit),
            ("server-login", self._server_login),
            ("souldigger-download-finished", self._download_finished),
            ("souldigger-upload-finished", self._upload_finished),
            ("souldigger-upload-refused", self._upload_refused),
            ("start", self._start)
        ):
            events.connect(event_name, callback)

    # Being found by other Souldigger users (D-172, D-173) #

    PUBLIC_INTEREST = "souldigger"

    def _server_login(self, msg) -> None:

        if msg.success and config.sections["souldigger"]["public_interest"]:
            core.send_message_to_server(AddThingILike(self.PUBLIC_INTEREST))

    def set_public_interest(self, enabled: bool) -> None:
        """The public interest «souldigger», to find other users of Souldigger. Off by
        default (D-173): by default there is only the hidden marker."""

        config.sections["souldigger"]["public_interest"] = enabled
        config.write_configuration()

        if core.users is None or core.users.login_status == UserStatus.OFFLINE:
            return

        if enabled:
            core.send_message_to_server(AddThingILike(self.PUBLIC_INTEREST))

        elif self.PUBLIC_INTEREST not in config.sections["interests"]["likes"]:
            # Unless the person also likes it on their own
            core.send_message_to_server(RemoveThingILike(self.PUBLIC_INTEREST))

    def user_seen_with_marker(self, username: str) -> None:
        """Remember who uses Souldigger. The marker can be faked: it never gives
        access to anything (D-172)."""

        if self.db is not None and self.db.is_open:
            person = self.db.get_person(username)

            if person is None or not person["souldigger"]:
                self.db.mark_souldigger(username)

    def uses_souldigger(self, username: str) -> bool:

        if core.users is not None and username in core.users.souldigger_users:
            return True

        if self.db is None or not self.db.is_open:
            return False

        person = self.db.get_person(username)
        return person is not None and bool(person["souldigger"])

    @staticmethod
    def get_default_backup_folder() -> str:
        """Documents/Souldigger/Backups, or next to the data in the portable version."""

        if os.path.basename(os.path.dirname(config.data_folder_path)) == "portable":
            # Relative to the data folder, as the other folders, so moving the portable folder keeps it working
            return os.path.join("${NICOTINE_DATA_HOME}", "backups")

        home = os.path.expanduser("~")
        documents_path = os.path.join(home, "Documents")

        if sys.platform not in {"win32", "darwin"}:
            documents_path = os.environ.get("XDG_DOCUMENTS_DIR", documents_path)

        return os.path.join(documents_path, "Souldigger", _("Backups"))

    def get_backup_folder(self) -> str:
        """The folder name is translated, so it's saved the first time: changing
        the language later must not hide the copies already made."""

        folder_path = config.sections["souldigger"]["backup_folder"]
        is_portable = os.path.basename(os.path.dirname(config.data_folder_path)) == "portable"
        old_portable_end = os.path.join("portable", "data", "backups")

        if not folder_path or (is_portable and os.path.normpath(folder_path).endswith(old_portable_end)):
            # Also a portable copy saved with the absolute path of an older folder (PC review E5)
            folder_path = config.sections["souldigger"]["backup_folder"] = self.get_default_backup_folder()

        folder_path = folder_path.replace("${NICOTINE_DATA_HOME}", config.data_folder_path)
        return os.path.normpath(os.path.expandvars(folder_path))

    def _start(self) -> None:

        file_path = os.path.join(config.data_folder_path, DATABASE_FILE_NAME)
        self.db = SouldiggerDatabase(file_path)

        try:
            self.db.open()

        except (sqlite3.Error, DatabaseError, OSError) as error:
            log.add(_("Cannot open the Souldigger database %(path)s: %(error)s"),
                    {"path": file_path, "error": error})
            self.db = None
            return

        self._run_maintenance()
        self._maintenance_timer_id = events.schedule(
            delay=MAINTENANCE_INTERVAL, callback=self._run_maintenance, repeat=True)

    def _quit(self) -> None:

        events.cancel_scheduled(self._maintenance_timer_id)
        self._maintenance_timer_id = None

        if self.db is not None:
            self.db.close()
            self.db = None

    def _download_finished(self, username: str, virtual_path: str, local_path: str, size: int | None) -> None:
        """Every finished download goes to the history, which stays when
        Transferències is cleaned (D-100)."""

        if self.db is not None:
            self.db.add_transfer("down", username, virtual_path, "done", local_path=local_path, size=size)

    def _upload_finished(self, username: str, virtual_path: str, real_path: str, size: int | None) -> None:

        if self.db is None:
            return

        is_locked = core.shares is not None and any(
            real_path in core.shares.share_dbs.get(destination, {})
            for destination in ("buddy_files", "trusted_files")
        )

        self.db.add_transfer("up", username, virtual_path, "done", local_path=real_path, size=size, locked=is_locked)

        if not is_locked:
            return

        # «Accés una vegada» is spent when a download finishes. The rest of what was
        # queued still finishes (D-027).
        self.db.use_grant(username, real_path)

        # D-033: a discreet note in the activity center, once a day per person and folder
        folder_path = os.path.dirname(real_path)
        key = (username, folder_path, time.strftime("%Y-%m-%d"))

        if key not in self._notified_locked_downloads:
            self._notified_locked_downloads.add(key)
            data = {"user": username, "folder": os.path.basename(folder_path), "path": virtual_path}
            item_id = self.db.add_activity("locked_download", json.dumps(data))
            events.emit("souldigger-activity-added", item_id, "locked_download", data)

    def _upload_refused(self, username: str, virtual_path: str, real_path: str | None, size: int | None,
                        result: str, reason: str) -> None:
        """Uploads that didn't happen, for the history (D-336). A client can ask for the same file
        again and again: once a day per person and file is enough."""

        if self.db is None:
            return

        key = (username, virtual_path, result, time.strftime("%Y-%m-%d"))

        if key in self._refused_uploads:
            return

        self._refused_uploads.add(key)
        self.db.add_transfer("up", username, virtual_path, result, local_path=real_path, size=size,
                             locked=(reason == "locked"), reason=reason)

    def _run_maintenance(self) -> None:

        if self.db is None:
            return

        try:
            removed = self.db.clean_up()

        except sqlite3.Error as error:
            log.add_debug("Souldigger database cleaning failed: %s", error)
            removed = {}

        if removed.get("bans") and core.network_filter is not None:
            # Bans that expired (D-019) also leave the copy in the config file
            core.network_filter.sync_bans_with_database()

        if config.sections["souldigger"]["backup_weekly"] and self.is_backup_due():
            self.backup_now()

    def is_backup_due(self, now: float | None = None) -> bool:

        if now is None:
            now = time.time()

        backups = SouldiggerDatabase.list_backups(self.get_backup_folder())

        if not backups:
            return True

        try:
            last_backup_time = os.path.getmtime(encode_path(backups[-1]))

        except OSError:
            return True

        return now - last_backup_time >= BACKUP_INTERVAL

    def backup_now(self) -> str | None:
        """«Fes una còpia ara». Returns the path of the copy, or None if it failed."""

        if self.db is None:
            return None

        folder_path = self.get_backup_folder()

        try:
            file_path = self.db.backup(folder_path, keep=config.sections["souldigger"]["backup_keep"])

        except (sqlite3.Error, OSError) as error:
            log.add(_("Cannot make a backup in %(path)s: %(error)s"), {"path": folder_path, "error": error})
            return None

        log.add_debug("Souldigger backup saved to %s", file_path)
        return file_path
