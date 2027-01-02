# VetLayer site: tokens and components

The direction Nick chose on the design canvas on 2026-12-23 ("Mock 3: merged"), after three
rounds of mockups and his comments on each. This file and `mockups/` are the spec. Where a
mockup and this file disagree, this file wins. Where this file is silent, copy the mockup.

## Principles

1. Light green ground, deep pine at both ends. The page is pale green with near-white panels.
   The header and the closing band with the footer are deep pine. Nothing else is dark except
   the command block. There is no dark theme in this pass.
2. Red and yellow mean critical and warning, and nothing else. They appear in the mark and in
   the tints behind a result. No decoration uses them.
3. Every rule is accounted for in one row. A report shows all fourteen rules as fourteen tiles
   before it shows any detail.
4. The summary comes first and detail stays closed. A report opens with three numbers, the
   rule by rule row and where to start. Rules, tools and options open on request.
5. Exit codes are not a grade. No page shows an exit code as a verdict. It is mentioned once,
   where CI is the subject.
6. One idea per section on the homepage, and the form is the first thing on it.

## Color

Two sets of the same tokens. The pine band is the header's partner: any element with the
band's class takes the second column, so a panel or a form inside the band needs no rules of
its own.

| Token | Light page | Pine band | Used for |
|---|---|---|---|
| `--ground` | `#D3E6D9` | `#092920` | Page ground |
| `--ground2` | `#C7DDCF` | `#0C3228` | Alternate band behind a section |
| `--sheet` | `#F3F8F3` | `#0F382C` | Panels, cards, the form |
| `--sheet2` | `#E4EFE7` | `#154638` | Opened rows, fix lines, quiet tiles |
| `--field` | `#FAFCFA` | `#06201A` | Inputs |
| `--ink` | `#10231C` | `#E6F1EA` | Text and headings |
| `--soft` | `#394E45` | `#B7D1C3` | Secondary text |
| `--faint` | `#55695F` | `#93B5A4` | Rule ids, tool names, placeholders |
| `--line` | `#A9C7B5` | `#1F5142` | Panel borders and row rules |
| `--line2` | `#86AD98` | `#327060` | Input and ghost button borders |
| `--accent` | `#0A5A42` | `#CFE8D8` | Primary button, focus ring |
| `--on-accent` | `#FFFFFF` | `#0A2A20` | Text on the primary button |
| `--link` | `#0A5A42` | `#CFE8D8` | Links |
| `--crit` | `#8A2A23` | `#FFA194` | Critical text and sign |
| `--crit-tint` | `#F1D8D0` | `#3D1F1B` | Critical chip and tile |
| `--warn` | `#644A00` | `#F2D272` | Warning text and sign |
| `--warn-tint` | `#F0E3B0` | `#393012` | Warning chip and tile |
| `--ok` | `#0A5A42` | `#A5DEBF` | Clean text and sign |
| `--ok-tint` | `#CDE4D5` | `#16483A` | Clean chip and tile |
| `--need` | `#4A6157` | `#A3C1B2` | Needs a session text and sign |
| `--code-bg` | `#0B2A21` | `#051A15` | Command block |
| `--code-ink` | `#DCEBE1` | `#DCEBE1` | Command text |
| `--code-dim` | `#8FB3A1` | `#7FA493` | The prompt sign |
| `--mast-bg` | `#0B382B` | `#092920` | Header |
| `--mast-ink` | `#E4F1E8` | `#E6F1EA` | Header text |

The mark's own colors are fixed and are used only for the mark, always on pine:
red `#EE6A5A` (critical, the top bar) and yellow `#EFC348` (warning, the bottom bar).

Contrast ratios, computed from the values above. Every pair is 4.5 to 1 or better; keep it
that way and keep the test that checks it.

