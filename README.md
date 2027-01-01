# vetlayer-site

The public site for [VetLayer](https://github.com/vetlayer/vetlayer), served at vetlayer.dev.

It has a home page with a form that lints a public MCP server, the design rules at `/rules` (every finding from `vetlayer lint` links to an anchor there, such as `/rules#r9`), an example report at `/example`, and a list of posts. The form only ever runs `tools/list` against the URL a visitor gives; it never calls a tool. A header value entered in the form is used for that one run and is never logged or stored.

The site serves one small script of its own, `vetlayer_site/static/site.js`. It does two things: when the form is sent it turns the button off, changes its label to "Reading the tool list" and shows a sentence saying the server is being asked, so a second click cannot use up the visitor's one run a minute; and it adds a Copy button to each command block, which copies the command as it is shown. Every page works with the script missing or blocked: the form posts as usual and the command can be selected by hand. There is no analytics and no third-party script, font or image on any page. The script makes no network call and keeps nothing. Pages carry no inline script; the content security policy allows scripts, fonts and images from the site itself and nowhere else (the policy still allows inline styles, but no page uses one: the report page is the site's layout and links `site.css`).

## What the pages show

- `/example` is the invented bike shop's report. The server's saved tool list is `vetlayer_site/example_data/bikeshop.json`; it is linted once when the site starts, and every number and sentence about it on the home page, on `/rules` and on `/example` is worked out from that report. Nothing is typed in by hand, so the examples cannot drift from what the pinned linter says. It runs no lint and stores nothing. It can be indexed, unlike a visitor's own report.
- A report page, `/example` and `/lint/<id>`, is the site's layout around `report_sections()` from the pinned linter (the same markup as the linter's HTML report, styled by `site.css`), then a closing band ("Five rules need more than a tool list") with the email form. Two plain links under the title give the report away: `/lint/<id>/report.json` (compact JSON, sent as a download named `vetlayer-report.json`) and `/lint/<id>/report.md` (Markdown as plain text, shown in the browser); `/example/report.json` and `/example/report.md` are the same for the bike shop. A stored report's pages carry `X-Robots-Tag: noindex, nofollow` and `Cache-Control: private, no-store`; an unknown, malformed, expired or unreadable id is the report-gone 404 on all three. The page is built in a worker thread, on POST (to check its size before anything is stored) and on every GET.
- A refusal shows its sentence under the address box; a failed run gets the could-not-lint page with the sentence above the form. The address the visitor typed is written back into the form's own address box so it can be fixed, unless it is longer than a URL may be, holds a character that is not plain ASCII, or holds the header value or a run of its credential (the same check that throws a report away), or an `@`. Those are looked for in the address as typed and again after up to three rounds of percent-decoding (with `+` also read as a space); an address that would still change after the third round is not written back. The words "that server" replace a host name that holds the header value, and a sentence that holds it is replaced by a fixed one. The full address is never stored or logged; a report keeps only the host name. The header value is never written back. While a run is on its way the script hides the sentence, and the back button brings it back.
- `/rules` is made from `content/rules.md` (below) and the example report.
- `/privacy`, "Privacy and contact", is linked from the footer and under each email form. Its text is in `templates/privacy.html`, and each sentence is a promise about the code: a change to what is kept, for how long, or to what an IP address is used for changes that page too.
- `/scorecard` shows the totals of one run over the public MCP registry, from `vetlayer_site/scorecard_data/2026-12.json`; the home page's sentence about that run reads the same file. The file holds a date, the linter's commit and exactly the counts the pages use, and the site does not start if one is missing or anything else is in it. It names no server. The home page's sentence and the post `/posts/tool-lists` link to it; the header and the footer do not.

## Link previews

