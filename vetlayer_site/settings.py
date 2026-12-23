"""Site settings. Frozen; built once at startup."""

import os
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from vetlayer_site.guards import Refused, parse_badge_host

DEFAULT_CONTENT_DIR = Path(__file__).resolve().parent.parent / "content"
DEFAULT_DATA_DIR = Path("data")
DEFAULT_MAX_CONCURRENT = 2
DEFAULT_MAX_STORE_BYTES = 500 * 1024 * 1024


BADGE_HOSTS_VAR = "VETLAYER_SITE_BADGE_HOSTS"


def normalise_badge_hosts(entries: Iterable[str]) -> frozenset[str]:
    """Each entry as /lint stores a host. An invalid one is a ValueError naming it."""
    if isinstance(entries, str):
        raise ValueError(f"{BADGE_HOSTS_VAR}: expected a collection of hosts, not one string")
    hosts = set()
    for entry in entries:
        try:
            hosts.add(parse_badge_host(entry))
        except Refused:
            raise ValueError(
                f"{BADGE_HOSTS_VAR}: {entry!r} is not a bare host name or IP address "
                "(no scheme, port, path or user name)"
            ) from None
    return frozenset(hosts)


def split_badge_hosts(text: str) -> list[str]:
    """The entries of the variable: separated by commas and/or whitespace."""
    return [part for part in re.split(r"[,\s]+", text) if part]


@dataclass(frozen=True)
class Settings:
    content_dir: Path
    trust_fly_client_ip: bool = False
    data_dir: Path = DEFAULT_DATA_DIR
    max_concurrent: int = DEFAULT_MAX_CONCURRENT
    max_store_bytes: int = DEFAULT_MAX_STORE_BYTES
    # Hosts that have a badge. Whatever is given is normalised here, so there is one path.
    badge_hosts: frozenset[str] = field(default_factory=frozenset)

    def __post_init__(self) -> None:
        object.__setattr__(self, "badge_hosts", normalise_badge_hosts(self.badge_hosts))

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ
        content = env.get("VETLAYER_SITE_CONTENT_DIR")
        data = env.get("VETLAYER_SITE_DATA_DIR")
        return cls(
            content_dir=Path(content) if content else DEFAULT_CONTENT_DIR,
            trust_fly_client_ip=env.get("VETLAYER_SITE_TRUST_FLY_CLIENT_IP") == "1",
            data_dir=Path(data) if data else DEFAULT_DATA_DIR,
            max_concurrent=int(env.get("VETLAYER_SITE_MAX_CONCURRENT") or DEFAULT_MAX_CONCURRENT),
            max_store_bytes=int(
                env.get("VETLAYER_SITE_MAX_STORE_BYTES") or DEFAULT_MAX_STORE_BYTES
            ),
            badge_hosts=frozenset(split_badge_hosts(env.get(BADGE_HOSTS_VAR) or "")),
        )