| Text | On | Light page | Pine band |
|---|---|---|---|
| `--ink` | `--ground` | 12.6 | 13.4 |
| `--soft` | `--ground` | 6.8 | 9.6 |
| `--faint` | `--ground` | 4.5 | 7.0 |
| `--link` | `--ground` | 6.3 | 12.0 |
| `--soft` | `--ground2` | 6.2 | 8.6 |
| `--ink` | `--sheet` | 15.3 | 11.2 |
| `--soft` | `--sheet` | 8.3 | 8.0 |
| `--faint` | `--sheet` | 5.5 | 5.8 |
| `--soft` | `--sheet2` | 7.6 | 6.6 |
| `--faint` | `--sheet2` | 5.0 | 4.8 |
| `--crit` | `--crit-tint` | 6.4 | 7.6 |
| `--warn` | `--warn-tint` | 6.5 | 8.9 |
| `--ok` | `--ok-tint` | 6.1 | 6.8 |
| `--ink` | `--crit-tint` | 12.1 | 12.9 |
| `--ink` | `--warn-tint` | 12.8 | 11.3 |
| `--ink` | `--ok-tint` | 12.2 | 9.0 |
| `--need` | `--sheet` | 6.2 | 6.7 |
| `--crit` | `--sheet` | 8.0 | 6.6 |
| `--on-accent` | `--accent` | 8.2 | 11.9 |
| `--mast-ink` | `--mast-bg` | 11.2 | 13.4 |
| `--code-ink` | `--code-bg` | 12.4 | 14.6 |
| `--code-dim` | `--code-bg` | 6.7 | 6.6 |

`--faint` is for text on `--ground`, `--sheet` and `--sheet2` only. On `--ground2` it falls to
4.1, so text on the alternate band uses `--soft`.

## Type

Atkinson Hyperlegible Next for everything, Atkinson Hyperlegible Mono for tool names, rule ids,
parameters and commands. Weights used: 400, 500, 700 and 800 of Next; 400 and 600 of Mono.
The site serves the font files itself (its content security policy allows nothing from other
hosts). The standalone HTML report from `--format html` carries no fonts and uses the fallbacks.

Fallbacks: `system-ui, -apple-system, "Segoe UI", Roboto, Arial, sans-serif` and
`ui-monospace, "SF Mono", Menlo, Consolas, monospace`.

| Role | Size / line height | Weight | Tracking | At 640px and under |
|---|---|---|---|---|
| Homepage headline | 76 / 1.0 | 800 | -0.024em | 40 |
| Page title (rules) | 58 / 1.03 | 800 | -0.024em | 34 |
| Page title (report, short pages) | 46 / 1.0 | 800 | -0.018em | 31 |
| Section heading | 34 / 1.12 | 700 | -0.012em | 26 |
| Report lead sentence, "Where to start" sentence | 38 / 1.1 | 700 | -0.014em | 26 |
| Card and step heading | 20 / 1.25 | 700 | 0 | same |
| Lead paragraph | 21 / 1.45 | 400 | 0 | 18 |
| Body | 17 / 1.5 | 400 | 0 | same |
| Text of a post | 17 / 1.6 | 400 | 0 | same |
| Small text, notes, labels | 14 to 15.5 / 1.4 | 400 or 700 | 0 | same |
| Mono inside text | 0.88em | 400 | 0 | same |
| Numbers in the report panel | 32 / 1.15, mono | 400 | 0 | 26 |

Headlines and the lead sentence use `text-wrap: balance`. Labels are sentence case, never all
capitals. No middle dots between facts and no arrows in link text.

## Layout

- Content column: `min(1180px, 100% - 128px)`, centered. At 640px and under: `100% - 40px`.
- Section padding: 72px top and bottom, 44px at 640px and under. Sections are separated by a
  1px `--line` rule; the alternate band uses `--ground2` instead of a second rule.
- One breakpoint, at 640px. In the mockups it is a container query on the page wrapper; a media
  query at the same width is fine on the site.
- Corners: 12px panels and the form, 10px small cards, 8px tiles and the command block, 6px
  buttons and inputs, 5px chips. Panel borders are 1.5px `--line`; rules inside a panel are 1px.
- No shadows. No gradients.
- Focus: a 3px `--accent` outline, 2px away from the element, on everything that takes focus.

## The mark

Two bars on pine: critical over warning.

```html
<svg viewBox="0 0 20 20" width="22" height="22" aria-hidden="true"><rect x="2" y="4" width="16" height="4" rx="1" fill="var(--mk-crit)"/><rect x="2" y="12" width="16" height="4" rx="1" fill="var(--mk-warn)"/></svg>
```

