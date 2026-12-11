# Changelog

## 0.1.0 - unreleased

First version.

- Sixteen skills: `mkt-00-context` to `mkt-15-lifecycle`
- Shared library (`lib/mkt_common.py`): private data repository, spending cap with grants (default 0), two-proportion test, text clustering for Japanese and other languages, Search Console / GA4 / X API helpers
- Claude Code plugin and marketplace manifests; ZIP archives for the Claude app
- CI: sync check, tests on Python 3.10-3.13, packaging; release workflow
- Credentials: every credential travels in a request header (never in a URL), so Meta, Instagram (Facebook Login) and YouTube work with network secrets; Search Console uses searchconsole.googleapis.com so it does not share a host with YouTube; the Google access token is reused until it expires and an expired refresh token gives a clear message; `mkt_common.py credentials` shows which variables are set (names only) and `--probe` tests connections with free read-only requests; next-page links from APIs are followed only on the same host; `wp_draft.py` sends the WordPress password only to `site_url` (or its subdomains) or `cms_site_url`; README lists, per service, the environment variables, the network secret host and header, and how to get the credentials
