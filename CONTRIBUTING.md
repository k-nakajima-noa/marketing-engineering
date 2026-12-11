# Contributing

Thank you for helping. Issues and pull requests are welcome in English or Japanese (日本語でも歓迎します).

## Principles every change must keep

1. **Deterministic work in scripts, judgement in SKILL.md.** If a step always gives the same answer for the same input, it belongs in a script with tests.
2. **Standard library only.** Scripts must run with `python3` and nothing else installed.
3. **No money by default.** Any paid call goes through `charge()` with a unit price and its source. No hard-coded prices.
4. **Approval before anything leaves your hands.** Publishing, posting, sending and changing ads or products are never automated without approval, and never in scheduled runs.
5. **No data in this repository.** Data goes to the user's private data repository (`require_data_repo` enforces it).
6. **Respect platforms and people.** Official APIs and public pages at a human pace; no scraping at scale, no login or rate-limit workarounds, no storing personal data that is not needed.
7. **Check facts.** API endpoints, limits and prices in code and docs must come from official documentation; link it in the pull request.

## Workflow

```
python3 tools/sync.py      # after editing lib/
python3 -m pytest
python3 tools/package.py
claude plugin validate .   # if you have Claude Code
```

- Edit `lib/mkt_common.py` and `lib/common_rules.md`, never the copies under `skills/`. CI fails if they are out of sync.
- Add tests for every script change. Tests must not use the network; pass a fake `http` function.
- Keep SKILL.md instructions concrete: which script, which input, what Claude decides, what needs approval.
- Update `CHANGELOG.md`.

## Adding a skill

Use the next number (`mkt-16-...`), a `SKILL.md` with `name` equal to the folder name, the COMMON RULES markers, a `scripts/` folder, and tests in `tests/`. Explain in the pull request which marketing task it covers and why it cannot be an extension of an existing skill.
