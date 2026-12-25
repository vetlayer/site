# Fourteen design rules for MCP servers

Each rule says how a tool list should be written for an agent, and when the linter fires. Every finding in a report links to its rule on this page.

## The surface

**R1. Tools are tasks, not endpoints.** Agents reason in tasks, not resources.

- When it fires: Fires when more than half the tool names are a verb and a noun in the shape of a REST endpoint, on a surface of four tools or more.
- Severity: critical
- Checked from: a tool list

**R2. A direct tool only where a record moves.** Reads can be few and broad. Each write gets its own tool, with its own confirmation and audit entry.

- When it fires: Fires when a server has writes and its reads outnumber them three to one or more.
- Severity: warning
- Checked from: a tool list

**R3. Budget the always-on surface.** Every definition is in the model's context on every turn, and selection accuracy falls as the list grows.

- When it fires: Fires as a warning over 15 tools, and as critical over 25.
- Severity: warning, critical
- Checked from: a tool list

**R4. Do not ship the same action under two names.** Synonyms split the agent's choice and your metrics.

- When it fires: Fires for two tools with the same verb and object, or with near-identical descriptions unless their names say different actions.
- Severity: warning
- Checked from: a tool list

## Each tool

**R5. A description says when to use the tool and when not to.** The description is the only documentation an agent reads: what the tool does, when to reach for it, what to use instead, one example call.

- When it fires: Critical if the description is empty, a warning under 20 words, info when nothing says when to use it.
- Severity: critical, warning, info
- Checked from: a tool list

**R6. Six required parameters at most.** Past six, agents guess, and they guess plausibly.

- When it fires: Fires past six required parameters, and for a free-form object parameter with no schema.
- Severity: warning
- Checked from: a tool list

**R7. Enums over free strings where the set is known.** With an enum, an agent cannot pass a value the server will reject.

- When it fires: Fires when a string parameter's description lists its allowed values and the schema has no enum.
- Severity: warning
- Checked from: a tool list

**R8. Errors are instructions.** An error tells the agent what to do next: which parameter was wrong, what a valid value looks like, which tool to call instead.

- When it fires: Fires for an error of fewer than 15 words, or one that names no tool and no parameter.
- Severity: warning
- Checked from: a recorded session

## Writes and safety

**R9. Every write proposes, then confirms, then executes.** The first call returns a proposal and a single-use token. The second carries the token.

- When it fires: Fires for a write with no confirmation parameter and no propose or confirm tool beside it. A warning when the word that marks it as a write is run, execute or resolve.
- Severity: critical, warning
- Checked from: a tool list

**R10. The agent can never do more than the person behind it.** Per-user OAuth with role-scoped tokens.

- When it fires: Fires for one static key shared by every session.
- Severity: critical
- Checked from: a recorded session

**R11. Writes are idempotent.** Agents retry and networks drop.

- When it fires: Fires for a write with no idempotency key parameter, unless it sets idempotentHint to true.
- Severity: warning
- Checked from: a tool list

**R12. Cap tool calls per session.** A runaway agent is a cost problem and a safety problem at once.

- When it fires: Fires for sessions past the cap with no clear refusal.
- Severity: warning
- Checked from: a recorded session

## Workflows and results

**R13. A playbook ships only if the plain-text version works.** If steps a person could follow cannot finish with the tools that exist, the playbook is hiding a missing tool.

- When it fires: Fires for a playbook that names a tool the server does not have.
- Severity: critical
- Checked from: your playbooks

**R14. Bound every result.** Cap inline results, page every list, and return a summary with a pointer for large payloads.

- When it fires: Fires for a result larger than the cap.
- Severity: warning
- Checked from: a recorded session
