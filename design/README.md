# Site design reference

Static mockups of the direction Nick chose on 2026-12-23, exported from the design canvas
("Mock 3: merged"), with `tokens.md`. Together they are the spec for how the live pages and
the HTML report look. The templates in `vetlayer_site/templates/`, the stylesheet, and the
report renderer in the tool repo implement them.

Open the mockups in a browser. They have no scripts. They load Atkinson Hyperlegible Next and
Atkinson Hyperlegible Mono from Google Fonts, which the site itself must not do (see Fonts).
Narrow the window to 640px or less to see the phone layout; every page has one.

| File | Page | Shows |
|---|---|---|
| `mockups/landing.html` | `/` | The homepage: headline, the form, what comes back, how a run works, the rules, two ways to run it, real servers and the email form. |
| `mockups/report.html` | `/lint/<id>` | A report, findings grouped by rule. Real output of `vetlayer lint` on `examples/bikeshop`: 9 tools, 5 critical, 21 warnings. |
| `mockups/report-by-tool.html` | `/lint/<id>` | The same page with the switch on By tool. |
| `mockups/report-clean.html` | `/lint/<id>` | A report with nothing found (the bike shop after the fixes, 11 tools). |
| `mockups/report-large.html` | `/lint/<id>` | A report for 139 tools. The server is made up; the counts are those of the largest of the three public servers in the linter's examples. |
| `mockups/rules.html` | `/rules` | The fifteen rules, and the life of a tool. |
| `mockups/could-not-lint.html` | after a failed run | A run that could not be done. |
| `mockups/report-gone.html` | an expired link | A report that has been deleted. |
| `mockups/form-states.html` | reference sheet | Every state of the form, the sentence for each reason a run stops, and the status signs. Not a page of the site. |

`tokens.md` has the principles, colors, type, layout, the mark, the status signs and every
component. Where a mockup and `tokens.md` disagree, `tokens.md` wins.

## Things the mockups show that are not true yet

- **Fonts.** The site's content security policy is `default-src 'none'` with styles and images
  from itself only. The two font families have to be served from the site's own static folder,
  and `font-src 'self'` added to the policy. Check each family's license file before
  committing the font files.
- **The script.** The site was built with no script at all. Nick decided on 2026-12-23 (D45)
  to allow one small file of the site's own, with `script-src 'self'` added to the policy. It
  does two things: it turns the form's button off while a run is in progress, so a second click
  cannot spend the one run a minute, and it adds the Copy button to command blocks. Every page
  works the same without it: the form posts, and a command block selects whole on one click
  (`user-select: all`). Inline script stays blocked, so text from a linted server still cannot
  run. "Copy as Markdown" stays a plain link. The HTML report the tool renders has no script.
- **The command.** `uvx vetlayer lint ...`, since the package is on PyPI. Before that the pages
  showed the longer command that installs it from its repository.
- **What a report needs from the linter.** "As served", the parameters, and "What the linter
  saw" come from each tool's definition and each finding's `evidence` in the report JSON. Seat A
  adds both in `m1/report-evidence`. The report renderer is rebuilt only after that is merged.
- **The five rules that need more than a tool list.** The mockups assume all fourteen rules are
  finished before the site is public. A report from a URL still cannot decide R8, R10, R12, R13
  or R14, so they show as "Needs a session" (R13: "Needs your playbooks") and the closing band
  says why. Until those rules exist, the same tiles and the same band are still true. R15 is on
  the rules page and not in a report: the linter does not know it yet, so a report still
  accounts for fourteen rules.
- **The example report link** in the header goes to a stored bike shop report. It needs a
  report that does not expire, or a page rendered from the example's saved tool list.
- **The post** linked from the rules page lives at `/posts/design-rules` once Nick publishes it.
  There is no Posts link in the header or footer until there are several posts.
- **Report gone** is a new page. Today an expired link gets the plain "Not found" page.
- **Errors on the form.** Today every refusal is its own page. In the mockups the two that are
  about the visitor's input (one run a minute, an address that cannot be used) are shown on the
  form, with the same status codes and headers as now. A run that reached out and failed gets
  the could-not-lint page with the form under it, the address filled in, and the header option
  open when the server answered 401 or 403.

## How a report's summary is worked out

Nothing here is a score. It is counting and a fixed order, done by `vetlayer.summary` in the
tool; the pages lay out what it works out and never work anything out again.

**The numbers.** Tools is the number of tools read. Critical and Warnings are the counts of
findings. Info is shown only when it is not zero.

**The sentence beside them.** "{a} found something, {b} are clean, and {c} need a recorded
session." A part with zero is dropped, and a part of one reads "is clean" or "needs a recorded
session".

**A tile's result.** The worst severity among that rule's findings. A rule with only info
findings gets the info sign on a plain tile. A rule that ran and found nothing is clean. R8,
R10, R12, R13 and R14 are "needs a session" until they can run from what the report was given
(R13: "Needs your playbooks"). R9 is a warning when the word that marks a tool as a write is
run, execute or resolve, so a rule's tile can be critical, a warning or info, whatever the rule.

**Where to start.** Up to three steps. Rules with critical findings come first, then rules with
warnings. Within a severity, a rule about the whole surface comes first, then the rule that
touches the most tools, then the lower rule number. Info alone never makes a step. Each step
has the rule's heading and sentence from the table below and one chip: the rule id, then "N
tools", "1 pair", or "whole surface". When a rule has both critical findings and warnings the
chip says how many are critical: "R9, 4 tools, 1 of them critical".

