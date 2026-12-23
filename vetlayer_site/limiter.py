"""In-memory sliding-window rate limiting, per client key. Nothing is persisted."""

import ipaddress
import time
from collections import deque
from collections.abc import Callable, Sequence

DEFAULT_WINDOWS: tuple[tuple[float, int], ...] = ((60.0, 1), (3600.0, 60))
MAX_KEYS = 50_000
UNKNOWN = "unknown"


class SlidingWindowLimiter:
    """At most `limit` recorded requests per `span` seconds, for every (span, limit) window.

    `check(key)` returns 0.0 and records the request when it is allowed, otherwise the seconds
    to wait; a refused attempt is not recorded, so it never extends the wait.

    Memory: each key keeps only its last `max(limit)` timestamps. Keys live in a dict ordered by
    the time of their last recorded request, so expired keys are always at the front and the purge
    pops from the front until it meets a live key: its cost is the number of keys it drops, never
    a scan of the table. When the table is full after a purge, the least recently used key's
    last request decides: if it is still inside the SHORTEST window the new key is refused until
    it leaves that window (fail closed, so a flood of keys cannot grow the table), otherwise that
    key is evicted and the new key admitted. Eviction costs the evicted key only its longer-window
    counts, so one network cannot fill the table and lock every other visitor out for the length
    of the longest window.
    """

    def __init__(
        self,
        windows: Sequence[tuple[float, int]] = DEFAULT_WINDOWS,
        *,
        clock: Callable[[], float] = time.monotonic,
        max_keys: int = MAX_KEYS,
    ) -> None:
        if not windows or any(span <= 0 or limit < 1 for span, limit in windows):
            raise ValueError("windows must be non-empty (span > 0, limit >= 1)")
        if max_keys < 1:
            raise ValueError("max_keys must be at least 1")
        self._windows = tuple((float(span), int(limit)) for span, limit in windows)
        self._longest = max(span for span, _ in self._windows)
        self._shortest = min(span for span, _ in self._windows)
        self._keep = max(limit for _, limit in self._windows)
        self._clock = clock
        self._max_keys = max_keys
        self._hits: dict[str, deque[float]] = {}

    def __len__(self) -> int:
        return len(self._hits)

    def stored(self, key: str) -> int:
        """How many timestamps are held for `key` (for tests of the memory bound)."""
        return len(self._hits.get(key, ()))

    def _purge(self, now: float) -> None:
        cutoff = now - self._longest
        while self._hits:
            oldest = next(iter(self._hits))
            if self._hits[oldest][-1] > cutoff:
                break
            del self._hits[oldest]

    def check(self, key: str) -> float:
        now = self._clock()
        self._purge(now)
        stamps = self._hits.get(key)
        if stamps is None:
            if len(self._hits) >= self._max_keys:
                oldest = next(iter(self._hits))
                busy_until = self._hits[oldest][-1] + self._shortest
                if busy_until > now:
                    return busy_until - now  # even the idlest key is inside the short window
                del self._hits[oldest]  # it loses only its longer-window counts
            stamps = deque(maxlen=self._keep)
        wait = 0.0
        for span, limit in self._windows:
            if len(stamps) >= limit and stamps[-limit] > now - span:
                wait = max(wait, stamps[-limit] + span - now)
        if wait > 0:
            return wait
        stamps.append(now)
        self._hits.pop(key, None)
        self._hits[key] = stamps  # most recently used goes to the back
        return 0.0


def _address(text: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if not text:
        return None
    try:
        address = ipaddress.ip_address(text.strip().split("%", 1)[0])
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def client_key(peer: str | None, fly_client_ip: str | None, trust_fly: bool) -> str:
    """The key a request is limited under. The Fly header counts only when `trust_fly` is set;
    a missing or invalid address shares one "unknown" key. IPv6 is grouped by /64."""
    address = _address(fly_client_ip if trust_fly else peer)
    if address is None:
        return UNKNOWN
    if isinstance(address, ipaddress.IPv6Address):
        return str(ipaddress.ip_network(f"{address.exploded}/64", strict=False))
    return str(address)
