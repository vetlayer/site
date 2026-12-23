"""Test-only entry point: DNS rebinding. The lookup before the lint says "public address"; the
connection later goes to wherever the name really points (here: loopback via /etc/hosts)."""

import sys

from vetlayer_site import guards, lint_child

guards._getaddrinfo = lambda host, port: [(2, 1, 6, "", ("93.184.216.34", port))]
sys.exit(lint_child.main())
