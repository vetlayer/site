"""Counts by day: opens of the home page and of each post, and lint runs. Nothing about who.

An open is counted in memory and written about once a minute, so many opens are one write, and no
page waits for the database or fails with it. What is counted is one of a few names the site
itself gives; nothing from a request is ever part of one.
"""

import re
import threading
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime

LINT_REPORT = "lint: report"
LINT_NO_REPORT = "lint: no report"

# Words in the user agents of programs that start theirs the way a browser does and still say what
# they are. "Cubot" is a make of phone.
_PROGRAM = re.compile(
    r"compatible;|(?<!cu)bot|crawl|spider|slurp|preview|headless|lighthouse|powershell",
    re.IGNORECASE,
)


def names_itself_a_program(user_agent: str | None) -> bool:
    """True unless the user agent looks like a browser's: every browser of today starts with
    "Mozilla/5.0", and most crawlers, link previews and tools do not, or add a word that says what
    they are. The text is looked at here and kept nowhere. A program that copies a browser's user
    agent passes."""
    if user_agent is None or not user_agent.startswith("Mozilla/5.0"):
        return True
    return _PROGRAM.search(user_agent) is not None


class Counts:
    def __init__(
        self, write: Callable[[list[tuple[str, str, int]]], None], clock: Callable[[], float]
    ) -> None:
        self._write = write
        self._clock = clock
        self._lock = threading.Lock()  # held for a moment, so a page never waits for a write
        self._writing = threading.Lock()  # held for a whole write
        self._waiting: Counter[tuple[str, str]] = Counter()

    def add(self, what: str) -> None:
        day = datetime.fromtimestamp(self._clock(), UTC).date().isoformat()
        with self._lock:
            self._waiting[day, what] += 1

    def flush(self) -> None:
        """Write what has been counted since the last time. When that fails, for whatever reason,
        keep it for the next time: the names are few, so what waits stays small. One write at a
        time, so the last one at shutdown also has what a write before it could not store."""
        with self._writing:
            with self._lock:
                taken, self._waiting = self._waiting, Counter()
            if not taken:
                return
            try:
                self._write([(day, what, n) for (day, what), n in taken.items()])
            except Exception:
                with self._lock:
                    self._waiting.update(taken)
