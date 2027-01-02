---
title: New MCP, same tool lists
date: 2027-01-04
---
MCP had its biggest change in July. People call it MCP 2.0, though officially it’s just [the 2026-07-28 version](https://modelcontextprotocol.io/specification/2026-07-28/changelog). I wanted to know whether the servers that moved to it are any better for the agents using them. Some things look better. The protocol doesn’t do the rest for you.

## What changed

Most of it is about how a client and a server talk:

- **Sessions are gone.** Every request stands alone, so any copy of your server can answer it.
- **A server asks in a new way.** It can answer a call with “I need something from the person”, and the client comes back with the answer.
- **Tool lists can be cached.** A server says how long its list stays fresh.
- **Requests say what they’re for.** The tool’s name is in a header, so a gateway can route or refuse a call without reading the whole message.

None of it says what makes a good tool.

## Who has moved

In December I read the tool lists of 31,649 public servers. Counting one server for each domain, 28% answered in the new version. [Another survey](https://dev.to/dailycronmedia/we-probed-4000-mcp-servers-31-speak-the-new-stateless-version-ni5) got 31% from a smaller sample the same week. That’s fast for a change this big, five months in.

## Are they better?

In some ways. Here’s the same linter run, split by version, one server for each domain:

| Servers with | New version | Older versions |
| --- | --- | --- |
| Read or write labels on their tools | 95% | 78% |
| A description under 20 words | 39% | 49% |
| More than 25 tools | 10% | 10% |
| A critical finding | 38% | 35% |
| A write with no confirmation, of those with writes | 95% | 84% |

The newer servers describe and label their tools better. They show a confirmation less often. Part of that gap may be the labels themselves, because a write that’s labeled as one is easier for the linter to spot. Either way, moving to the new version didn’t bring the confirmation with it. These are two groups of servers, so I can’t say the version causes any of this.

## Most servers send more than tools

A tool list says what an agent can do. It doesn’t say how to do a whole job with those tools. MCP gives a server three ways to add that:

- **Instructions:** a text the server hands over when a client connects.
- **Prompts:** templates a person can pick from.
- **Skills:** written steps an agent loads when it needs them. They aren’t part of the July version. They became [an official extension](https://modelcontextprotocol.io/extensions/skills/overview) in September.

So on December 28 I went back to the servers that had sent a tool list, once each, and looked at what else they send. 31,291 answered again. Counting one server for each domain:

| Servers that send | All | New version | Older versions |
| --- | --- | --- | --- |
| Instructions | 84% | 88% | 82% |
| At least one prompt | 12% | 16% | 11% |
| At least one skill | 1.4% | 4.0% | 0.3% |
| Tools only | 15% | 11% | 17% |

Two things stood out.

Almost everyone writes instructions. The typical one is about 100 words, and the same text rarely turns up on two domains. Servers with a write say more: a typical 161 words, against 87 for the rest. In a sample of 40, about 30 told an agent how to do a job with the tools. The rest described the service, and several carried prices or a link to the site.

About one in four of those instruction texts uses a word for sign-in, permissions, or an organization or workspace: 38% of servers with a write tool, 20% of those without. A word is not guidance. In a sample of 40, about half told the agent whose data it acts on or what it may do.

Skills are still rare, and they come with the new version: 4.0% of those servers have one, against 0.3% of the older ones.

The linter doesn’t read any of this yet. Instructions usually go to the agent as soon as a client connects, before it has picked a tool, so they deserve the same care as a tool description.

[Rule 13](/rules#r13) covers skills, which it calls playbooks. If a person couldn’t finish the steps with the tools that exist, the skill is hiding a missing tool.

## Where MCP is going

The next version is [planned for March 30, 2027](https://modelcontextprotocol.io/development/roadmap). Three things on the roadmap matter most for tool design:

- **Finding tools as you need them.** Today a client usually takes in the whole list. If agents can look tools up instead, long lists will hurt less, and my rule about keeping them short will need another look.
- **Knowing which agent is asking, and for whom.** Agents would get an identity of their own, or act for a person with that person’s limits. The roadmap also mentions telling a person at the keyboard from an agent running alone.
- **Clearer results.** The way a tool returns its answer is being redesigned, because clients and servers have read it differently.

The protocol is getting better at saying who’s asking and what they can reach. What a tool should do, and which ones need a person’s yes, is still left to whoever builds the server.

## Where VetLayer fits

That’s the part I’m working on. The rules should keep up with the protocol, so I’ll go back over them with each release and say what changed.

There’s already one thing the linter can’t see. A server can ask the person partway through a call, and nothing in a tool list says whether it does. To know, you have to watch a call happen. Recording what agents do with a server, and holding a write until someone says yes, are what I’m building next.

Have you moved a server to the new version? [Tell me](https://github.com/vetlayer/vetlayer/issues) what broke, or what got easier.

## About these numbers

- “New version” means the server answered our client in the 2026-07-28 version. I didn’t test whether it follows all of it.
- Servers that asked for credentials aren’t in here.
- They describe tool lists as written, not what a server does when a tool is called.
- The numbers on instructions, prompts and skills are from a second run on December 28, 2026. I asked each server for its lists and didn’t open a single prompt or skill. No tool was called in either run.
- The count of words for sign-in, permissions and organizations is of instruction texts, one server for each domain. The scan can’t tell which servers have many users.
