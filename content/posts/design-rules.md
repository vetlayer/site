---
title: What a good MCP server looks like
date: 2026-12-25
---
I think the future of B2B SaaS is headless. More and more users will lean on their agents instead of logging in themselves. A person asks an agent to close a ticket or send an invoice, and the agent calls the product’s tools directly. Enterprise customers are already asking their vendors for this, usually as an MCP server.

The protocol is the easy part. I built one of these servers for a B2B product, and what took work was deciding what to expose, making writes safe, and knowing whether agents were getting anywhere.

An agent picks a tool from its name, its description and its parameters. It can’t ask what you meant, and it won’t tell you when it guessed. The tool list has to do the job a UI used to do.

There’s no shared standard yet for what a good MCP server looks like, so I’m trying to build one in the open. It starts with fourteen design rules. A few of them:

- Tools are tasks, not endpoints.
- A description says when to use the tool and when not to.
- Every write proposes, then confirms, then executes.
- The agent can never do more than the person behind it.

The rest are on the [rules page](/rules), each with what it checks and why it matters.

In December I scanned 56,444 hosts in the public MCP registry for their tool lists. 31,649 sent one, and 36% of those had at least one finding the linter marks critical. I don’t read that as carelessness. Nobody had a standard to build to.

VetLayer is the open source project around those rules. Today it reads a server’s tool list and shows you what to fix first. Recording what agents do with a server, and guarding its writes, come next. The goal is the infrastructure for running MCP servers securely.

You can paste a server’s URL at [vetlayer.dev](/) and get a report in a few seconds, or `pip install vetlayer` and run it on your own machine. The code is on [GitHub](https://github.com/vetlayer/vetlayer). If you have built one of these and the rules match what you learned, or don’t, I’d like to hear about it.
