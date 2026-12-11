# Marketing Engineering skills for Claude

[日本語](README.ja.md)

Sixteen skills that turn day-to-day marketing work into repeatable systems that Claude runs with you: competitor monitoring, growth analysis, ads, social, SEO, citations in AI search, conversion, outreach and lifecycle messaging.

- **Deterministic work runs in scripts.** Fetching, counting, comparing with last time and statistical tests are done by bundled Python scripts (standard library only), so results are reproducible.
- **Judgement stays with Claude.** Interpreting changes, choosing messages, writing copy and code.
- **Decisions stay with you.** Publishing, posting, sending, changing ads and changing your product always need your approval in chat. Scheduled runs stop at drafts.
- **Money is never spent by default.** Paid APIs and services have a limit of 0. Claude warns, estimates from the official price, asks how much you allow, and the scripts refuse to go beyond it.
- **Your data stays private.** Results are written to a separate private repository you own, never to this one.

## The skills

| Skill | What it does | Free route | Paid route (only when you ask) |
|---|---|---|---|
| `mkt-00-context` | Sets up the data repository, records a product's basic information, manages the spending cap | - | - |
| `mkt-01-competitor-watch` | Tracks competitors' pages, pricing, releases, hiring, social and ads; proposes positioning changes | Web pages, diff with last run | X API |
| `mkt-02-growth-strategy` | Finds the stuck step from discovery to payment and proposes actions with success metrics | GA4, your database, statistical test | Data aggregation services |
| `mkt-03-competitor-ads` | Finds long-running and repeated competitor ads; writes your scripts and briefs | Ad library website and API | Ad research services |
| `mkt-04-ad-rotation` | Detects creatives whose conversion rate dropped; swaps them after approval without budget changes | Meta and Google Ads reporting APIs | Data connectors |
| `mkt-05-social-content` | Finds what works in your genre, writes post scripts, learns from your results | YouTube API, Instagram insights, public pages | X API |
| `mkt-06-social-listening` | Groups what prospects complain about and ask; turns it into topics, messages and FAQ | Web search | X API |
| `mkt-07-seo-articles` | Keyword research, intent grouping, writing, drafts in the CMS | Search Console, web search, WordPress | SEO tools |
| `mkt-08-programmatic-seo` | Generates pages from data, publishes small batches, expands proven themes | Templates, Search Console | SEO tools |
| `mkt-09-rank-recovery` | Detects ranking drops, rewrites, tracks recovery | Search Console | SEO tools |
| `mkt-10-ugc-variants` | Plans one-change variants of a winning video and compares them (rights checked first) | Planning, free editing, statistics | AI video and voice services |
| `mkt-11-earned-media` | Finds comparison articles and press requests; prepares materials; one approved request at a time | Web search, tracker | Press databases |
| `mkt-12-ai-search-citations` | Measures how often AI answers mention and cite you and competitors; proposes content | Claude's own search answers | OpenAI and Perplexity APIs |
| `mkt-13-cvr-improvement` | Finds landing-page drop-off, fixes it as code, checks the effect | GA4, statistics | Testing and recording tools |
| `mkt-14-outreach` | High-intent prospects, one individual approved message each, results by signal | Web search, tracker with anti-spam checks | Contact databases |
| `mkt-15-lifecycle` | Behaviour-based guidance built into the product, improved from support messages | Rules check, sizing, grouping | Messaging services |

Every skill works on its own, so you can use it on a product built anywhere. You can also call them from your own development workflow at the right stage (for example `mkt-00`, `mkt-01`, `mkt-06` and `mkt-12` when a product is set up; `mkt-13` and `mkt-15` when its measurement and onboarding are designed; the rest at release).

## Install

### Claude Code (plugin)

```
/plugin install marketing-engineering --marketplace k-nakajima-noa/marketing-engineering
```

Or add the marketplace first and install from it:

```
/plugin marketplace add k-nakajima-noa/marketing-engineering
/plugin install marketing-engineering@marketing-engineering
```

### Claude app (claude.ai, desktop, mobile)