Every page carries a title, a description and an image for the preview a link shows when it is shared: `description`, `og:*` and `twitter:card` tags in `base.html`, with one picture, `vetlayer_site/static/preview.png` (1200 by 630, made from `design/preview.html`, see `design/README.md`). The absolute base of the picture and of `og:url` is one constant, `SITE_URL` in `app.py`, never the request's Host header, and `og:url` is given only on the home page, `/rules`, `/example`, `/privacy` and `/posts`. A post's description is its first paragraph as plain text, cut at a word end within 200 characters. The scorecard's is its own sentence, with the number of lists from its file. A stored report's tags say only that it is a VetLayer lint report whose link is unlisted: nothing from the server, no host and no id. Error, gone, could-not-lint and thanks pages give the site name and the home page's description, and nothing from the request.

The home page also names the site for search engines, as schema.org `WebSite` microdata (a name and `SITE_URL`, in `index.html`). It is on `/` and on no other page, and adds no script.

The name is written VetLayer wherever a person reads it, and lowercase wherever a machine does (the domain, the packages, the command, the environment names); a test fails if the old spelling, with a small l, comes back.

## Unlisted reports

"Unlisted" means the site gives a crawler no way to a visitor's report: its page and downloads are marked `noindex, nofollow` in a header, and the page in a `robots` meta tag as well (also when the link is gone or errors), no page of the site links to a report, and every response says `Referrer-Policy: no-referrer`, so the id does not travel to another site. It does not mean private: anyone who has the link can open the report until it expires after 7 days. There is no `robots.txt` on purpose: a crawler that is kept out of `/lint/` never reads the `noindex`, and could still list the bare address of a report whose link someone posted in public. The server's access log is off, so the id is not written to a log either.

## Fonts

The pages use Atkinson Hyperlegible Next (400, 500, 700 and 800) and Atkinson Hyperlegible Mono (400 and 600), served from `vetlayer_site/static/fonts/` as woff2 files, with `font-display: swap` and system fonts as the fallback. They come from the npm `@fontsource` packages for those two families (version 5.3.1), the Latin subset, and are under the SIL Open Font License 1.1. Each family's license text sits beside its files, and both are named in `NOTICE`.

## Run it locally

```
uv sync
uv run uvicorn vetlayer_site.main:app --port 8000 --no-access-log
```

Then open http://127.0.0.1:8000/. Always run it with `--no-access-log`: uvicorn's access log would write every visitor's IP address, and the site is built to keep none. The site's own code logs nothing.

Content lives in `content/`: `rules.md` and one Markdown file per post in `content/posts/` (front matter is `---`, `title: ...`, `date: YYYY-MM-DD`, `---`).

## The rules file

`content/rules.md` is read in a strict format, and the site refuses to start, naming the line or the rule, if it is wrong. It is a `# ` title, one lead sentence, then `## ` groups (each with its own name) holding rules in order, R1, R2 and so on with no gaps. A rule is a line `**R5. The title.** One principle sentence.` followed by up to three lines:

```
- When it fires: A sentence (required when the rule is checked from a tool list).
- Severity: critical, warning, info
- Checked from: a tool list
```

`Severity` lists one to three of `critical`, `warning`, `info`, each once. `Checked from` is `a tool list`, `two tool lists`, `a recorded session` or `your playbooks`. A rule can have `When it fires, once the check is built:` in place of `When it fires:`, and the page then shows those words before the sentence; a rule checked from a tool list cannot. Every rule the linter runs must be on the page, and every rule marked `a tool list` must be one the linter runs. Text is plain: the page escapes all of it.

A line `---` after the last rule ends the rules. What follows is Markdown, starts with a `## ` heading and is shown after the rules as one section, not as a rule. Its anchor is made from the heading (`/rules#the-life-of-a-tool`). A second heading or a rule there is an error.

## Settings

All are environment variables; none is required.

