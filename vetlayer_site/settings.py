"""Site settings. Frozen; built once at startup."""

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONTENT_DIR = Path(__file__).resolve().parent.parent / "content"
DEFAULT_DATA_DIR = Path("data")
DEFAULT_MAX_CONCURRENT = 2
DEFAULT_MAX_STORE_BYTES = 500 * 1024 * 1024


@dataclass(frozen=True)
class Settings:
    content_dir: Path
    trust_fly_client_ip: bool = False
    data_dir: Path = DEFAULT_DATA_DIR
    max_concurrent: int = DEFAULT_MAX_CONCURRENT
    max_store_bytes: int = DEFAULT_MAX_STORE_BYTES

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
        )