In the header it sits beside the word "VetLayer" (18px, weight 700). The favicon is the same
two bars on a pine square with rounded corners. The mark is never drawn on the light ground.

## Status signs

The two bars of the mark, used as a level. They are drawn in the current text color, not in
the mark's red and yellow, so they hold up on the tints.

| Result | Sign | Word |
|---|---|---|
| Clean | two open bars | Clean |
| Warning | the bottom bar filled | Warning |
| Critical | both bars filled | Critical |
| Rule needs a session or playbooks | two dashed open bars | Needs a session, or Needs your playbooks for R13 |
| Info | a ring with a dot | Info |

A tool that has both critical findings and warnings shows the critical sign.

```html
<!-- clean -->    <svg class="g" viewBox="0 0 16 16" aria-hidden="true"><rect x="2.2" y="2.9000000000000004" width="11.6" height="3.4" rx=".9" fill="none" stroke="currentColor" stroke-width="1.4"/><rect x="2.2" y="9.7" width="11.6" height="3.4" rx=".9" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>
<!-- warning -->  <svg class="g" viewBox="0 0 16 16" aria-hidden="true"><rect x="2.2" y="2.9000000000000004" width="11.6" height="3.4" rx=".9" fill="none" stroke="currentColor" stroke-width="1.4"/><rect x="1.5" y="9" width="13" height="4.8" rx="1.2" fill="currentColor"/></svg>
<!-- critical --> <svg class="g" viewBox="0 0 16 16" aria-hidden="true"><rect x="1.5" y="2.2" width="13" height="4.8" rx="1.2" fill="currentColor"/><rect x="1.5" y="9" width="13" height="4.8" rx="1.2" fill="currentColor"/></svg>
<!-- needs -->    <svg class="g" viewBox="0 0 16 16" aria-hidden="true"><rect x="2.2" y="2.9000000000000004" width="11.6" height="3.4" rx=".9" fill="none" stroke="currentColor" stroke-width="1.4" stroke-dasharray="2.1 1.9"/><rect x="2.2" y="9.7" width="11.6" height="3.4" rx=".9" fill="none" stroke="currentColor" stroke-width="1.4" stroke-dasharray="2.1 1.9"/></svg>
<!-- info -->     <svg class="g" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="5.6" fill="none" stroke="currentColor" stroke-width="1.6"/><circle cx="8" cy="8" r="1.7" fill="currentColor"/></svg>
```

A sign is 16px in a chip and 20px in a rule tile. A sign never stands alone: it comes with its
word in a chip, or with the rule id and a tint in a tile.

Chips: 14px bold text, 5px 9px padding, the sign then the word. Critical is `--crit` on
`--crit-tint`, warning `--warn` on `--warn-tint`, clean `--ok` on `--ok-tint`, info `--soft`
on `--sheet2`. "Needs a session" has no fill, a 1px `--line2` border and regular weight.

## Components

Each is drawn in the mockup named in parentheses.

**Header** (all pages). Pine, 60px tall. The mark and name on the left. On the right: Lint a
server, Rules, Example report, GitHub. The current page is underlined. No Posts link until
there is a library of posts; the `/posts` routes stay. At 640px and under the links move to a
second row under the name.

**Footer** (all pages). Pine. The mark on a tile with the name, the sentence "The vetting
layer for MCP servers. Open source, Apache 2.0.", then Rules, GitHub and Privacy.

**The form** (landing, form-states, could-not-lint, report-gone). A panel with the label
"Server URL", the input, the button "Lint this server", one helper sentence and the option
"Send a header with this run". The option is closed by default and sits at the right end of the
helper line. Opening it shows the header select, the value input and "Used for this one run.
Never logged, never stored." below, and the option itself does not move. At 640px and under the
order is: label, input, the option, the button, the helper sentence, so the option is next to
the input it belongs to. An error is one bold `--crit` sentence with the critical sign,
directly under the input; a bad address also gives the input a `--crit` border. While a run is
in progress the button is off and reads "Reading the tool list", and one bold sentence under the
input says what is happening. The page cannot know how far along the run is, so it shows no
steps or progress. This state comes from the site's one script; without it the form just posts.

