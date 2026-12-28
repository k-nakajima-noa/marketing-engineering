# Changelog

## Unreleased

Steps that Claude used to do by hand now run in scripts.

- Every `SKILL.md` runs its scripts as `python3 ${CLAUDE_SKILL_DIR}/scripts/<name>.py`, so they work whatever the current folder is.
- New shared commands: `mkt_common.py record` (history entries), `save` (commit and push the data repository), `config show|set|unset` (checked values).
- Fetch scripts save into the data repository and the next step reads the latest result by default; default periods follow each skill's rule in the data repository's time zone.
- API calls retry briefly on HTTP 429 and, when safe to repeat, on temporary server errors.
- New scripts: `fetch_pages.py` (01), `import_ads_csv.py` (04), `import_posts_csv.py` (05), `serp_pages.py` and `sitemap_pages.py` (07), `render_variants.py` (10); `ad_patterns.py`, `post_rank.py` and `cluster_mentions.py` combine several inputs; `theme_performance.py --base-url`; `rank_drop.py` adds year-ago, site-wide and page-status facts; `compare_change.py` fetches before/after numbers from GA4.
- Fixes: listening trends compare each group's share of all mentions (not raw counts); theme performance compares normalised URLs.
- Setup guidance: `mkt_common.py setup --skill <skill>` lists what a skill can do for the product now and, for everything else, the settings, the credential (with the least permission and where to put it) and the domains it needs; every skill starts with it, and `--probe` tests the free connections. The README's per-skill table is written from the same list (`SKILL_SETUP`).
- Three or more test cases per skill under `evals/<skill>/<case>/`, the plugin's eval directory. Each case checks that the skill fired and builds its starting data repository with `tools/eval_fixture.py`. `tools/run_evals.py` runs them inside the current Claude session after every change to a skill: it builds the workspaces, records the commands and checks them against the graders; no second Claude is started.
- Messages: an API that refuses a request with 401 or 403 says when no credential was sent from the environment variables; `outreach.py add` prints the ID of each lead it added; support grouping prints each group's stages as plain counts. `snapshot_diff.py` prints the changed lines and `rank_drop.py` the positions before and after. A config value whose fields are all empty counts as not set.
- Exports: CSV files in UTF-16 or Shift_JIS, tab-separated files and title lines are read; numbers with a decimal comma need `--decimal-comma`; ambiguous numbers and dates are refused.
- Funnels (02, 13) come from the GA4 funnel report, which counts people who did the steps in order. 02 compares the period with the preceding one and the same period a year earlier; 13's before/after check adds the same days a year earlier.
- Search Console periods end on the last day with data; recovery checks in 09 use the same days a year earlier.
- Ads (04): Meta ads use link clicks instead of all clicks; click-through and conversion rates are each tested, with the Holm adjustment; status changes are checked by reading the ad back.
- AI search (12): Perplexity is asked through its Agent API (the Sonar chat completions API ended on 2026-09-27), and the cost settled is the one the API reports; each question is asked several times; Claude's own answers are kept apart from the engines; brand names are matched as whole words.
- Video variants (10): the number of views needed comes from the original's results and the smallest lift worth finding.
- Spending: two runs cannot use one grant at once; a reservation is returned only for what certainly cost nothing; the actual cost is settled from the usage the API reports.
- Safety: web pages are read only from public addresses and robots.txt is checked again after a redirect; a page robots.txt refuses can only be added from the user's own copy; API calls do not follow redirects to another host; the Meta ad library link no longer carries the access token; `save` commits only the product data and refuses files that look like credentials; listening data drops email addresses, phone numbers and personal URLs; support grouping saves no message text.
- WordPress (07, 09): a public, scheduled or private post is never changed; the rewrite is saved as a proposal with its diff.

## 0.1.0 - unreleased

First version.

- Sixteen skills: `mkt-00-context` to `mkt-15-lifecycle`
- Shared library (`lib/mkt_common.py`): private data repository, spending cap with grants (default 0), two-proportion test, text clustering for Japanese and other languages, Search Console / GA4 / X API helpers
- Claude Code plugin and marketplace manifests; ZIP archives for the Claude app
- CI: sync check, tests on Python 3.10-3.13, packaging; release workflow
- Credentials: every credential travels in a request header (never in a URL), so Meta, Instagram (Facebook Login) and YouTube work with network secrets; Search Console uses searchconsole.googleapis.com so it does not share a host with YouTube; the Google access token is reused until it expires and an expired refresh token gives a clear message; `mkt_common.py credentials` shows which variables are set (names only) and `--probe` tests connections with free read-only requests; next-page links from APIs are followed only on the same host; `wp_draft.py` sends the WordPress password only to `site_url` (or its subdomains) or `cms_site_url`; README lists, per service, the environment variables, the network secret host and header, and how to get the credentials
