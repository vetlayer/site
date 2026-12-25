"""The sentences design/README.md lists under "Wording that stays as it is" are still served,
word for word, by the real routes."""

import html as htmllib
import re
from pathlib import Path

import pytest

from tests.test_lint_form import form_state, saying
from tests.test_lint_routes import clocks, lint, make, report_id  # noqa: F401
from vetlayer_site import guards, lint_child
from vetlayer_site.app import RATE_LIMITED, URL_SENTENCE

# ruff: noqa: F811

README = (Path(__file__).resolve().parent.parent / "design" / "README.md").read_text()
SECTION = README.split("## Wording that stays as it is")[1].split("## Left out on purpose")[0]
BULLETS = [" ".join(b.split()) for b in re.split(r"\n- ", "\n" + SECTION.strip())[1:]]
FILL = {"label": "https://shop.example", "status": "401", "seconds": "8"}


def sentences() -> list[str]:
    found = []
    for bullet in BULLETS:
        found += re.findall(r'"([^"]+)"', bullet)
    return found


def test_the_list_was_found():
    assert len(BULLETS) == 9
    assert len(sentences()) == 12


RUN_SENTENCES = [
    s
    for s in sentences()
    if s.startswith(("{label} refused", "No answer from", "Could not connect", "{label} did not"))
]


def test_four_run_sentences_and_the_private_address_one():
    assert len(RUN_SENTENCES) == 4


@pytest.mark.parametrize("template", RUN_SENTENCES)
def test_a_sentence_for_a_run_that_failed_is_the_could_not_lint_lede(make, template):
    sentence = template.format(**FILL)
    _, client = make(saying(sentence))
    r = lint(client)
    assert r.status_code == 502
    assert f'<p class="lede">{htmllib.escape(sentence)}</p>' in r.text


@pytest.mark.parametrize("template", RUN_SENTENCES)
def test_the_child_says_it_that_way_too(template):
    """The child's own table makes exactly this wording for some message of the CLI."""
    expected = template.format(**FILL)
    made = {
        wording.format(
            label=FILL["label"], status=FILL["status"], seconds=FILL["seconds"], code="1", pages="1"
        )
        for _, wording in lint_child._SITE_WORDING
    }
    assert expected in made


def test_the_private_address_sentence(make):
    assert "That host does not have a public internet address." == guards.ADDRESS_NOT_PUBLIC
    assert "That host does not have a public internet address." in sentences()
    _, client = make(saying(guards.ADDRESS_NOT_PUBLIC, True))
    r = lint(client)
    assert r.status_code == 400
    assert f'<p class="lede">{guards.ADDRESS_NOT_PUBLIC}</p>' in r.text


def test_one_run_a_minute(make, clocks):
    template = "You can check one server a minute. Wait {seconds} seconds and try again."
    assert template in sentences() and RATE_LIMITED == template
    _, client = make()
    assert report_id(lint(client))
    clocks.advance(19)
    r = lint(client)
    assert (
        form_state(r.text)["error"]
        == "You can check one server a minute. Wait 41 seconds and try again."
    )


def test_the_address_sentence(make):
    assert "Enter an address that starts with https:// and names a host." in sentences()
    assert URL_SENTENCE == "Enter an address that starts with https:// and names a host."
    _, client = make()
    assert form_state(lint(client, url="mcp.example.com").text)["error"] == URL_SENTENCE


def test_the_email_form_on_a_report(make):
    wanted = [
        "Email me about VetLayer updates",
        "Send me updates",
        "The address is kept with this server's host name and the time you sent it, and nothing else.",
    ]
    for sentence in wanted:
        assert sentence in sentences()
    _, client = make()
    html = client.get(f"/lint/{report_id(lint(client))}").text
    assert '<label class="lab" for="em">Email me about VetLayer updates</label>' in html
    assert '<button class="btn" type="submit">Send me updates</button>' in html
    assert htmllib.escape(wanted[2], quote=False) in html or wanted[2] in html


def test_the_homepage_sentence_is_served_word_for_word(client):
    home = "We keep the address and the time you sent it, and nothing else."
    assert home in sentences()
    html = client.get("/").text
    assert f"<p>{home}</p>" in html
    assert '<label class="lab" for="em">Email me about VetLayer updates</label>' in html
    assert '<button class="btn" type="submit">Send me updates</button>' in html


def test_the_badge_sentence_stays_on_the_report(make):
    note = "Badges are enabled per host, on request; this report does not change any badge."
    assert note in sentences()
    _, client = make()
    assert note in client.get(f"/lint/{report_id(lint(client))}").text
