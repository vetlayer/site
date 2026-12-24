# Working in this repository

Read `README.md` first. This is the public site for Vetlayer (vetlayer.dev), a small FastAPI app. The linter itself lives in the `vetlayer` repository and is used here as a pinned dependency.

## Rules for agent sessions

- Tests first. A page or behaviour is not done without a test that fails when the behaviour is removed.
- Keep `uv run pytest`, `uv run ruff check`, `uv run ruff format --check` and `gitleaks detect --redact --no-banner` green before every commit.
- Commit small with messages that name the task, on a branch named for the task. A push or a tag prompts the maintainer for approval; wait for it, never work around it. `main` is protected: open a pull request and only the maintainer merges. Never push to `main`, never force-push.
- Never deploy. `fly deploy` and any other release or publish command is the maintainer's alone.
- Example data is the invented bike shop. Never add a real company's tools, names or data.
- Every guard (URL checks, rate limits, size limits, anything that refuses input) gets a refusal test for each failure path before the happy path is written.
- No analytics, no third-party scripts, no external fonts or CDNs. The only script is the site's own `vetlayer_site/static/site.js` (D45): no inline script, and every page works without it. Every response carries the security headers set in `vetlayer_site/app.py`.
- A header value a visitor gives is never logged or stored: not in logs, not in the database, not in error pages, not in test output.
- Nothing is uploaded anywhere. The only network call the site makes is `tools/list` to the URL a visitor gives.
- The `vetlayer` commit pin (`rev` in `pyproject.toml`, locked in `uv.lock`) changes only in its own branch, with the tests run against it.
- `.claude/` is written by the maintainer, not by sessions.

## Layout

```
vetlayer_site/
  app.py         create_app(settings), routes, error pages
  main.py        app = create_app(Settings.from_env())
  settings.py    Settings
  content.py     Markdown rendering, rules page ids, posts
  example.py     the bike shop example report, linted once at startup
  example_data/  the saved tool list the example is made from
  guards.py      checks on the URL a visitor gives, before connecting
  runner.py      runs one lint in a child process: deadline, output cap, slot limit
  lint_child.py  the child process: one run of `vetlayer lint --url`
  storage.py     SQLite: reports (7 days) and update signups
  limiter.py     rate limits, kept in memory
  forms.py       reads a small urlencoded form
  badge.py       the badge SVG
  security.py    pure ASGI middleware for security headers
  templates/     Jinja2, autoescape on
  static/        site.css, site.js, favicon.svg, preview.png, fonts/
content/
  rules.md       the design rules; anchors r1 to r14
  posts/         one Markdown file per post
design/          the design spec (README.md, tokens.md), the mockups, the preview image's source
scripts/
  check_pin.py   CI: the pinned vetlayer commit is on the tool's main branch
.claude/         agent settings, written by the maintainer
tests/
```