| Variable | Default | Meaning |
| --- | --- | --- |
| `VETLAYER_SITE_CONTENT_DIR` | `content/` next to the package | Folder with `rules.md` and `posts/`. |
| `VETLAYER_SITE_DATA_DIR` | `./data` | Where `site.db` lives (gitignored). |
| `VETLAYER_SITE_MAX_CONCURRENT` | `2` | Lint runs at once; a third visitor gets a 503 right away. |
| `VETLAYER_SITE_MAX_STORE_BYTES` | `314572800` (300 MiB) | Cap on stored report bytes; visitor reports are deleted first, oldest first, then the others, oldest first. |
| `VETLAYER_SITE_BADGE_HOSTS` | empty | Hosts that have a badge (see The badge), separated by commas or spaces. An invalid entry stops the site at startup. |
| `VETLAYER_SITE_TRUST_FLY_CLIENT_IP` | off | Set to `1` behind Fly.io so the rate limit uses `Fly-Client-IP`. Leave off anywhere else, because the header can be forged. |

## How a lint runs

`POST /lint` checks the URL (https only, a public host, no credentials in it), then starts a separate child process (`python -I -m vetlayer_site.lint_child`) that runs the real `vetlayer lint --url` and prints one JSON report. The request, including any header value, goes to the child on stdin, never on its command line. The child checks the address of every connection when it is made and refuses anything that is not a public address, so a name that changes its answer cannot send it to a private one. It runs only `tools/list`; it never calls a tool. On Linux it has a memory limit. The parent kills the whole process group at a 10 second deadline or at 1 MiB of output.