**Report card** (landing). One finding as a small card: chip and tool name, rule id and title,
a two by two grid (As served, Parameters, Looks like, Missing), then the fix on `--sheet2`.

**Run line** (landing). Five steps on one line: You paste one URL, `initialize`, `tools/list`,
`tools/call` struck through with a dashed segment and an open dot, You read the report. At
640px and under it is a vertical line down the left.

**Rule columns** (landing, rules). The fifteen rules in their four groups, one column per
group, id in mono then title. One column at 640px and under.

**Two ways table** (landing). Columns "On vetlayer.dev" and "On your machine and in CI", rows
You give it, It does, You get. At 640px and under each row becomes a block with the column
name above each answer.

**Command block and its options** (landing, form-states). A pine block with the command in
mono. Under it "Add options to this command", closed by default, in the same style as the
header option. Open, it shows three groups: What to lint (a server URL, a local server command,
a saved tool list), Options (send a header, fail on warnings too), Output (text, JSON, Markdown,
HTML). Checking one changes the command above. This is done with CSS alone (`:has()` on the
inputs). The Copy button is added by the site's one script; without the script there is no
button and the block selects whole on one click.

**Closing band** (landing, report). Pine. On the landing: "What we found on real servers" and
the email form. On a report: "Five rules need more than a tool list" and the email form.

**Report head** (report). "Lint report", the server name as the title, one line with the tool
count, the date and how long the link is kept, and two quiet buttons: Download JSON, Copy as
Markdown.

**Report panel** (report). One panel. Top row: Tools, Critical, Warnings, then Info only when
it is not zero, then "Fourteen rules" with one sentence. Bottom row: the rule by rule row,
fourteen tiles in the four groups, each with its id and sign on the tint of its result. A tile
links to its rule. At 640px and under the groups stack, four tiles to a row.

**Where to start** (report). The lead sentence at full width, then up to three numbered steps
in three columns, each with a heading, one chip naming the rule and where, and one sentence.
One column at 640px and under.

**Findings** (report, report-by-tool, report-large). A heading with a two-way switch, By rule
and By tool. By rule is the default.
- By rule: only the rules that found something, in rule order, as rows of id, title, chip and
  where. A row opens to one sentence, a table (Tool, As served, What the linter saw), the fix
  and a link to the rule. A table shows eight rows and then "Show the other N tools", closed.
  Under the list, one line names the rules that ran and found nothing.
- By tool: "The whole surface" first, then each tool with findings in the order the server
  lists them: the name in muted mono, the description as served in quotes, the sign with the
  counts said once. A row opens to its findings: chip, rule id and title, what was seen, the fix.
The tool name is always muted mono at body size or smaller. A count is said once per row.

**Rules page rows** (rules). The rule id large on the left, then the title, one sentence of
principle and one of when it fires, then a small card: Severity, and On bikeshop with the
result. For the rules that need a recorded session, playbooks or two tool lists, the second line
is "Checked from" instead. A rule whose sentence says what a check will do starts it with "When it
fires, once the check is built:". After the rules comes one section of running text, "The life of
a tool", set like a post.

**Post page** (no mockup; the made-up post in `tests/long_post.py` shows its parts). The report
page title, the date under it written out ("March 2, 2026"), then the text in one column of
60ch, about 75 characters to a line. Paragraphs are 1.1em apart. The post's first two levels of
heading are the site's section and card headings, the third is 17px bold, and each sits 12px
above its text. Code inside text is on `--sheet2`, also where it breaks over two lines; a code
block is `--code-ink` on `--code-bg` with 8px corners. A quote has a 3px `--line2` bar and
`--soft` text. A table has a 2px `--ink` line under its column names and a 1px `--line` under
each row, and on screen no column is narrower than 8em (5em on a phone). Code and tables that are wider than the
text scroll sideways in their own box, which takes keyboard focus; the page never scrolls
sideways. On paper code wraps, columns may be narrower, nothing scrolls, and the text uses the
whole width.

**Short pages** (could-not-lint, report-gone). A title, one sentence, then the form. The same
layout serves the thanks page and plain errors, with a link home in place of the form.
