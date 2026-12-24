"""The example report: worked out from the bike shop's saved tool list, served without a run."""

import asyncio
import json
import socket
import sqlite3
import subprocess
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.test_app import assert_security_headers
from tests.test_layout import links
from vetlayer_site.app import create_app
from vetlayer_site.example import EXAMPLE_FILE, load_example, number_word
from vetlayer_site.settings import Settings

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def example():
    return load_example()


def test_the_saved_list_is_inside_the_package_folder():
    assert EXAMPLE_FILE == ROOT / "vetlayer_site" / "example_data" / "bikeshop.json"
    assert json.loads(EXAMPLE_FILE.read_text())["server_name"] == "bikeshop"


def test_the_saved_list_ships_in_the_wheel(tmp_path):
    out = tmp_path / "wheel"
    out.mkdir()
    subprocess.run(
        ["uv", "build", "--wheel", "--out-dir", str(out), str(ROOT)],
        check=True,
        capture_output=True,
    )
    (wheel,) = out.glob("*.whl")
    assert "vetlayer_site/example_data/bikeshop.json" in zipfile.ZipFile(wheel).namelist()


def test_the_counts_are_worked_out_from_the_report(example):
    assert example.server == "bikeshop"
    assert (example.tools, example.critical, example.warning) == (9, 5, 21)
    assert example.r9_tools == 4
    assert example.report.summary.tools == 9


EXPECTED = {
    "R1": ("critical", "The whole surface"),
    "R2": ("clean", "No findings"),
    "R3": ("clean", "No findings"),
    "R4": ("warning", "1 pair"),
    "R5": ("warning", "9 tools"),
    "R6": ("warning", "4 tools"),
    "R7": ("warning", "3 tools"),
    "R9": ("critical", "4 tools"),
    "R11": ("warning", "4 tools"),
}


def test_per_rule_results_cover_exactly_the_rules_the_linter_ran(example):
    from vetlayer.rules import RULES

    assert set(example.results) == {r.id for r in RULES}
    assert {k: (v.severity, v.where) for k, v in example.results.items()} == EXPECTED


def test_the_card_is_the_delete_ticket_r9_finding(example):
    card = example.card
    assert (card.rule, card.severity, card.tool) == ("R9", "critical", "delete_ticket")
    assert card.title == "Every write proposes, then confirms, then executes"
    assert card.description == "Delete ticket."
    assert card.parameters == ("ticket_id",)
    assert card.required == ("ticket_id",)
    assert card.fix == (
        "Add a confirmation token parameter or a sibling propose/confirm tool, "
        "so it runs only after a person approves."
    )


def _write(tmp_path, tools, name="shop"):
    path = tmp_path / "list.json"
    path.write_text(json.dumps({"server_name": name, "tools": tools}))
    return path


def tool(name, description, props=None, required=()):
    schema = {"type": "object", "properties": props or {}, "required": list(required)}
    return {"name": name, "description": description, "inputSchema": schema}


LONG = (
    "Reads one ticket by its number and returns its status and notes. Use it when you already "
    "know the number; use list_tickets to search when you do not, and not to change a ticket."
)


def test_the_numbers_follow_the_file_given_not_the_bike_shop(tmp_path):
    other = load_example(
        _write(
            tmp_path,
            [tool("delete_thing", "Delete.", {"id": {"type": "string"}}, ["id"]),
             tool("show_thing", LONG)],
            name="other",
        )
    )  # fmt: skip
    assert other.server == "other"
    assert other.tools == 2
    assert other.r9_tools == 1
    assert other.card.tool == "delete_thing" and other.card.parameters == ("id",)
    assert other.results["R9"].where == "1 tool"
    assert other.results["R1"].severity == "clean"


TRICKY = [
    tool("get_ticket", LONG),
    tool("fetch_ticket", LONG),
    tool("read_ticket", LONG),
    tool("show_thing", ""),
    tool("make_thing", "Make."),
    tool(
        "tune_thing",
        LONG,
        {
            "a": {"type": "object", "additionalProperties": True, "description": "x"},
            "b": {"type": "object", "additionalProperties": True, "description": "x"},
        },
    ),
]


