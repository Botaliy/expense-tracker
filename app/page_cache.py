"""Rendered pages kept until the data changes.

The dashboard takes a few hundred ms to build on the server, and nothing in
it changes until something is written. So the page is kept, keyed by what it
shows, and thrown away as soon as any write reaches the database: every
statement that isn't a read bumps the data version, and so does the commit
after it (a page built between the two may still have read the old data).

Writes from other processes (scripts/) don't reach the counter: TTL is the
backstop for them. The key includes the day, so pages "about today" don't
outlive it.
"""

import threading
import time
from collections import OrderedDict
from collections.abc import Hashable

from sqlalchemy import Engine, event

TTL_SECONDS = 300
MAX_PAGES = 16
_READS = ("SELECT", "PRAGMA", "EXPLAIN")

_lock = threading.Lock()
_version = 0
_pages: OrderedDict[Hashable, tuple[int, float, bytes]] = OrderedDict()


def version() -> int:
    return _version


def _bump() -> None:
    global _version
    with _lock:
        _version += 1
        _pages.clear()


@event.listens_for(Engine, "before_cursor_execute")
def _on_statement(conn, _cursor, statement, _params, _context, _many) -> None:
    if not statement.lstrip().upper().startswith(_READS):
        conn.info["wrote"] = True
        _bump()


@event.listens_for(Engine, "commit")
def _on_commit(conn) -> None:
    if conn.info.pop("wrote", False):
        _bump()


@event.listens_for(Engine, "rollback")
def _on_rollback(conn) -> None:
    conn.info.pop("wrote", None)


def get(key: Hashable) -> bytes | None:
    with _lock:
        entry = _pages.get(key)
        if entry is None:
            return None
        built_at_version, built_at, body = entry
        if built_at_version != _version or time.monotonic() - built_at > TTL_SECONDS:
            del _pages[key]
            return None
        _pages.move_to_end(key)
        return body


def put(key: Hashable, built_at_version: int, body: bytes) -> None:
    """Keep a page built from data as of ``built_at_version`` (taken before building it)."""
    with _lock:
        if built_at_version != _version:
            return
        _pages[key] = (built_at_version, time.monotonic(), body)
        _pages.move_to_end(key)
        while len(_pages) > MAX_PAGES:
            _pages.popitem(last=False)
