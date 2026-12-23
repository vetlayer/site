# vetlayer-site

The public site for [Vetlayer](https://github.com/vetlayer/vetlayer), served at vetlayer.dev.

It has a home page, the design rules at `/rules` (every finding from `vetlayer lint` links to an anchor there, such as `/rules#r9`), a list of posts, and a form that lints a public MCP server. The form only ever runs `tools/list` against the URL a visitor gives; it never calls a tool. A header value entered in the form is used for that one run and is never logged or stored. There is no JavaScript, no analytics and no third-party script on any page.

## Run it locally

```
uv sync
uv run uvicorn vetlayer_site.main:app --port 8000 --no-access-log
```

Then open http://127.0.0.1:8000/. Always run it with `--no-access-log`: uvicorn's access log would write every visitor's IP address, and the site is built to keep none. The site's own code logs nothing.

Content lives in `content/`: `rules.md` and one Markdown file per post in `content/posts/` (front matter is `---`, `title: ...`, `date: YYYY-MM-DD`, `---`).

## Settings

All are environment variables; none is required.

| Variable | Default | Meaning |
| --- | --- | --- |
| `VETLAYER_SITE_CONTENT_DIR` | `content/` next to the package | Folder with `rules.md` and `posts/`. |
| `VETLAYER_SITE_DATA_DIR` | `./data` | Where `site.db` lives (gitignored). |
| `VETLAYER_SITE_MAX_CONCURRENT` | `2` | Lint runs at once; a third visitor gets a 503 straight away. |
| `VETLAYER_SITE_MAX_STORE_BYTES` | `524288000` (500 MiB) | Cap on stored report bytes; the oldest are deleted first. |
| `VETLAYER_SITE_BADGE_HOSTS` | empty | Hosts that have a badge (see The badge), separated by commas or spaces. An invalid entry stops the site at startup. |
| `VETLAYER_SITE_TRUST_FLY_CLIENT_IP` | off | Set to `1` behind Fly.io so the rate limit uses `Fly-Client-IP`. Leave off anywhere else, because the header can be forged. |

## How a lint runs

`POST /lint` checks the URL (https only, a public host, no credentials in it), then starts a separate child process (`python -I -m vetlayer_site.lint_child`) that runs the real `vetlayer lint --url` and prints one JSON report. The request, including any header value, goes to the child on stdin, never on its command line. The child checks the address of every connection when it is made and refuses anything that is not a public address, so a name that changes its answer cannot send it to a private one. It runs only `tools/list`; it never calls a tool. On Linux it has a memory limit. The parent kills the whole process group at a 10 second deadline or at 1 MiB of output.

A header value (`Authorization` or `X-API-Key` only) is used for that one run. If the report holds the value, or any run of 12 characters of its credential (8 for a credential of 8 to 23 characters), ignoring case, the report is thrown away. A credential of 4 to 7 characters is matched only whole, and under 4 characters only the whole header value counts. A first word such as `Bearer` or `Basic` is not part of the credential, and is not searched; any other first word is. A credential written in groups is also searched with its spaces removed. The page then says the report "contains part of the header value": that is also shown when nothing was echoed and a run of the key happens to appear in the server's own name or in the linter's text. This check cannot catch a server that already has the value and shows it in another form: encoded or reversed, a decoded `Basic` value, characters inserted between the key's characters, or a fragment shorter than the run.

## The badge

`GET /badge/<host>.svg` is a small SVG for a host, for example `https://vetlayer.dev/badge/shop.example.svg` for the invented host `shop.example`. It reads `vetlayer: 3 critical` (or `0 critical`), or `vetlayer: not linted` when no report from the last 7 days is stored for the host (there was no check, or the check failed, or its report was too large to keep or was removed by the size cap). The number is the count of critical findings in the most recent report stored for that host. The host is the bare name or IP address, with no port, path or user name; it is spelled as `/lint` stores it (lower case, an IPv6 address with or without brackets). The picture is made in the site's code, with no font, image or service behind it. It is sent with `Cache-Control: public, max-age=3600`, so a badge can be up to an hour behind.

- The host is shared by all paths and ports on it: the badge is for the most recent check of any of them.
- Anyone can check any public server, so anyone can change what its badge shows by linting it again.
- The badge tells anyone who asks for a host whether a report from the last 7 days is stored for it and how many critical findings it had. The report itself stays behind its random link.
- A badge request never looks the host up, never connects to it and never starts a lint.

## Data kept

`data/site.db` (SQLite) holds two tables. Nothing about a visitor is kept except an email address they choose to give: no IP address, no URL (its path can hold a key), no header and not even the header name.

- `reports`: a random id, the host name of the checked server, the time, the number of critical findings and the report as compressed JSON. A report is kept for up to 7 days (until its creation time plus 7 days at the latest; the size cap can remove it sooner) and is never served after that. Expired reports are deleted at startup, on every insert and once an hour. A single report is capped at 64 KiB compressed (a large real one is about 16 KiB); a bigger one is not stored. Anyone with the link can open it; the report is not listed anywhere and is marked `noindex`. The host name and the critical count are also what the badge (above) shows to anyone who asks for that host.
- `updates`: an email address, a host name and the time, only when a visitor submits the form on a report page. They are kept until the maintainer deletes them.

## Deploy

See `DEPLOY.md` (Fly.io, one machine, for the maintainer).

## Test it

```
uv run pytest
uv run ruff check
gitleaks detect --redact --no-banner
```

## Maintainer setup

Agent sessions do not write their own permission files, so the agent settings ship in `bootstrap/claude/`. Move them into place once: `mkdir -p .claude && git mv bootstrap/claude/* .claude/`, then commit.

## License

Apache 2.0.
