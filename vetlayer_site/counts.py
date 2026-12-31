"""Counts by day: opens of the home page and of each post, and lint runs. Nothing about who.

An open is counted in memory and written about once a minute, so many opens are one write, and no
page waits for the database or fails with it. What is counted is one of a few names the site
itself gives; nothing from a request is ever part of one.
"""

import re
import sqlite3
import threading
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime

LINT_REPORT = "lint: report"
LINT_NO_REPORT = "lint: no report"

# Words in the user agents of programs that say what they are: search crawlers, link previews,
# command-line tools. "Cubot" is a make of phone.
_PROGRAM = re.compile(
    r"(?<!cu)bot|crawl|spider|slurp|preview|facebookexternalhit|whatsapp/|curl|wget|python"
    r"|http-?client|headless",
    re.IGNORECASE,
)


def names_itself_a_program(user_agent: str | None) -> bool:
    """True for no user agent, and for one that names a crawler, a link preview or a tool. The
    text is looked at here and kept nowhere. A program that claims to be a browser passes."""
    return not user_agent or _PROGRAM.search(user_agent) is not None


class Counts:
    def __init__(
        self, write: Callable[[list[tuple[str, str, int]]], None], clock: Callable[[], float]
    ) -> None:
        self._write = write
        self._clock = clock
        self._lock = threading.Lock()
        self._waiting: Counter[tuple[str, str]] = Counter()

    def add(self, what: str) -> None:
        day = datetime.fromtimestamp(self._clock(), UTC).date().isoformat()
        with self._lock:
            self._waiting[day, what] += 1

    def flush(self) -> None:
        """Write what has been counted since the last time. When the database refuses, keep it for
        the next time: the names are few, so what waits stays small."""
        with self._lock:
            taken, self._waiting = self._waiting, Counter()
        if not taken:
            return
        try:
            self._write([(day, what, n) for (day, what), n in taken.items()])
        except sqlite3.Error:
            with self._lock:
                self._waiting.update(taken)