1. Download the ZIP files of the skills you want from the [latest release](https://github.com/k-nakajima-noa/marketing-engineering/releases). Always include `mkt-00-context`.
2. Make sure code execution is on (Settings → Capabilities).
3. Go to Customize → Skills → "+" → "Create skill" → "Upload a skill" and upload each ZIP.

### Manually

Copy the folders under `skills/` to `~/.claude/skills/`.

## First run

1. Create a **private** repository for data (for example `marketing-engineering-data`) and make it available to Claude (clone it, or attach it to the session).
2. Ask Claude: "Set up marketing for <product> with mkt-00". It marks the data repository, creates `products/<slug>/`, reads what already exists (your site, `docs/PROJECT.md`...) and asks only for what is missing.
3. Then ask for any skill, for example "Run competitor watch for <product>".

## Network access

Scripts call these hosts. Allow them only when you use the skill (see the common rules in each `SKILL.md` for the steps in the Claude app, Claude Code cloud environments and Claude Code on your machine).

| Host | Used by |
|---|---|
| `*.googleapis.com` | Search Console, GA4, YouTube, Google Ads (02, 04, 05, 07, 08, 09, 13) |
| `graph.facebook.com` (`graph.instagram.com`) | Meta Ad Library, Meta ads reporting and status, Instagram insights (03, 04, 05) |
| `api.x.com` | X API, paid route only (01, 05, 06) |
| `api.openai.com`, `api.perplexity.ai` | Paid route of 12 |
| Your WordPress domain | Drafts from 07 |

## Credentials

Pass them as environment variables or, in cloud environments, as network secrets. Never commit them.

| Variable | For |
|---|---|
| `GOOGLE_ACCESS_TOKEN`, or `GOOGLE_REFRESH_TOKEN` + `GOOGLE_CLIENT_ID` + `GOOGLE_CLIENT_SECRET` | Search Console, GA4, Google Ads |
| `GOOGLE_ADS_DEVELOPER_TOKEN`, `GOOGLE_ADS_LOGIN_CUSTOMER_ID` | Google Ads |
| `YOUTUBE_API_KEY` | YouTube Data API |
| `META_ACCESS_TOKEN` | Meta Ad Library and Marketing API |
| `IG_ACCESS_TOKEN` | Instagram insights |
| `X_BEARER_TOKEN` | X API (paid) |
| `OPENAI_API_KEY`, `PERPLEXITY_API_KEY` | AI search APIs (paid) |
| `WP_USER`, `WP_APP_PASSWORD` | WordPress drafts |
| `MKT_TIMEZONE` (optional) | Time zone when the data repository does not set one |

## Money and safety

- The spending limit is 0 unless you approve an amount for a specific request. Grants are recorded in `budget.json` with the price source and exchange rate, and closed when the request is done.
- Scripts reserve the cost before each paid call and refuse calls that would exceed the grant or whose price is unknown.
- Outreach (`mkt-14`) rejects near-identical messages to different people, requires the sender and an opt-out sentence, sends at most one message per lead unless they reply, and enforces a daily limit you set.
- `mkt-10` refuses to plan changes to a person's face or voice without recorded consent.
- Personal data is not stored: social listening drops names and handles; support messages are masked; lifecycle sizing saves counts only.

## Responsible use

You are responsible for following the terms of service of every platform you use with these skills and the laws that apply to you (advertising, anti-spam, privacy, copyright, publicity rights). The skills are written to respect them, not to work around them. Do not use them to scrape at scale, to evade rate limits or logins, or to send unsolicited bulk messages.

## Development

```
python3 tools/sync.py          # copy lib/common_rules.md and lib/mkt_common.py into every skill
python3 -m pytest              # tests (no network)
python3 tools/package.py       # build dist/<skill>.zip
claude plugin validate .       # check the plugin and marketplace manifests
```

- `lib/mkt_common.py` and `lib/common_rules.md` are the single sources. Never edit the copies inside `skills/`.
- See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[Apache License 2.0](LICENSE)
