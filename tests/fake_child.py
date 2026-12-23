"""Test-only stand-in for the lint child. `python -I fake_child.py MODE [PIDFILE]`."""

import json
import os
import subprocess
import sys
import time

mode = sys.argv[1]
pidfile = sys.argv[2] if len(sys.argv) > 2 else None
raw = sys.stdin.read()


def note_pids(*pids):
    if pidfile:
        with open(pidfile, "w") as f:
            f.write(" ".join(str(p) for p in pids))


def say(obj):
    sys.stdout.write(json.dumps(obj))
    sys.stdout.flush()


REPORT = {
    "server": "bikeshop",
    "server_version": "1",
    "tools": [],
    "findings": [],
    "summary": {"tools": 0, "findings": 0, "critical": 0, "warning": 0, "info": 0},
}

if mode == "ok":
    say({"ok": True, "report": REPORT})
elif mode == "garbage":
    sys.stdout.write("this is not json")
elif mode == "crash":
    os._exit(3)
elif mode == "abort":
    os.abort()
elif mode == "empty":
    pass
elif mode == "huge":
    sys.stdout.write("x" * 3_000_000)
    sys.stdout.flush()
    time.sleep(30)
elif mode == "endless":
    note_pids(os.getpid())
    while True:
        sys.stdout.write("y" * 65536)
        sys.stdout.flush()
elif mode == "hang":
    note_pids(os.getpid())
    time.sleep(60)
elif mode == "grandchild":
    kid = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    note_pids(os.getpid(), kid.pid)
    time.sleep(60)
elif mode == "stderr-flood":
    sys.stderr.write("e" * 5_000_000)
    sys.stderr.flush()
    say({"ok": True, "report": REPORT})
elif mode == "env":
    say({"ok": False, "error": "env " + ",".join(sorted(os.environ))})
elif mode == "stdin":
    req = json.loads(raw)
    say({"ok": False, "error": f"keys {sorted(req)} argv {sys.argv[1:]}"})
elif mode == "refused":
    say(
        {
            "ok": False,
            "error": "That host does not have a public internet address.",
            "refused": True,
        }
    )
elif mode == "failed":
    say({"ok": False, "error": "No answer from https://a.example within 8s."})
elif mode == "bad-sentence":
    say({"ok": False, "error": "x\x1b[31m" + "y" * 1000})
elif mode == "error-not-string":
    say({"ok": False, "error": {"a": 1}})
elif mode == "bad-report":
    say({"ok": True, "report": {"server": 5}})
elif mode == "extra-report-field":
    say({"ok": True, "report": dict(REPORT, surprise=1)})
elif mode == "no-report":
    say({"ok": True})
elif mode == "not-an-object":
    say([1, 2])
elif mode == "ok-flag-string":
    say({"ok": "yes", "report": REPORT})
elif mode == "deep":
    sys.stdout.write("[" * 200000)
elif mode == "ok-then-crash":
    say({"ok": True, "report": REPORT})
    sys.stdout.flush()
    os._exit(7)
elif mode == "control-sentence":
    say({"ok": False, "error": "short\x1b[31m text"})
elif mode == "count":
    with open(pidfile, "a") as f:
        f.write("run\n")
    say({"ok": True, "report": REPORT})
elif mode == "count-crash":
    with open(pidfile, "a") as f:
        f.write("run\n")
    os._exit(3)
elif mode == "bigname":
    big = dict(REPORT, server=os.urandom(480_000).hex())
    say({"ok": True, "report": big})