Three limits can leave a check with a report this page will not show: the child's output passes 1 MiB; the stored report would pass 256 KiB compressed; or the rendered page would pass `MAX_PAGE_BYTES` (2 MiB of UTF-8 bytes, the whole page, worked out before anything is stored and again when a stored report is opened, in a worker thread so that the event loop is never held). All three have one answer: HTTP 502, nothing is stored, a page headed "No report for {host}" with the sentence “This server's report is too large for this page. Run the linter on your machine instead.”, the local command with a made-up address (never the visitor's address or header), and the form under it with the address filled in under the usual rules. The linter itself stops at 2000 tools when it reads from a live server, here or anywhere, so that case is a could-not-lint page with no command (a saved list given to `--file` has no such limit): “This server lists more than 2,000 tools. The linter reads at most 2,000 from a server, here and on your machine.” A server whose own answer is over the 16 MiB read limit, or compressed, is a different failure: the could-not-lint page says “The server's answer was too large to check.” or that this site reads uncompressed replies only.

A header value (`Authorization` or `X-API-Key` only) is used for that one run. If the report holds the value, or any run of 12 characters of its credential (8 for a credential of 8 to 23 characters), ignoring case, the report is thrown away. A credential of 4 to 7 characters is matched only whole, and under 4 characters only the whole header value counts. A first word such as `Bearer` or `Basic` is not part of the credential, and is not searched; any other first word is. A credential written in groups is also searched with its spaces removed. The pinned linter makes a check of its own first, on the whole tool list as well as the report, and it matches a credential of any length, so a very short one is refused with almost any server. The page then says the report "contains part of the header value": that is also shown when nothing was echoed and a run of the key happens to appear in the server's own name or in the linter's text. This check cannot catch a server that already has the value and shows it in another form: encoded or reversed, a decoded `Basic` value, characters inserted between the key's characters, or a fragment shorter than the run.

## The badge

`GET /badge/<host>.svg` is a small SVG, for example `https://vetlayer.dev/badge/shop.example.svg` for the invented host `shop.example`. Badges are opt-in, per host, on request: only hosts in the `VETLAYER_SITE_BADGE_HOSTS` list (empty by default; the maintainer edits it in `fly.toml` and deploys, see `DEPLOY.md`) have one. The host in the address is the bare name or IP address, with no port, path or user name, spelled as `/lint` stores it (lower case, an IPv6 address with or without brackets). Anything that is not a bare host, or has no `.svg`, is a 404 page.

A badge says one of three things:

- `VetLayer: 3 critical` (or `0 critical`): the host is listed, and this is the count of critical findings in its newest stored report that came from the scanner or from a run the owner made, if that report is under 7 days old.
- `VetLayer: not linted`: the host is listed and no such report is stored. This is also what a listed host shows when only visitors have checked it.
- `VetLayer: not enabled`: every other host, whether or not anyone has checked it. This answer is made without any database query, so it says nothing about the host and works while the database is locked.

A check made by a visitor through the form never counts and never changes a badge, whatever the host. Reports have a source (`visitor`, `scanner` or `owner`, see below); the form always stores `visitor` and nothing in a request can choose another. The site itself has no command yet that stores a scanner or an owner report, so a listed host shows `not linted` until one exists.

The host is shared by all paths and ports on it, so the badge is for the most recent counting report of any of them. The picture is made in the site's code, with no font, image or service behind it. Every answer, "not enabled" and "not linted" included, is sent with `Cache-Control: public, max-age=3600`, so a badge, and a change to the list, can take up to an hour to show. A badge request never looks the host up, never connects to it and never starts a lint. The report itself stays behind its random link.

## Data kept

`data/site.db` (SQLite) holds three tables. Nothing about a visitor is kept except an email address they choose to give: no IP address, no URL (its path can hold a key), no header and not even the header name.

- `reports`: a random id, the host name of the checked server, the time, the number of critical findings, the source (`visitor`, `scanner` or `owner`; a database made before the column existed has all its rows as `visitor`) and the report as compressed JSON. A report is kept for up to 7 days (until its creation time plus 7 days at the latest; the size cap can remove it sooner, visitor reports first, oldest first) and is never served after that. Expired reports are deleted at startup, on every insert and once an hour. A single report is capped at 256 KiB compressed (a large real one is about 16 KiB); a bigger one is not stored. Reports compress well, so the 1 MiB limit on a check's output (above) is usually reached first. Anyone with the link can open it; the report is not listed anywhere and is marked `noindex`. Only a `scanner` or `owner` report can show on a badge (above); a visitor's report never does, so a visitor's check is never shown to anyone but the person with its link.
- `updates`: an email address, a host name and the time. An address comes from one of two forms. From the form on a report page it is kept with the host name of that report. From the form on the homepage it is kept with the time only, and the host column is empty. The same address from both places is two rows. The form on a report page also sends the report's id, which is used to look up the host name and is not kept with the address. Nothing else is kept. They are kept until the maintainer deletes them.
- `counts`: a day (UTC), what was counted and how many. Counted are opens of the home page (`/`) and of each post (`/posts/<name>`), and lint runs (`lint: report` and `lint: no report`), and nothing else. An open is a GET answered with 200. The home page shown with an error, an unknown path and a lint form the site turns away (an address it refuses, the rate limit, too many checks at once) are not counted. An open counts only when the user agent starts with `Mozilla/5.0`, as every browser's does, and has none of a short list of words such as `bot` and `compatible;`. That leaves out most crawlers, link previews and command-line tools; a program that copies a browser's user agent counts. The user agent is kept nowhere. Lint runs are counted whatever sent them. The counts are held in memory and written once a minute and at shutdown (`vetlayer_site/counts.py`), so a crash usually loses a minute at most. They are kept for good, no page shows them, and the tool itself reports nothing: a run with `uvx` or `pip` is not counted. The maintainer reads them with `python -m vetlayer_site.show_counts` (`DEPLOY.md`, step 9).

## Deploy

See `DEPLOY.md` (Fly.io, one machine, for the maintainer).

## Design

`design/` is the spec for how the pages look: `design/tokens.md` has the colors, type and every component, and `design/README.md` says what the mockups in `design/mockups/` show that is not true yet. Where a mockup and `tokens.md` disagree, `tokens.md` wins. The tests in `tests/test_design.py`, `test_layout.py` and `test_rules_page.py` check the stylesheet and the pages against them.

## Test it

```
uv run pytest
uv run ruff check
gitleaks detect --redact --no-banner
```

## Maintainer setup

Agent sessions do not write their own permission files. The agent settings are in `.claude/` and are changed by the maintainer only.

## License

Apache 2.0.