**The lead sentence** is the first step's rule, from the same table. Numbers one to nine are
written as words in the lead sentence and as numerals everywhere else. With no steps the lead
is "Nothing to fix. Every rule that reads a tool list came back clean." and the steps are
replaced by the CI command. A step that means one tool, or a server with one tool, has its own
singular wording in the tool; the table has the plural.

Placeholders. `{k}` is the number of tools the rule's findings touch, and `{K}` the same as a
capitalized word; `{n}` is the number of tools read and `{N}` the same as a word; `{s}` is the
server's name and `{S}` the name with a capital; `{r}` and `{w}` are the tools that look like
reads and writes, `{R}` and `{W}` the same as words; `{limit}` is R3's budget and `{words}` the
shortest description R5 wants.

The table is the tool's `WORDING`, and `tests/test_design_readme.py` fails when the two differ.
Nick approves this wording at the pull request.

| Rule | Step heading | Step sentence | Lead sentence |
|---|---|---|---|
| R1 | Name tools for tasks, not endpoints | {k} of the {n} names are a verb and a noun in the shape of a REST endpoint. | {K} of {s}’s {N} tools are named like REST endpoints. |
| R2 | Fold the tools that look like reads into fewer, broader ones | {r} tools look like reads and {w} look like writes. Reads can be few and broad. | {S} has {R} tools that look like reads and {W} that look like writes. |
| R3 | Cut the always-on surface | {n} tools, over the budget of {limit}. | {S} lists {N} tools, over the budget of {limit}. |
| R4 | Keep one tool per action | {k} tools look like the same action as another tool. | {K} of {s}’s {N} tools look like the same action as another tool. |
| R5 | Write fuller descriptions for {k} tools | {k} descriptions are under {words} words. | {K} of {s}’s {N} tools have a description under {words} words. |
| R6 | Cut the required parameters and give objects a shape | {k} tools ask for more than six required parameters or take a free-form object. | {K} of {s}’s {N} tools ask for more than six required parameters or take a free-form object. |
| R7 | List allowed values as enums | {k} tools list the allowed values in a description, with no enum in the schema. | {K} of {s}’s {N} tools take free text where the allowed values are known. |
| R9 | Add a confirmation step to {k} tools that look like writes | None has a confirmation parameter, and no propose or confirm tool sits beside it. | {K} of {s}’s {N} tools look like writes with no confirmation step. |
| R11 | Make {k} tools that look like writes safe to retry | None takes an idempotency key, so a retried call may repeat the write. | {K} of {s}’s {N} tools may repeat a write when a call is retried. |

**Inside a rule (By rule).** One sentence saying what the rule found, the table of tools, then
the fix once. A finding has a message (what was seen) and its own `fix` field; the page shows the
message without its fix, and the fix as a sentence. A message is never split at a colon. When the
findings of one rule have different fixes (R6), each row carries its own and the shared fix line
is left out. Under the list, one line names the rules that ran and found nothing: "{ids} ran and
found nothing."

**Tools with no findings (By tool)** are not rows. One closing line gives their count: "{c} tools
have no findings."

## Wording that stays as it is

These sentences are the site's today. The mockups use them unchanged, and so should the pages.

- "{label} refused the request (HTTP {status}). If you sent a header, check its name and
  value; if not, choose a header and enter its value."
- "No answer from {label} within {seconds} seconds. Check that it speaks MCP over streamable
  HTTP, or try again later."
- "Could not connect to {label}. Check the address and that the server is reachable."
- "{label} did not complete the MCP handshake. Check that the address is a streamable HTTP MCP
  endpoint."
- "That host does not have a public internet address."
- "You can check one server a minute. Wait {seconds} seconds and try again."
- "Enter an address that starts with https:// and names a host."
- The email form: "Email me about VetLayer updates", "Send me updates", and under it "The
  address is kept with this server's host name and the time you sent it, and nothing else." On
  the homepage, where there is no server: "We keep the address and the time you sent it, and
  nothing else." Under both, a link to `/privacy`.
- On a report, under the email form: "Badges are enabled per host, on request; this report does
  not change any badge." The mockup leaves this line out; the page keeps it, in small text.

## Left out on purpose

Decided in review, so do not bring them back without asking.

- An exit code shown as a verdict or a grade, on any page.
- "Not run today" on the homepage or the rules page. This line also ruled out "nine of fourteen" until 2026-12-24, when the maintainer put "nine of its fourteen published design rules" in the homepage intro (fifteen since R15).
- A Posts link in the header or footer.
- An action or a command in the header.
- A tool table or a full report on the homepage's first screen.
- The form repeated at the bottom of the homepage.
- A section about failing well ("When it cannot lint, it says why").
- Decorative drawings, tags, contour maps, or a side rail of rule chips.
- The finding count said more than once in a row.
- A second report order, worst first. Rules are always in rule order.
- A dark theme.

## The link preview picture

`vetlayer_site/static/preview.png` (1200 by 630) is what a link preview shows. Its source is
`design/preview.html`: the mark and the name on pine, and the homepage headline in the light
ink, in the site's own font and the colors of `tokens.md`, inside the middle 1000 by 500
because previews crop. It has no script and makes no request. To make the PNG again after
changing the source, run this from the repository root (it needs Playwright and a Chromium that
Playwright has installed):

`uv run --no-project --with playwright python design/make_preview.py`

