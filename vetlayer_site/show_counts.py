"""Show the counts, for the maintainer: `python -m vetlayer_site.show_counts [site.db]`.

It opens the file read-only and reads the one table `counts`. No route of the site shows them.
"""

import sqlite3
import sys
from pathlib import Path

DEFAULT_FILE = Path("/data/site.db")
DAYS = 14


def open_read_only(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True, timeout=5)


def lines(db: sqlite3.Connection) -> list[str]:
    rows = db.execute("select day, what, n from counts order by day, what").fetchall()
    if not rows:
        return ["Nothing counted yet."]
    days = sorted({day for day, _, _ in rows})[-DAYS:]
    recent = [row for row in rows if row[0] >= days[0]]
    totals: dict[str, int] = {}
    for _, what, n in rows:
        totals[what] = totals.get(what, 0) + n
    width = max(len(f"{n:,}") for n in totals.values())
    return [
        f"By day (UTC), the last {DAYS} days with a count",
        *(f"{day}  {n:>{width},}  {what}" for day, what, n in recent),
        "",
        f"In all, since {rows[0][0]}",
        *(f"{'':10}  {n:>{width},}  {what}" for what, n in sorted(totals.items())),
    ]


def main(args: list[str]) -> int:
    path = Path(args[0]) if args else DEFAULT_FILE
    try:
        db = open_read_only(path)
        try:
            text = lines(db)
        finally:
            db.close()
    except sqlite3.Error as err:
        sys.stderr.write(f"Could not read the counts in {path}: {err}\n")
        return 1
    sys.stdout.write("\n".join(text) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
