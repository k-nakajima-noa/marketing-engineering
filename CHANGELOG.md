# Changelog

## Unreleased

Steps that Claude used to do by hand now run in scripts.

- Every `SKILL.md` runs its scripts as `python3 ${CLAUDE_SKILL_DIR}/scripts/<name>.py`, so they work whatever the current folder is.
- New shared commands: `mkt_common.py record` (history entries), `save` (commit and push the data repository), `config show|set|unset` (checked values).
- Fetch scripts save into the data repository and the next step reads the latest result by default; default periods follow each skill's rule in the data repository's time zone.
- API calls retry briefly on HTTP 429 and, when safe to repeat, on temporary server errors.
- New scripts: `fetch_pages.py` (01), `import_ads_csv.py` (04), `import_posts_csv.py` (05), `serp_pages.py` and `sitemap_pages.py` (07), `render_variants.py` (10); `ad_patterns.py`, `post_rank.py` and `cluster_mentions.py` combine several inputs; `theme_performance.py --base-url`; `rank_drop.py` adds year-ago, site-wide and page-status facts; `compare_change.py` fetches before/after numbers from GA4.
- Fixes: listening trends compare each group's share of all mentions (not raw counts); theme performance compares normalised URLs.
- Three test cases per skill under `evals/` (official layout); they are left out of the skill archives.

## 0.1.0 - unreleased

First version.

- Sixteen skills: `mkt-00-context` to `mkt-15-lifecycle`
- Shared library (`lib/mkt_common.py`): private data repository, spending cap with grants (default 0), two-proportion test, text clustering for Japanese and other languages, Search Console / GA4 / X API helpers
- Claude Code plugin and marketplace manifests; ZIP archives for the Claude app
- CI: sync check, tests on Python 3.10-3.13, packaging; release workflow
- Credentials: every credential travels in a request header (never in a URL), so Meta, Instagram (Facebook Login) and YouTube work with network secrets; Search Console uses searchconsole.googleapis.com so it does not share a host with YouTube; the Google access token is reused until it expires and an expired refresh token gives a clear message; `mkt_common.py credentials` shows which variables are set (names only) and `--probe` tests connections with free read-only requests; next-page links from APIs are followed only on the same host; `wp_draft.py` sends the WordPress password only to `site_url` (or its subdomains) or `cms_site_url`; README lists, per service, the environment variables, the network secret host and header, and how to get the credentials
