# Deploying vetlayer.dev to Fly.io

For the maintainer only. Agent sessions never run any of this.

Status of these instructions: first deployed on 2026-12-24 from `13cab67` to https://vetlayer-site.fly.dev. The `fly` commands in steps 1 to 5 have been run and work as written. Step 6 (domain) was run on 2026-12-25 and works as written. The checks in step 7 passed at `vetlayer-site.fly.dev` and at `vetlayer.dev` (the forged header check gave 502, then 429 each time). Not run yet: step 8 (badge), step 9 (update, roll back, email addresses) and "Stopping the site". The flags in those were checked against Fly's documentation but not run. Read the output of each step before the next.

The site must run as exactly one machine: the rate limits are kept in the memory of one process, and the volume belongs to one machine.

## Launch day

Done on 2026-12-25. These commands need the laptop; run them from the repository. The steps are in [step 6](#6-domain-and-certificate); this is the short form.

```
fly certs add vetlayer.dev
```

It prints the A and AAAA records. Create both at the apex (`vetlayer.dev`, no `www`) with the values it prints. At Cloudflare, set them to "DNS only" (the gray cloud, not the orange one).

```
fly certs check vetlayer.dev
```

Run it until it says the certificate is issued.

`www.vetlayer.dev` is a redirect to `vetlayer.dev`, set at Cloudflare. Fly knows nothing of it, and no certificate for it is needed at Fly.

## Stopping the site

Needs the laptop. Stopping from the dashboard is not documented: Fly's documentation describes no button for it (read on 2026-12-24, only part of its index). So plan on the laptop. Not run yet.

To stop:

```
fly scale count 0 -a vetlayer-site
```

It shows a plan and asks y/N. It destroys the machine. It keeps the volume (reports and email addresses). The app stays too. The volume is still billed. What a visitor sees meanwhile is not documented.

To come back, from the repository, on the version you want live:

```
fly deploy --ha=false
```

Use that, not `fly scale count 1`. Fly's documentation says scaling up clones an existing machine, and there is none. Then check:

```
fly status
fly volumes list
```

Expect exactly ONE machine and ONE volume named `data`, attached. Which volume the deploy takes is not documented, so check. If there are two volumes, delete neither: one of them holds the email addresses.

Things that do not work as a pause:

- `fly machine stop` does not keep it offline. `auto_start_machines` is not set in `fly.toml`, and its default is `true`, so a visit can start it again.
- `fly apps destroy vetlayer-site` deletes the volume too and cannot be undone.

## After a deploy

One tap each. Everything in this list works on a phone. Step 7 needs the laptop: [the checks](#7-checks-after-the-deploy).

Fly's own address, https://vetlayer-site.fly.dev, answers too. Use it if the domain itself may be the problem.

`preview.png` is newer than the first deploy: `13cab67` does not have it.

- https://vetlayer.dev/healthz
  200. The word `ok`.
- https://vetlayer.dev/
  200. The headline `Agents can’t ask what you meant` and the form.
- https://vetlayer.dev/rules#r9
  200. `Fourteen design rules`, scrolled to rule 9.
- https://vetlayer.dev/example
  200. The report for the bike shop, `bikeshop`.
- https://vetlayer.dev/static/site.css
  200. Style rules, starting with `@font-face`.
- https://vetlayer.dev/static/preview.png
  200. The link-preview picture.
- https://vetlayer.dev/lint/bbbbbbbbbbbbbbbbbbbbbb
  404. The page `This report is gone`.

## 1. Install flyctl and log in

```
brew install flyctl
fly auth login
```

Expect: a browser window opens; the terminal ends with "successfully logged in". On Linux, use Fly's install script from fly.io/docs/flyctl/install instead of brew.

## 2. Create the app, without deploying

```
fly launch --copy-config --no-deploy --ha=false --name vetlayer-site --region sjc
```

Expect: Fly reads `fly.toml` and creates the app `vetlayer-site`; nothing is deployed. If it says the name is taken, change `app` in `fly.toml` and run the command again with the new name. If it offers to change settings or to create a database, answer no. Then clean up after `fly launch`.

1. It rewrote `fly.toml`: the comments were gone, the values were the same. Look first, then put the file back:

```
git diff fly.toml
git checkout fly.toml
```

If you changed `app` because the name was taken, make that change again now, and use your name in place of `vetlayer-site` below. The one machine, the volume, the health check and `auto_stop_machines = "off"` must stay as they were.

2. It made `.github/workflows/fly-deploy.yml` and a deploy token for it. A deploy is your own act, and that workflow would deploy from GitHub. Delete the file and revoke the token:

```
rm .github/workflows/fly-deploy.yml
fly tokens list -a vetlayer-site
fly tokens revoke <id>
```

Use the id from the list. The revoke asks for no confirmation. Expect: the file is gone from `git status`, and the list, run again, shows a revocation time for the token.

3. Also check whether GitHub has a repository secret `FLY_API_TOKEN`. It is not known whether the first deploy left one. If it is there, delete it (Settings, Secrets and variables, Actions).

Fly documents `fly launch --no-github-workflow` ("Skip automatically provisioning a GitHub fly deploy workflow"). It was not tried, and it is not in the command above.

## 3. Create the volume

```
fly volumes create data --size 2 --region sjc --scheduled-snapshots=false
```

Expect: a prompt about creating one volume without a second for redundancy; answer yes (one machine is the point). `fly volumes list` then shows one volume named `data` in `sjc`.

The disk must be at least five times the store cap (`VETLAYER_SITE_MAX_STORE_BYTES`, 300 MiB by default), because deleting a full store was measured to need two to three times the cap for most sizes of report, and up to 4.8 times in the worst case measured (about 1,440 MiB at this cap), for the database and its journal together, so never raise the cap without the disk.

Fly turns scheduled snapshots on by default for a volume made with `fly volumes create`. The `scheduled_snapshots = false` line in `fly.toml` applies only when `fly deploy` creates the volume, which is why the flag is given here. A snapshot would keep reports longer than the 7 days the pages state, so check: `fly volumes show <id>` must show scheduled snapshots off (use the id from `fly volumes list`). For a volume that already exists, turn them off with:

```
fly volumes update <id> --scheduled-snapshots=false
```

## 4. Secrets

```
fly secrets list
```

Expect: an empty list. No secret is needed today: the site holds no API keys, and a header value a visitor enters is never stored. If one is needed later, the form is `fly secrets set NAME=value`; a secret set that way is applied at the next deploy, or at once with a restart.

## 5. Deploy

```
fly deploy --ha=false
fly scale count 1
fly status
```

Expect: Fly builds the image from `Dockerfile` (a remote build), starts one machine and the health check turns passing. `fly status` must list exactly ONE machine. If it lists two, run `fly machine destroy <id>` for the one that has no volume attached (see `fly volumes list`), then check again. `fly scale count 1` is there to make sure.

## 6. Domain and certificate

Run on 2026-12-25; it works as written.

```
fly certs add vetlayer.dev
fly certs check vetlayer.dev
```

Expect: `fly certs add` prints the A and AAAA records (and possibly an AAAA/CNAME for validation) to create at your DNS provider. Create them, wait, and run `fly certs check vetlayer.dev` until it says the certificate is issued.

If the DNS is at Cloudflare, set both records to "DNS only" (the gray cloud, not the orange one). Behind Cloudflare's proxy every visitor reaches the site from Cloudflare's address, and the rate limit would then count all visitors as one.

`www.vetlayer.dev`, `vetlayer.app` and `vetlayer.io` redirect to `vetlayer.dev`. The redirects are set at Cloudflare, not at Fly and not in this repository.

## 7. Checks after the deploy

Run these against the live site.

1. Health: `curl -i https://vetlayer.dev/healthz` answers `200`.
2. A rule anchor: `curl -s https://vetlayer.dev/rules | grep -c 'id="r9"'` prints `1`; open https://vetlayer.dev/rules#r9 in a browser and it scrolls to rule 9.
3. A lint from the form: open https://vetlayer.dev/, enter a public MCP server URL, press the button, and get a report page (the form answers `303` and sends you to it). (The next check also needs a minute of waiting after this one.)
4. A visitor cannot forge the address. Wait one minute after step 3, then send two POSTs from the same machine, each with a different made-up `Fly-Client-IP` header:

```
curl -s -o /dev/null -w '%{http_code}\n' -H 'Fly-Client-IP: 203.0.113.10' --data-urlencode 'url=https://example.com/mcp' https://vetlayer.dev/lint
curl -s -o /dev/null -w '%{http_code}\n' -H 'Fly-Client-IP: 203.0.113.11' --data-urlencode 'url=https://example.com/mcp' https://vetlayer.dev/lint
```

Expect: the first prints some answer (`303` for a successful lint, or 400/502 if example.com is not an MCP server); the second prints `429`. That shows Fly replaced the made-up header with your real address, so both requests were counted as one visitor.

If the second does NOT print `429`, a visitor can choose their own address, and every limit can be bypassed. Take the site down at once (see [Stopping the site](#stopping-the-site)), and open an issue. Fly's documentation does not say whether it replaces a `Fly-Client-IP` header that the client sends; that is why this check exists. (If the first request is itself `429`, you linted less than a minute ago: wait and repeat.)

## 8. Enable a badge for a host

Badges are opt-in. Add the host name to the `VETLAYER_SITE_BADGE_HOSTS` line in `fly.toml` (names separated by commas or spaces, no port, path or `https://`), check the line (below), then deploy again with the commands in section 5. A badge may take up to an hour to change, because every badge answer is cached for an hour.

A bad entry stops the site at startup. With one machine and one volume, a release that fails at startup should be expected to take the live site down until a good release is deployed: Fly replaces the single machine and has nothing else to serve. This is expected from how Fly replaces a single machine; it was not tested. So check the value before you deploy, with the same text you put in `fly.toml`:

```
VETLAYER_SITE_BADGE_HOSTS="shop.example" uv run python -c "from vetlayer_site.settings import Settings; print(Settings.from_env().badge_hosts)"
```

Expect: `frozenset({'shop.example'})`, the hosts as the site will use them (lower case, an IPv6 address without brackets). A bad value, for example `shop.example:8443`, ends with a traceback whose last line names the entry, such as `ValueError: VETLAYER_SITE_BADGE_HOSTS: 'shop.example:8443' is not a bare host name or IP address (no scheme, port, path or user name)`, and the command exits with status 1. Do not deploy until it prints the set you meant.

## 9. Later

Update:

```
git pull
fly deploy --ha=false
fly status
```

Expect: a new release, still ONE machine. (Merge the pull request on GitHub first.)

Roll back:

```
fly releases --image
fly deploy --ha=false --image <the image of the earlier release>
```

Expect: the earlier code runs again as a new release. The data in the volume is not rolled back.

Logs:

```
fly logs
```

Expect: uvicorn's start-up lines and nothing about visitors: the site has no access log and logs nothing itself.

Read the counts: how often the homepage and each post were opened, and how many lints were run.

```
fly ssh console -C "/app/.venv/bin/python -m vetlayer_site.show_counts"
```

Expect: a line for each day and each thing counted, for the last 14 days that have a count, then the totals. Days are in UTC, so a new one starts at 4 PM in California (5 PM in summer). The last minute may be missing, and a deploy can now and then lose the last minute before it. The command opens the file read-only, so it cannot change it or leave files behind. `lint: no report` is a run that ended without a report, for example because the server asked for a key. Most search crawlers, link previews and tools such as `curl` are left out of the opens; a program that copies a browser's user agent counts. Lint runs are counted whatever sent them.

Read the email addresses in the `updates` table. An address comes from a report page (kept with the host name of that report) or from the homepage (kept with the time only, so the host column is empty). There is no `sqlite3` program in the image, so use Python:

```
fly ssh console
setpriv --reuid=10001 --regid=10001 --clear-groups python
```

Expect: a Python prompt running as the app user (running it as root could leave files the app cannot write). Then:

```python
import sqlite3

db = sqlite3.connect("/data/site.db")
db.execute("select email, host, created from updates order by created").fetchall()
```

`created` is a Unix time. Leave with `exit()` and then `exit`.

Remove one address, when someone writes to hello@vetlayer.dev. Start Python as above, put their address in the first line, and paste the whole block:

```python
address = "someone@example.com"

import sqlite3

db = sqlite3.connect("/data/site.db", isolation_level=None)
db.execute("pragma secure_delete = on")
db.execute("delete from updates where email = ?", (address.strip().lower(),)).rowcount
```

Expect: a number, once the entries are gone; if none appears, press Enter. It is how many went: one for the homepage and one for each server they sent it from. `0` means that the address is not there: check the spelling. If it says `database is locked`, paste the block again. `secure_delete` overwrites the address in the database file; without it the bytes would stay in the file. If you saved a copy of the list (see Backups), remove the address there too.

Backups: the volume has none, by choice (created with `--scheduled-snapshots=false`, and `scheduled_snapshots = false` in `fly.toml`; if `fly volumes show <id>` ever shows them on, run `fly volumes update <id> --scheduled-snapshots=false`; a snapshot would keep reports longer than the 7 days the pages state). Reports expire, so losing them is fine, but the email addresses are kept until deleted, so copy them out now and then by running the select above and saving the result somewhere private.
