import pytest

from vetlayer_site import limiter
from vetlayer_site.limiter import SlidingWindowLimiter, client_key


class Clock:
    def __init__(self, now: float = 1000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


# ---------------------------------------------------------------- refusals first


def test_second_request_inside_a_minute_is_refused_with_the_wait():
    clock = Clock()
    lim = SlidingWindowLimiter(clock=clock)
    assert lim.check("a") == 0
    clock.now += 20
    assert lim.check("a") == pytest.approx(40)


def test_wait_shrinks_as_time_passes_and_ends_at_the_window():
    clock = Clock()
    lim = SlidingWindowLimiter(clock=clock)
    lim.check("a")
    clock.now += 59.5
    assert lim.check("a") == pytest.approx(0.5)
    clock.now += 0.5
    assert lim.check("a") == 0


def test_a_refused_attempt_is_not_recorded_and_does_not_extend_the_wait():
    clock = Clock()
    lim = SlidingWindowLimiter(clock=clock)
    lim.check("a")
    for _ in range(50):
        clock.now += 1
        assert lim.check("a") > 0
    clock.now += 10  # 60 seconds after the one recorded request
    assert lim.check("a") == 0


def test_the_longer_window_refuses_when_the_short_one_would_allow():
    clock = Clock()
    lim = SlidingWindowLimiter(windows=((1.0, 2), (10.0, 3)), clock=clock)
    for _ in range(3):
        assert lim.check("a") == 0
        clock.now += 1.0
    # three requests in the last 3 seconds; the 10 second window is full
    assert lim.check("a") == pytest.approx(10 - 3)
    clock.now += 7
    assert lim.check("a") == 0


def test_the_wait_is_the_longest_of_the_windows():
    clock = Clock()
    lim = SlidingWindowLimiter(windows=((5.0, 1), (100.0, 2)), clock=clock)
    assert lim.check("a") == 0
    clock.now += 5
    assert lim.check("a") == 0
    # short window allows again after 5 s but the long one is full until the first ages out
    clock.now += 5
    assert lim.check("a") == pytest.approx(100 - 10)


def test_both_windows_refusing_gives_the_longer_wait():
    clock = Clock()
    lim = SlidingWindowLimiter(windows=((60.0, 1), (100.0, 2)), clock=clock)
    assert lim.check("a") == 0  # t=0
    clock.now += 60
    assert lim.check("a") == 0  # t=60
    clock.now += 10
    # t=70: the minute window waits 50 s, the 100 s window waits 30 s
    assert lim.check("a") == pytest.approx(50)


def test_keys_are_independent():
    clock = Clock()
    lim = SlidingWindowLimiter(clock=clock)
    assert lim.check("a") == 0
    assert lim.check("b") == 0
    assert lim.check("a") > 0
    assert lim.check("b") > 0


def test_default_windows_are_one_a_minute_and_sixty_an_hour():
    assert limiter.DEFAULT_WINDOWS == ((60.0, 1), (3600.0, 60))
    assert limiter.MAX_KEYS == 50_000


@pytest.mark.parametrize(
    "kwargs",
    [
        {"windows": ()},
        {"windows": ((0.0, 1),)},
        {"windows": ((-1.0, 1),)},
        {"windows": ((60.0, 0),)},
        {"max_keys": 0},
    ],
)
def test_bad_configuration_is_refused(kwargs):
    with pytest.raises(ValueError):
        SlidingWindowLimiter(**kwargs)


# ---------------------------------------------------------------- memory bounds


def test_expired_keys_are_dropped_without_being_touched_again():
    clock = Clock()
    lim = SlidingWindowLimiter(clock=clock)
    for i in range(100):
        lim.check(f"k{i}")
    assert len(lim) == 100
    clock.now += 3601
    lim.check("fresh")
    assert len(lim) == 1


def test_keys_inside_the_longest_window_are_kept():
    clock = Clock()
    lim = SlidingWindowLimiter(clock=clock)
    lim.check("old")
    clock.now += 3000
    lim.check("new")
    assert len(lim) == 2
    clock.now += 700  # "old" is now 3700 s old, "new" 700 s
    lim.check("newer")
    assert len(lim) == 2


def test_timestamps_per_key_are_bounded():
    clock = Clock()
    lim = SlidingWindowLimiter(clock=clock)
    for _ in range(500):  # one request every 61 s, forever: the key is never idle
        assert lim.check("a") == 0
        clock.now += 61
    assert lim.stored("a") == 60


def test_purge_follows_the_last_recorded_request_not_first_seen_order():
    clock = Clock()
    lim = SlidingWindowLimiter(clock=clock)
    lim.check("a")  # t=0
    clock.now += 100
    lim.check("b")  # t=100
    clock.now += 100
    lim.check("a")  # t=200: allowed, and moves to the back
    clock.now += 3550  # t=3750: b is 3650 s old, a only 3550
    lim.check("c")
    assert len(lim) == 2  # a and c; b was purged


def test_full_table_of_recent_keys_refuses_a_new_key_with_the_wait():
    clock = Clock()
    lim = SlidingWindowLimiter(clock=clock, max_keys=2)
    lim.check("a")  # t=0
    clock.now += 20
    lim.check("b")  # t=20
    # full, and the least recently used key (a) is inside the 60 s window until t=60
    assert lim.check("c") == pytest.approx(40)
    assert len(lim) == 2
    assert lim.stored("c") == 0


def test_full_table_still_serves_existing_keys():
    clock = Clock()
    lim = SlidingWindowLimiter(clock=clock, max_keys=3)
    for key in ("a", "b", "c"):
        assert lim.check(key) == 0
    assert lim.check("d") == pytest.approx(60)
    assert len(lim) == 3
    clock.now += 61
    assert lim.check("a") == 0


def test_full_table_evicts_the_least_recently_used_key_once_it_left_the_short_window():
    clock = Clock()
    lim = SlidingWindowLimiter(clock=clock, max_keys=2)
    lim.check("a")  # t=0
    clock.now += 100
    lim.check("b")  # t=100
    assert lim.check("c") == 0  # a's last request is 100 s old: evicted, c admitted
    assert len(lim) == 2
    assert lim.stored("a") == 0  # the evicted key lost its hourly count
    assert lim.stored("b") == 1 and lim.stored("c") == 1


def test_eviction_is_in_least_recently_used_order():
    clock = Clock()
    lim = SlidingWindowLimiter(clock=clock, max_keys=2)
    lim.check("a")  # t=0
    clock.now += 100
    lim.check("b")  # t=100
    clock.now += 100
    lim.check("a")  # t=200: a is now the most recently used
    clock.now += 100
    assert lim.check("c") == 0  # t=300: b (t=100) goes, a stays
    assert lim.stored("b") == 0 and lim.stored("a") == 2


def test_one_ipv6_slash_48_cannot_lock_everyone_else_out():
    clock = Clock(0.0)
    lim = SlidingWindowLimiter(clock=clock)
    assert limiter.MAX_KEYS == 50_000
    for i in range(50_000):  # 50,000 distinct /64s of one /48, over 50 seconds
        clock.now = i / 1000
        key = client_key(f"2001:db8:1:{i:x}::1", None, False)
        assert lim.check(key) == 0
    assert len(lim) == 50_000
    clock.now = 50.0
    assert lim.check("192.0.2.1") == pytest.approx(10)  # still inside the short window
    clock.now = 60.0
    assert lim.check("192.0.2.1") == 0  # the oldest key is out of it: evicted, visitor admitted
    assert len(lim) == 50_000
    assert lim.check("192.0.2.1") > 0  # and is itself limited as usual


def test_full_table_purges_before_refusing():
    clock = Clock()
    lim = SlidingWindowLimiter(clock=clock, max_keys=2)
    lim.check("a")
    lim.check("b")
    clock.now += 4000
    assert lim.check("c") == 0


def test_a_refused_new_key_does_not_displace_anything():
    clock = Clock()
    lim = SlidingWindowLimiter(clock=clock, max_keys=1)
    lim.check("a")
    assert lim.check("b") > 0
    assert lim.check("b") > 0
    assert len(lim) == 1


def test_default_clock_is_monotonic():
    lim = SlidingWindowLimiter()
    assert lim.check("a") == 0
    assert lim.check("a") > 0


# ---------------------------------------------------------------- client_key


@pytest.mark.parametrize(
    ("peer", "fly", "trust", "expected"),
    [
        # untrusted: the header is ignored, even a valid one
        ("1.2.3.4", None, False, "1.2.3.4"),
        ("1.2.3.4", "5.6.7.8", False, "1.2.3.4"),
        ("1.2.3.4", "garbage", False, "1.2.3.4"),
        # trusted: the header decides
        ("10.0.0.1", "5.6.7.8", True, "5.6.7.8"),
        ("10.0.0.1", " 5.6.7.8 ", True, "5.6.7.8"),
        # trusted but unusable header: one shared key, never the peer
        ("10.0.0.1", None, True, "unknown"),
        ("10.0.0.1", "", True, "unknown"),
        ("10.0.0.1", "garbage", True, "unknown"),
        ("10.0.0.1", "5.6.7.8, 9.9.9.9", True, "unknown"),
        ("10.0.0.1", "5.6.7.8:443", True, "unknown"),
        ("10.0.0.1", "999.1.1.1", True, "unknown"),
        ("10.0.0.1", "[2001:db8::1]", True, "unknown"),
        # no usable peer
        (None, None, False, "unknown"),
        ("", None, False, "unknown"),
        ("garbage", None, False, "unknown"),
        ("1.2.3", None, False, "unknown"),
        (None, "5.6.7.8", False, "unknown"),
        # IPv6 is grouped by /64
        ("2001:db8:1:2:aaaa:bbbb:cccc:dddd", None, False, "2001:db8:1:2::/64"),
        ("2001:db8:1:2::1", None, False, "2001:db8:1:2::/64"),
        ("2001:DB8:1:2:ffff:ffff:ffff:ffff", None, False, "2001:db8:1:2::/64"),
        ("2001:db8:1:3::1", None, False, "2001:db8:1:3::/64"),
        ("fe80::1%eth0", None, False, "fe80::/64"),
        ("10.0.0.1", "2001:db8:1:2::9", True, "2001:db8:1:2::/64"),
        # IPv4-mapped IPv6 counts as its IPv4
        ("::ffff:1.2.3.4", None, False, "1.2.3.4"),
        ("::ffff:102:304", None, False, "1.2.3.4"),
        ("10.0.0.1", "::ffff:5.6.7.8", True, "5.6.7.8"),
    ],
)
def test_client_key(peer, fly, trust, expected):
    assert client_key(peer, fly, trust) == expected


def test_invalid_header_text_never_becomes_a_key():
    key = client_key("10.0.0.1", "evil header hunter2", True)
    assert key == "unknown"
