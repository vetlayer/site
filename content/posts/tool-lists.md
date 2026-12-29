---
title: What 31,649 tool lists look like
date: 2026-12-29
---
I started VetLayer because there’s no shared standard for what a good MCP server looks like. I’d built one for a B2B product, and the hard parts were deciding what to expose and how to make writes safe. So I wrote down [fourteen rules](/rules) and built a free linter that checks a server against them.

Rules are only useful if they find real problems. In December I ran the linter over the public MCP registry to see what it would find.

## What I did

- I started with the 56,444 hosts in the registry that have a public address, and used one address for each.
- I connected to each one without a key, asked for its tool list and disconnected. The scan said it was VetLayer, and it paused between connections to the same domain.
- 31,649 sent a list. 19,008 asked for credentials, so I left them alone. The other 5,787 didn’t answer, or sent something the linter couldn’t read.
- From each list I kept what any agent gets when it connects: the tools’ names, descriptions, parameters and hints.
- Then the VetLayer linter read all 402,296 tools. It checks nine of the fourteen rules, the ones you can see in a tool list.

I didn’t call a single tool, and I’m not naming any servers.

## Most lists are short, and most only show reads

The median list has six tools, and nine in ten have 24 or fewer.

The linter calls a tool a write when it looks like it changes something. Either the server’s own hint says so, or the tool’s name has a word like “create”, “update” or “delete” in it, or its description starts with one. By that measure, 20,460 servers, about two thirds, don’t list a single write.

Reading is a sensible place to start. The harder work comes next, because people want agents that get things done, and that takes writes.

## One problem makes up 92% of the critical findings

It’s [a write with no confirmation step](/rules#r9). The linter looks for a confirmation parameter, or a second tool that proposes or confirms the change. It found neither on 55,253 of 62,414 writes, or 89%.

The linter counts that once for each tool, so long lists add a lot. Counted by server it’s still the big one: 83% of the servers with a critical finding have it.

A [recent study](https://arxiv.org/pdf/2611.02527) looked at this from the other side. It sampled 1,000 MCP server repositories, read the code, and estimated that about 90% of destructive tools have no confirmation on the server.

## Why a confirmation matters

Say someone asks an agent to refund an order at a bike shop. The agent picks the wrong order. Or it reads a customer’s note that says “refund all of these”, and takes it as an instruction. If the refund tool runs on the first call, the money has moved before anyone looks.

Some clients ask the person before a tool runs, but you don’t get to pick the client your customer’s agent runs in. That’s why I think the confirmation belongs in the tool.

Can an agent get around it? That depends on how it’s built:

- **An instruction** that tells the agent to ask first is the weakest. Nothing checks it, and not every client passes it on.
- **A confirm parameter** is only a little better. The agent can fill it in without asking anyone.
- **Two steps** are better. One call proposes the change and says what will happen, and a second call runs it. It still counts on the agent to stop and ask in between.
- **A yes the agent can’t give** is the strongest. The person approves somewhere the agent can’t reach, and the server checks for it.

A tool list can’t always tell you which one a server has. So a tool that passes this rule still isn’t proof that a person was asked.

## Two thirds of writes don’t say they’re safe to repeat

When a call times out, an agent will often try again. If the first call did go through, the customer can get two refunds.

The usual fix is [an idempotency key](/rules#r11), a value that lets the server spot a repeat and ignore it. A server can also set a hint that says repeating a call does no harm. 41,925 writes, or 67%, have neither.

## Descriptions exist, but many are thin

Only 326 tools have an empty description, so people are writing them. But 91,111 tools, or 23%, have [one under 20 words](/rules#r5). Another 90,674 have a longer one with none of the words that usually say when to use a tool, like “when”, “instead” or “only”.

An agent picks a tool from its name, its description and its parameters. If you have an hour to spend on your server, I’d spend it here.

## One in four had nothing serious

8,079 servers had no critical findings and no warnings. The rules can be met, and plenty of people got there before anyone wrote them down.

## What the numbers leave out

- They describe tool lists as written. They don’t say what a server does when a tool is called, and some may confirm in a way a list doesn’t show.
- Servers that asked for credentials aren’t in here. I’d expect to see more writes among them.
- Whether a tool is a read or a write is the linter’s guess. It will get some wrong.
- About four in five servers also send instructions when a client connects, and some tell the agent to ask before a change. The linter doesn’t read those yet.

## How does yours compare?

More of the totals are on the [scorecard](/scorecard). If you’ve built an MCP server, run the free linter at [vetlayer.dev](/), or `pip install vetlayer` and run it on your own machine. Then [let me know](https://github.com/vetlayer/vetlayer/issues) what you agree with and what you’d change.
