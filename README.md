# bill-shock

**Day 2 of [30 Days of Claude Skills](https://github.com/arfin-parween/30-days-of-claude-skills)**

![Before and after: the support bot's normal day costs $725 and its worst day has no limit; after the skill, $152 a normal day and at most $340 on the worst day](assets/before-after.png)

Your AI built a support bot. It works. Its worst-case daily bill has **no limit**.

`bill-shock` makes Claude find every code path that can run up a surprise cloud or AI bill, put a ceiling on each one, and show the cost before and after.

```
BEFORE                      Normal day     Worst day     AFTER                        Normal day     Worst day
POST /tickets/triage              $369      no limit     POST /tickets/triage              $1.29    budget cap
POST /chat                        $200      no limit     POST /chat                       $39.20    budget cap
POST /agent/resolve             $76.80      no limit     POST /agent/resolve              $20.16    budget cap
POST /login/otp                 $80.00      no limit     prompt cache writes              $11.52        $11.52
                                                         POST /login/otp                  $80.00          $240
                                                           daily budget cap: llm                     max $100
Total per day                     $725      no limit     Total per day                      $152          $340
```

That's real output from [`examples/support-bot`](examples/support-bot): the same four endpoints, before and after. Token prices are from claude.com/pricing (Oct 2026); traffic numbers and the SMS price are stated assumptions in the `assumptions.json` files. Run it yourself:

```bash
git clone https://github.com/arfin-parween/bill-shock
cd bill-shock
python scripts/scan.py examples/support-bot/before
python scripts/estimate.py examples/support-bot/before/assumptions.json
python scripts/estimate.py examples/support-bot/after/assumptions.json
```

## What was wrong with the "before" app

All of it is typical first-draft code, and all of it worked in testing:

| Endpoint | What could run away |
|---|---|
| `/tickets/triage` | Public; one call per ticket for any number of tickets; retries forever until the model returns clean JSON; top-tier model to pick one of three labels; `max_tokens=64000` |
| `/chat` | Public; the client sends the whole conversation every turn, so input size is whatever the caller sends |
| `/agent/resolve` | Public; loops until the model says "RESOLVED", which a stuck model never does |
| `/login/otp` | Sends an SMS to any number, any number of times: an open door for SMS pumping fraud |

The fix keeps every feature: API keys and rate limits, bounded retries and agent steps, trimmed history, the smallest model that fits each task, prompt caching for the 8k-token system prompt, OTP cooldowns and a country allowlist, and a **daily budget in code** that refuses paid calls once it's reached.

## What Claude does with this skill

1. Finds every paid call with [`scripts/scan.py`](scripts/scan.py) (Python AST, follows your helper functions; lighter pass for JS/TS), plus SDKs it spots in your dependencies.
2. Traces each one from trigger to invoice: who can call it, how many paid calls per trigger, how big each call is, and what stops it.
3. Puts numbers on it with [`scripts/estimate.py`](scripts/estimate.py): normal day vs worst day, from an assumptions file you can read and argue with. Unbounded factors show as **no limit**, with the reason.
4. Adds ceilings, cheapest fix first, using your project's existing patterns.
5. Re-runs both scripts and reports the before/after, plus anything that needs you (like setting a spend limit in your provider's console).

It covers LLM APIs (Anthropic, OpenAI, Gemini, Bedrock) and the non-LLM traps too: SMS, serverless recursion, poison queues, pay-per-scan queries, egress and logging. See the [hazard catalog](references/hazard-catalog.md).

It triggers when code calls a paid API, before a launch, or when you ask things like *"how much will this cost?"*, *"can this blow up my bill?"* or *"add rate limiting"*.

## Install

**Claude Code** (all projects):

```bash
git clone https://github.com/arfin-parween/bill-shock ~/.claude/skills/bill-shock
```

For one project only, clone it into `.claude/skills/bill-shock` inside that project. To update: `git -C ~/.claude/skills/bill-shock pull`

**Claude.ai**: download the repo as a ZIP (Code → Download ZIP) and upload it under Settings → Capabilities → Skills.

## Requirements

Python 3.8+ for the two scripts (standard library only). The skill itself works with any language; the scanner's deep analysis is Python, with a lighter pass for JavaScript/TypeScript.

## Honest limits

- The scanner finds leads, not proof. Claude reads the code around each one before calling it a problem.
- Estimates are only as good as their assumptions. The skill asks for your real traffic and current prices, and labels anything it had to assume.
- A budget in code is a backstop, not a substitute for a spend limit in your provider's console. Set both.

## Contributing

Contributions are welcome, including your first one. [CONTRIBUTING.md](CONTRIBUTING.md) shows how to set up and check a change.

## License

MIT
