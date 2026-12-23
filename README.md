# vetlayer-site

The public site for [Vetlayer](https://github.com/vetlayer/vetlayer), served at vetlayer.dev.

It has a home page, the design rules at `/rules` (every finding from `vetlayer lint` links to an anchor there, such as `/rules#r9`), a list of posts, and a form that lints a public MCP server. The form only ever runs `tools/list` against the URL a visitor gives; it never calls a tool. A header value entered in the form is used for that one run and is never logged or stored. There is no JavaScript, no analytics and no third-party script on any page.

The form's `POST /lint` route is not built yet; the lint runner, storage and deploy files arrive in later steps.

## Run it locally

```
uv sync
uv run uvicorn vetlayer_site.main:app --port 8000
```

Then open http://127.0.0.1:8000/. Content lives in `content/`: `rules.md` and one Markdown file per post in `content/posts/` (front matter is `---`, `title: ...`, `date: YYYY-MM-DD`, `---`). Set `VETLAYER_SITE_CONTENT_DIR` to use another folder.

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
