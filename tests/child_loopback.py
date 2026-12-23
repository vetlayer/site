"""Test-only entry point: the real child, with loopback allowed.

The shipped child refuses loopback addresses. This script lives under tests/ and is never
installed; it widens `is_public_address` for 127.0.0.1 and ::1 and then runs the same main.
"""

import sys

from vetlayer_site import guards, lint_child

_real = guards.is_public_address
guards.is_public_address = lambda text: text in ("127.0.0.1", "::1") or _real(text)
sys.exit(lint_child.main())
