"""Site settings. Frozen; built once at startup."""

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONTENT_DIR = Path(__file__).resolve().parent.parent / "content"


@dataclass(frozen=True)
class Settings:
    content_dir: Path

    @classmethod
    def from_env(cls) -> "Settings":
        raw = os.environ.get("VETLAYER_SITE_CONTENT_DIR")
        return cls(content_dir=Path(raw) if raw else DEFAULT_CONTENT_DIR)
