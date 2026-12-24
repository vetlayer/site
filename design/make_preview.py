"""Render design/preview.html to vetlayer_site/static/preview.png, 1200 by 630.

Run it with the command in design/README.md. It needs the Playwright package and a Chromium
that Playwright has installed; it opens only the local file.
"""

import glob
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "design" / "preview.html"
TARGET = ROOT / "vetlayer_site" / "static" / "preview.png"


def browser_path() -> str | None:
    found = sorted(
        glob.glob(
            os.path.expanduser(
                "~/Library/Caches/ms-playwright/chromium_headless_shell-*/*/*headless*shell*"
            )
        )
        + glob.glob(
            os.path.expanduser("~/.cache/ms-playwright/chromium_headless_shell-*/*/*shell*")
        )
    )
    return found[-1] if found else None


with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=browser_path())
    page = browser.new_page(viewport={"width": 1200, "height": 630})
    page.goto(SOURCE.as_uri(), wait_until="networkidle")
    page.evaluate("document.fonts.ready")
    assert page.evaluate("document.fonts.check('800 16px \"Atkinson Hyperlegible Next\"')")
    page.screenshot(path=str(TARGET), clip={"x": 0, "y": 0, "width": 1200, "height": 630})
    browser.close()
print(f"wrote {TARGET} ({TARGET.stat().st_size} bytes)")
