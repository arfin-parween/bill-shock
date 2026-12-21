# Contributing

Thanks for helping out! First-time contributors are welcome.

## Pick something to work on

- Look for issues labelled [`good first issue`](https://github.com/arfin-parween/bill-shock/issues?q=is%3Aopen+label%3A%22good+first+issue%22) or [`help wanted`](https://github.com/arfin-parween/bill-shock/issues?q=is%3Aopen+label%3A%22help+wanted%22). If there are none, open one with your idea or the bug you found.
- Comment on the issue before you start, so two people don't do the same work.
- For anything bigger than a small fix, wait for an answer before you write the code.

## Set up

You need Python 3.8 or newer. If `python3` isn't found, use `python`, or the other way round. There's nothing to install. Fork the repo on GitHub, then:

```bash
git clone https://github.com/<your-username>/bill-shock
cd bill-shock
git switch -c my-change
```

## Check your change

The example has a broken version and a fixed one. Run the check on both, each time from the top folder of the repo.

The broken version:

```bash
python scripts/estimate.py examples/support-bot/before/assumptions.json
```

You should see a total of **$725** a day with **no limit** on the worst day.

The fixed version:

```bash
python scripts/estimate.py examples/support-bot/after/assumptions.json
```

You should see **$152** and **$340**.

Then run `git status` to confirm that only the files you meant to change have changed.

## Open a pull request

- Keep each PR to one fix or feature.
- Write `Fixes #<issue number>` in the description if it closes an issue.
- Say what you changed and paste the last lines of both checks.
- If you change an option or the output, update `SKILL.md` and `README.md` too.

## Guidelines

- Never guess a price. A changed price needs a link to the provider's pricing page in the PR.
- The scripts use only what comes with Python. Please don't add dependencies.
- Keep it working on Windows, macOS and Linux.

## Where things are

| Path | What it is |
|---|---|
| `SKILL.md` | The instructions Claude follows |
| `scripts/estimate.py` | Turns a file of assumptions into cost per day |
| `scripts/scan.py` | Finds suspicious lines in the code |
| `references/` | Details Claude reads when it needs them |
| `examples/support-bot` | The demo from the README |
| `evals/` | Test cases for the skill itself |
