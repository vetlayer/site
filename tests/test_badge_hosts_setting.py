"""The badge_hosts setting: which hosts have a badge. One normalizer, as /lint stores a host."""

import dataclasses
from pathlib import Path

import pytest

from vetlayer_site.app import create_app
from vetlayer_site.settings import Settings

VAR = "VETLAYER_SITE_BADGE_HOSTS"


def from_env(monkeypatch, value):
    monkeypatch.setenv("VETLAYER_SITE_CONTENT_DIR", "/nonexistent")
    if value is None:
        monkeypatch.delenv(VAR, raising=False)
    else:
        monkeypatch.setenv(VAR, value)
    return Settings.from_env()


def test_empty_by_default_and_for_empty_or_blank_text(monkeypatch):
    assert Settings(content_dir=Path("x")).badge_hosts == frozenset()
    assert from_env(monkeypatch, None).badge_hosts == frozenset()
    assert from_env(monkeypatch, "").badge_hosts == frozenset()
    assert from_env(monkeypatch, " \t\n ,, , ").badge_hosts == frozenset()


def test_commas_and_whitespace_separate_and_each_host_is_normalized_as_lint_stores_it(
    monkeypatch,
):
    got = from_env(
        monkeypatch,
        "Shop.EXAMPLE, xn--bcher-kva.example\n203.0.113.5,[2001:DB8:0:0::1]  2001:db8::2",
    ).badge_hosts
    assert got == {
        "shop.example",
        "xn--bcher-kva.example",
        "203.0.113.5",
        "2001:db8::1",
        "2001:db8::2",
    }
    assert isinstance(got, frozenset)


def test_the_same_host_spelled_two_ways_is_one_entry(monkeypatch):
    assert from_env(monkeypatch, "Shop.example shop.EXAMPLE").badge_hosts == {"shop.example"}


@pytest.mark.parametrize(
    "bad",
    [
        "shop.example:8443",
        "https://shop.example",
        "shop.example/mcp",
        "user@shop.example",
        "shop.example.",
        "bücher.example",
        "bad_host.example",
        "12345",
        "a" * 64 + ".example",
        "[::1",
        "-x.example",
    ],
)
def test_an_invalid_entry_stops_startup_naming_the_entry_and_the_variable(monkeypatch, bad):
    with pytest.raises(ValueError) as err:
        from_env(monkeypatch, f"good.example, {bad}")
    assert VAR in str(err.value)
    assert repr(bad)[1:-1] in str(err.value) or bad in str(err.value)


def test_building_settings_directly_normalizes_and_validates_too(content_dir, data_dir):
    s = Settings(content_dir=content_dir, badge_hosts=["Shop.Example", "[2001:DB8::1]"])
    assert s.badge_hosts == frozenset({"shop.example", "2001:db8::1"})
    with pytest.raises(ValueError, match=VAR):
        Settings(content_dir=content_dir, badge_hosts={"shop.example:1"})
    with pytest.raises(ValueError, match=VAR):
        Settings(content_dir=content_dir, badge_hosts="shop.example")  # a bare string, not a set
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.badge_hosts = frozenset()  # type: ignore[misc]
    app = create_app(
        Settings(content_dir=content_dir, data_dir=data_dir, badge_hosts={"A.example"})
    )
    assert app.state.settings.badge_hosts == frozenset({"a.example"})