def test_counting_tells_tools_from_findings_and_pairs_and_takes_the_worst(tmp_path):
    other = load_example(_write(tmp_path, TRICKY, name="other"))
    r6 = [f for f in other.report.findings if f.rule == "R6"]
    r4 = [f for f in other.report.findings if f.rule == "R4"]
    assert len(r6) == 2 and len({f.tool for f in r6}) == 1
    assert other.results["R6"].where == "1 tool"  # tools, not findings
    assert len(r4) > len({f.tool for f in r4})
    assert other.results["R4"].where == f"{len(r4)} pairs"  # pairs, not tools
    assert (other.results["R5"].severity, other.results["R5"].where) == (
        "critical",
        "2 tools",
    )  # one empty, one thin: the worst


def test_a_list_with_no_finding_is_clean_everywhere(tmp_path):
    clean = load_example(_write(tmp_path, [tool("show_thing", LONG)], name="calm"))
    assert (clean.critical, clean.warning, clean.r9_tools) == (0, 0, 0)
    assert all(r == ("clean", "No findings") for r in
               ((v.severity, v.where) for v in clean.results.values()))  # fmt: skip
    assert clean.card is None


def test_the_rules_page_follows_the_example_it_is_given(content_dir, data_dir, tmp_path):
    other = _write(tmp_path, TRICKY, name="other")
    app = create_app(Settings(content_dir=content_dir, data_dir=data_dir), example_file=other)
    html = TestClient(app).get("/rules").text
    for rid, (severity, where) in {
        "r6": ("Warning", "1 tool"),
        "r5": ("Critical", "2 tools"),
        "r4": ("Warning", "6 pairs"),
        "r1": ("Clean", "No findings"),
    }.items():
        article = html[html.index(f'id="{rid}"') :].split("</article>")[0]
        assert f'<a href="/example">{where}</a>' in article, rid
        assert f"{severity}</span><a" in article, rid
    assert "The whole surface" not in html and "9 tools" not in html


def test_the_fix_has_a_capital_and_a_full_stop(tmp_path):
    from vetlayer_site.example import fix_sentence

    assert fix_sentence("do it") == "Do it."
    assert fix_sentence("do it.") == "Do it."
    assert fix_sentence(" add a thing ") == "Add a thing."
    # the text is not split at a colon any more: it is the finding's `fix` field, whole
    assert fix_sentence("what: do it") == "What: do it."
    assert fix_sentence("add: a thing") == "Add: a thing."


def test_the_card_fix_is_the_findings_fix_field_not_its_message(example):
    found = next(f for f in example.report.findings if f.rule == "R9" and f.tool == "delete_ticket")
    assert ":" in found.message and found.message != found.fix
    assert example.card.fix == found.fix[:1].upper() + found.fix[1:] + "."


def test_the_card_reads_the_top_level_findings_only(example):
    assert all(not hasattr(t, "findings") for t in example.report.tools)


@pytest.mark.parametrize(
    ("n", "word"),
    [(1, "one"), (2, "two"), (3, "three"), (4, "four"), (5, "five"), (6, "six"), (7, "seven"),
     (8, "eight"), (9, "nine"), (0, "0"), (10, "10"), (139, "139")],
)  # fmt: skip
def test_numbers_one_to_nine_are_words_and_others_numerals(n, word):
    assert number_word(n) == word


# ---------------------------------------------------------------- the route


def test_example_is_200_with_the_layout_and_the_reports_sections(client, example):
    r = client.get("/example")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert "bikeshop" in r.text
    assert 'class="mast"' in r.text and "/static/site.css" in r.text
    assert r.text.count('<section class="closing pine">') == 1
    assert "Anyone with this link" not in r.text and "kept for up to" not in r.text
    assert 'name="report"' not in r.text
    assert_security_headers(r)


def test_example_is_indexable_and_cacheable_unlike_a_stored_report(client):
    r = client.get("/example")
    assert "x-robots-tag" not in r.headers
    assert "no-store" not in r.headers.get("cache-control", "")


