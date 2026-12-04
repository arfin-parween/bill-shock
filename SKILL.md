---
name: bill-shock
description: Find the code paths that can run up a surprise cloud or AI bill, put a ceiling on each one, and show the daily cost before and after. Covers LLM API calls (Anthropic, OpenAI, Gemini, Bedrock), SMS/email sends, serverless triggers, queues and other pay-per-use services. Use whenever code calls a paid API, before launching or deploying an app that uses one, when the user asks "how much will this cost", "can this blow up my bill", "add rate limiting", "cost review", "set a budget", or mentions a surprise invoice, runaway agent, or API key abuse. Also use after writing any endpoint, loop, agent or job that calls an LLM or other metered service, even if the user didn't ask about cost.
---

# Bill Shock

Pay-per-use APIs turn ordinary bugs into invoices. A retry loop, a public endpoint, or an agent with no step limit is harmless in testing and costs thousands of dollars once a bot finds it or a model gets stuck. The fix is rarely hard; the problem is that nobody asked "what's the most this can cost in one day?"

This skill asks that question for every paid code path, answers it with numbers, and makes sure each answer has a ceiling.

## The workflow

### 1. Find every paid call

Run the scanner for a first pass:

```bash
python <skill-dir>/scripts/scan.py <project-dir>
```

It parses Python (including calls through your own helper functions) and does a lighter pass on JS/TS. It flags paid calls in unbounded loops, public endpoints with no visible auth or rate limit, missing or huge `max_tokens`, top-tier models, caller-controlled prompt size, and uncached system prompts.

The scanner is a lead generator, not a verdict. Read the code around each finding, and also look for paid services it doesn't know about: search the dependencies (package.json, requirements.txt, pyproject.toml, go.mod) for SDKs of metered services, then grep for their calls. `references/hazard-catalog.md` lists the patterns to look for by service type, including non-LLM ones like SMS, serverless recursion, queues, logging and egress.

### 2. Trace each path from trigger to invoice

For every paid call, follow it back to what starts it and write down the multipliers:

- **Who can trigger it, and how often?** An authenticated user with a rate limit, a cron job every 5 minutes, or anyone on the internet?
- **How many paid calls per trigger?** One, one per item of a list, one per retry, one per agent step?
- **How big is each call?** Input tokens (system prompt + user content + history), output tokens (`max_tokens`), or units (SMS segments, emails, GB).
- **What stops it?** A loop bound, a size check, a timeout, a budget, or nothing.

A path with "nothing" anywhere in that chain has no ceiling. Those come first.

### 3. Put numbers on it

Write the multipliers to an assumptions file and run the estimator:

```bash
python <skill-dir>/scripts/estimate.py assumptions.json
```

Each factor gets an `expected` value (a normal day) and a `worst` value (everything the code allows); `null` means unbounded, with a `why`. The format is in the script's docstring, and `examples/support-bot/*/assumptions.json` shows a full example.

Be honest with the inputs:

- **Prices:** use the provider's current pricing page and record the date. If you can't check, say so and ask the user instead of guessing a number.
- **Traffic:** use real numbers if the user has them (analytics, logs, current invoices). Otherwise make a clearly labelled assumption and say it is one.
- **Worst case** means what the code permits, not what seems likely. A bot doesn't care what's likely.

### 4. Add ceilings, cheapest fix first

Work through the paths with no ceiling first, then the expensive normal-day ones. Typical fixes, roughly in order of effort:

1. **Bound every loop** around a paid call: max retries (catch only the errors worth retrying), max agent steps with a hand-off when hit, max items per request.
2. **Cap each call:** a `max_tokens` sized to the real output, truncated user content, history trimmed to the last N turns or a token budget.
3. **Gate the entry point:** authentication, per-user/per-key rate limits, and for SMS/email: cooldowns, per-recipient daily limits, a country allowlist, and a CAPTCHA if it's pre-login.
4. **A global daily budget in code** that refuses paid calls once reached, tracking actual spend from the API's usage data. Then recommend the provider-side spend limit or billing alert as a second line of defence; don't rely only on alerts, since they fire after the money is spent.
5. **Cut the normal-day cost:** the smallest model that does the task well (classification rarely needs the top tier), prompt caching for large repeated system prompts, batching, caching identical requests.

Keep the user's features working. If a limit changes behaviour users will notice (a 429, an escalation to a human, a shorter chat memory), say so in the report rather than hiding it.

Match the project's existing patterns: use its rate-limit library, middleware, config system and error format if it has them, rather than adding new ones. In-memory counters are fine for a demo or a single instance; with several instances, the counters need a shared store (Redis, the database). Say which one you used and why.

### 5. Re-run and report

Re-run the scanner and the estimator on the fixed code, then report:

```
## Bill shock: <project>

|                    | Normal day | Worst day |
|--------------------|-----------:|----------:|
| Before             | $725       | no limit  |
| After              | $152       | $340      |

Prices: <source, date>. Traffic: <real data or "assumed: ...">.

| Path | What could run away | Fix | Ceiling now |
|---|---|---|---|
| POST /chat | anyone can call it; client sends unlimited history | API key + 30 req/min; last 20 messages; max_tokens 1024 | daily LLM budget $100 |
...

Behaviour changes users will notice: <list>
Still needs you: <e.g. set a spend limit in the provider console, choose the budget amount>
```

Keep it to what the user needs to decide or do. The tables are the proof.

## Scope

- **Quick check** (one new endpoint or function): trace just that path, fix it, give its normal and worst-day numbers in two lines.
- **Full review** (before a launch): every paid path, the full report.
- If the code has no paid calls, say so in one line and stop.

Never weaken security or correctness to save money (e.g. removing auth retries on payment webhooks, or dropping logs needed for audits). If a cost fix has a trade-off like that, present it as a choice for the user.
