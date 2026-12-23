# Design rules for MCP servers

These are the design rules Vetlayer checks an MCP server's tool surface against; each finding from `vetlayer lint` links to its rule on this page.

## Granularity

**R1. Tools are tasks, not endpoints.** A tool that mirrors one REST endpoint is the wrong unit. Agents reason in tasks ("find the overdue invoices for this account and draft a reminder"), not in resources. Flag: a tool list where more than half the tools map one-to-one onto OpenAPI paths and methods. Severity: critical.

**R2. A direct tool only where a record moves.** Reads can be few and broad (one search tool with good filters beats twelve list endpoints). Writes get their own tool each, because each one needs its own confirmation and its own audit entry. Flag: more read tools than write tools by a factor of three or more. Severity: warning.

**R3. Budget the always-on surface.** Clients degrade as tool count grows: selection accuracy falls, context fills, latency rises. Keep always-on tools under about fifteen. Everything else is a playbook (R13) or a sub-surface the agent enables on demand. Flag: more than 15 tools, or more than 25. Severity: warning at 15, critical at 25.

**R4. Do not ship the same action under two names.** Agents pick by name and description; synonyms split the signal and the metrics. Flag: two tools whose names share a verb and object, or whose descriptions are near-duplicates. Severity: warning.

## Descriptions and parameters

**R5. A description says when to use the tool and when not to.** Minimum: what it does, when to reach for it, what to use instead in the near cases, one example call. Flag: description under 20 words, or missing "when" language. Severity: critical if missing, warning if short.

**R6. Six required parameters at most.** Past that, agents guess. Prefer a few typed parameters over an untyped options object. Flag: more than six required parameters, or any parameter typed as a free-form object with no schema. Severity: warning.

**R7. Enums over free strings where the set is known.** Status values, categories, sort orders. Flag: a string parameter whose description lists allowed values but whose schema has no enum. Severity: warning.

**R8. Errors are instructions.** An error result should tell the agent what to do next: which parameter was wrong, what a valid value looks like, which tool to call instead. Flag (recording only): error results under 15 words, or errors with no tool or parameter named. Severity: warning.

## Writes and safety

**R9. Every write proposes, then confirms, then executes.** The first call returns a human-readable proposal and a single-use token that expires (minutes, not hours). The agent shows the proposal; the user confirms; the second call carries the token and executes. Anything else is refused. Flag: a tool whose name or description indicates a write (create, update, delete, send, post, approve, pay, put, patch, remove, add, set, cancel) and whose schema has no confirmation or token parameter, with no sibling confirm tool. Severity: critical.

**R10. The agent can never do more than the human behind it.** Per-user OAuth, role-scoped tokens, no service credentials behind the surface. Flag (config and recording): a server that accepts a static API key for all sessions. Severity: critical.

**R11. Writes are idempotent.** An idempotency key parameter on every write, so a retried call does not duplicate a record. Flag: write tool with no idempotency key parameter. Severity: warning.

**R12. Cap tool calls per session.** A runaway agent is a cost and a safety problem. Set a limit, refuse past it with a clear message. Flag (recording): sessions over N calls. Severity: warning.

## Playbooks and outputs

**R13. A playbook ships only if the plain-text version works.** A multi-step workflow is a skill file the agent loads, written as instructions a person could follow with the existing tools. If the plain-text version cannot complete with the tools that exist, the playbook is hiding a missing tool. Check: `vetlayer playbook test` runs the plain-text version against recorded sessions. Severity: critical if it needs a tool that does not exist.

**R14. Bound every result.** Inline result size cap (a few tens of kilobytes), paging for lists, a summary with a pointer for large payloads. Flag (recording): results over the cap. Severity: warning.

## Measurement

**R0. Record every session.** None of the above can be verified without a trajectory per session: client, tools called, arguments shape, results, errors, timing, outcome. If the surface is not recorded, its quality is a guess. This is the rule the Vetlayer proxy exists for.