def test_example_is_the_same_page_every_time(client):
    assert client.get("/example").text == client.get("/example").text


def test_example_runs_nothing_and_stores_nothing(content_dir, data_dir, monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("the example page must not touch the network or start a child")

    for target in (
        (socket.socket, "connect"),
        (subprocess, "Popen"),
        (subprocess, "run"),
        (asyncio, "create_subprocess_exec"),
        (asyncio, "create_subprocess_shell"),
    ):
        monkeypatch.setattr(*target, refuse)
    # patched before startup too: building the app must not run or connect either
    app = create_app(Settings(content_dir=content_dir, data_dir=data_dir))
    client = TestClient(app, raise_server_exceptions=False)
    r = client.get("/example")
    assert r.status_code == 200
    with sqlite3.connect(data_dir / "site.db") as conn:
        assert conn.execute("select count(*) from reports").fetchone() == (0,)


def test_example_works_with_a_locked_database(content_dir, data_dir):
    app = create_app(Settings(content_dir=content_dir, data_dir=data_dir), db_timeout_s=0.2)
    client = TestClient(app, raise_server_exceptions=False)
    lock = sqlite3.connect(data_dir / "site.db", isolation_level=None)
    lock.execute("begin exclusive")
    try:
        assert client.get("/example").status_code == 200
    finally:
        lock.close()


def test_example_works_with_a_broken_database(content_dir, data_dir, monkeypatch):
    app = create_app(Settings(content_dir=content_dir, data_dir=data_dir))
    client = TestClient(app, raise_server_exceptions=False)

    def broken(*a, **k):
        raise sqlite3.OperationalError("disk I/O error")

    for name in ("get", "put", "ping", "purge", "latest_critical"):
        monkeypatch.setattr(app.state.storage, name, broken)
    assert client.get("/example").status_code == 200


def test_nothing_from_the_request_is_echoed(client):
    r = client.get("/example?url=https://hunter2.example/&header_value=hunter2", headers={
        "Authorization": "Bearer hunter2", "X-API-Key": "hunter2", "Cookie": "a=hunter2"})  # fmt: skip
    assert r.status_code == 200
    assert "hunter2" not in r.text
    assert "hunter2" not in "".join(f"{k}{v}" for k, v in r.headers.items())


def test_example_only_answers_get(client):
    assert client.post("/example").status_code == 405


def test_the_header_links_to_it_and_it_is_not_a_stored_page(client):
    anchors = [a for a in links(client.get("/").text) if a[0] == "header"]
    assert ("header", {"href": "/example"}, "Example report") in [
        (r, {"href": a["href"]}, t.strip()) for r, a, t in anchors
    ]


def test_the_r9_sentence_is_the_tools_own_lead_for_the_bike_shop(example):
    from vetlayer.summary import summarize

    assert (
        example.r9_sentence
        == "Four of bikeshop’s nine tools look like writes with no confirmation step."
    )
    # the bike shop starts with R9, so the tool's own lead is the same sentence
    assert summarize(example.report, server=example.server).lead == example.r9_sentence


def test_the_r9_sentence_comes_from_the_tools_wording_table_in_all_three_forms(tmp_path):
    from vetlayer.summary import WORDING

    one = load_example(
        _write(tmp_path, [tool("delete_thing", "Delete.", {"id": {"type": "string"}}, ["id"]),
                          tool("show_thing", LONG)], name="other")
    )  # fmt: skip
    assert one.r9_sentence == WORDING["R9"].lead_one.format(K="One", s="other", N="two")
    assert (
        one.r9_sentence == "One of other’s two tools looks like a write with no confirmation step."
    )
    only = load_example(_write(tmp_path, [tool("delete_thing", "Delete.", {}, [])], name="solo"))
    assert only.r9_sentence == WORDING["R9"].lead_only.format(S="Solo")
    clean = load_example(_write(tmp_path, [tool("show_thing", LONG)], name="calm"))
    assert clean.r9_sentence is None


def test_the_r5_step_asks_for_fuller_descriptions(client):
    html = client.get("/example").text
    assert "Write fuller descriptions for 9 tools" in html
    assert "Say when to use each tool" not in html
