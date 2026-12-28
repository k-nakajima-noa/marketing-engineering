# Marketing Engineering skills for Claude

[日本語](README.ja.md)

Sixteen skills that turn day-to-day marketing work into repeatable systems that Claude runs with you: competitor monitoring, growth analysis, ads, social, SEO, citations in AI search, conversion, outreach and lifecycle messaging.

- **Deterministic work runs in scripts.** Fetching (public web pages too), computing periods, importing CSV exports, counting, comparing with last time, statistical tests, recording and saving are done by bundled Python scripts (standard library only), so results are reproducible.
- **Judgement stays with Claude.** Interpreting changes, choosing messages, writing copy and code.
- **Decisions stay with you.** Publishing, posting, sending, changing ads and changing your product always need your approval in chat. Scheduled runs stop at drafts.
- **Money is never spent by default.** Paid APIs and services have a limit of 0. Claude warns, estimates from the official price, asks how much you allow, and the scripts refuse to go beyond it.
- **Your data stays private.** Results are written to a separate private repository you own, never to this one.

## The skills

| Skill | What it does | Free route | Paid route (only when you ask) |
|---|---|---|---|
| `mkt-00-context` | Sets up the data repository, records a product's basic information, manages the spending cap | - | - |
| `mkt-01-competitor-watch` | Tracks competitors' pages, pricing, releases, hiring, social and ads; proposes positioning changes | Web pages fetched (robots.txt respected), diff with last run | X API |
| `mkt-02-growth-strategy` | Finds the stuck step from discovery to payment and proposes actions with success metrics | GA4, your database, statistical test | Data aggregation services |
| `mkt-03-competitor-ads` | Finds long-running and repeated competitor ads; writes your scripts and briefs | Ad library website and API | Ad research services |
| `mkt-04-ad-rotation` | Detects creatives whose click-through or conversion rate dropped; swaps them after approval without budget changes | Meta and Google Ads reporting APIs, CSV exports from any ads manager | Data connectors |
| `mkt-05-social-content` | Finds what works in your genre, writes post scripts, learns from your results | YouTube API, Instagram insights, CSV analytics exports, public pages | X API |
| `mkt-06-social-listening` | Groups what prospects complain about and ask; turns it into topics, messages and FAQ | Web search | X API |
| `mkt-07-seo-articles` | Keyword research, intent grouping, writing, drafts in the CMS | Search Console, headings of ranking pages, your sitemap, WordPress | SEO tools |
| `mkt-08-programmatic-seo` | Generates pages from data, publishes small batches, expands proven themes | Templates, live-page check, Search Console | SEO tools |
| `mkt-09-rank-recovery` | Detects ranking drops, rewrites, tracks recovery | Search Console (with year-ago and site-wide comparison), page status check | SEO tools |
| `mkt-10-ugc-variants` | Plans one-change variants of a winning video and compares them (rights checked first) | Planning, editing with ffmpeg, statistics | AI video and voice services |
| `mkt-11-earned-media` | Finds comparison articles and press requests; prepares materials; one approved request at a time | Web search, tracker | Press databases |
| `mkt-12-ai-search-citations` | Measures how often AI answers mention and cite you and competitors, over several runs per question; proposes content | Claude's answers from a web search (reported apart from the engines) | OpenAI and Perplexity APIs |
| `mkt-13-cvr-improvement` | Finds landing-page drop-off, fixes it as code, checks the effect | GA4 (before/after numbers fetched too), statistics | Testing and recording tools |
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

## What each skill can do and what it needs

Most things work with no setting at all: you hand Claude a file you exported or text you copied. A credential is only needed for what should be fetched automatically. When a skill starts, Claude tells you what works now and, for the rest, exactly what to set, where, with which permission, and which domains to allow (`mkt_common.py setup --data-repo <path> --product <slug> --skill <skill>`; add `--probe` to test the connections with one free read-only request each). It never asks for a key in chat.

<!-- BEGIN SKILL SETUP (generated from SKILL_SETUP in lib/mkt_common.py by tools/sync.py; do not edit here) -->
| Skill | What it can do | What it needs |
|---|---|---|
| `mkt-01-competitor-watch` | Compare competitors' pages from text you copy in your browser | settings: `competitors` |
| `mkt-01-competitor-watch` | Read competitors' pages automatically | settings: `competitors`<br>domains to allow: the competitors' sites |
| `mkt-01-competitor-watch` | Collect a competitor's X posts | credential: X API (paid)<br>domains to allow: `api.x.com`<br>Paid: only when you ask and approve an amount |
| `mkt-02-growth-strategy` | Find the stuck step from stage counts you export to a file | settings: `funnel_stages` |
| `mkt-02-growth-strategy` | Read the funnel from GA4 | settings: `funnel_stages`, `ga4_property_id`, `funnel_ga4_events`<br>credential: Search Console / GA4 / Google Ads (OAuth)<br>domains to allow: `analyticsdata.googleapis.com`, `oauth2.googleapis.com` |
| `mkt-03-competitor-ads` | Analyse ads you copy from the Ad Library website | settings: `competitors` |
| `mkt-03-competitor-ads` | Fetch ads from the Meta Ad Library API | settings: `competitors`<br>credential: Meta ads, Ad Library, Instagram (Facebook Login)<br>domains to allow: `graph.facebook.com` |
| `mkt-04-ad-rotation` | Find tired ads from CSV exports of any ads manager | Nothing to set |
| `mkt-04-ad-rotation` | Fetch Meta ads numbers | settings: `ad_accounts.meta`<br>credential: Meta ads, Ad Library, Instagram (Facebook Login)<br>domains to allow: `graph.facebook.com` |
| `mkt-04-ad-rotation` | Fetch Google Ads numbers | settings: `ad_accounts.google_ads`<br>credential: Search Console / GA4 / Google Ads (OAuth), Google Ads developer token<br>domains to allow: `googleads.googleapis.com`, `oauth2.googleapis.com` |
| `mkt-04-ad-rotation` | Pause and resume the Meta ads you approve | settings: `ad_accounts.meta`<br>credential: Meta ads, Ad Library, Instagram (Facebook Login)<br>domains to allow: `graph.facebook.com` |
| `mkt-05-social-content` | Rank your posts from CSV analytics exports | Nothing to set |
| `mkt-05-social-content` | Fetch YouTube videos and their numbers | credential: YouTube Data API<br>domains to allow: `www.googleapis.com` |
| `mkt-05-social-content` | Fetch your Instagram posts' insights | settings: `social_accounts.instagram`<br>credential: Meta ads, Ad Library, Instagram (Facebook Login)<br>domains to allow: `graph.facebook.com` |
| `mkt-05-social-content` | Collect posts from X | credential: X API (paid)<br>domains to allow: `api.x.com`<br>Paid: only when you ask and approve an amount |
| `mkt-06-social-listening` | Group what people say from mentions found by web search or copied by you | settings: `listening_queries` |
| `mkt-06-social-listening` | Collect mentions from X | settings: `listening_queries`<br>credential: X API (paid)<br>domains to allow: `api.x.com`<br>Paid: only when you ask and approve an amount |
| `mkt-07-seo-articles` | Plan and write articles from ranking pages' headings you copy | settings: `site_url`, `language` |
| `mkt-07-seo-articles` | Read ranking pages and your sitemap automatically | settings: `site_url`<br>domains to allow: your site |
| `mkt-07-seo-articles` | Use your Search Console queries | settings: `gsc_property`<br>credential: Search Console / GA4 / Google Ads (OAuth)<br>domains to allow: `searchconsole.googleapis.com`, `oauth2.googleapis.com` |
| `mkt-07-seo-articles` | Save articles to WordPress as drafts | settings: `site_url`<br>credential: WordPress (application password)<br>domains to allow: your WordPress site |
| `mkt-08-programmatic-seo` | Generate pages from your data and template | Nothing to set |
| `mkt-08-programmatic-seo` | Measure the themes with Search Console | settings: `site_url`, `gsc_property`<br>credential: Search Console / GA4 / Google Ads (OAuth)<br>domains to allow: `searchconsole.googleapis.com`, `oauth2.googleapis.com`, your site |
| `mkt-09-rank-recovery` | Find pages that lost ranking from Search Console data you export to files | Nothing to set |
| `mkt-09-rank-recovery` | Detect drops and check recoveries from Search Console | settings: `gsc_property`<br>credential: Search Console / GA4 / Google Ads (OAuth)<br>domains to allow: `searchconsole.googleapis.com`, `oauth2.googleapis.com`, your site |
| `mkt-09-rank-recovery` | Save rewrites to WordPress as proposals | settings: `site_url`<br>credential: WordPress (application password)<br>domains to allow: your WordPress site |
| `mkt-10-ugc-variants` | Plan one-change variants and compare their results | Nothing to set |
| `mkt-10-ugc-variants` | Make the edited videos | installed: `ffmpeg`, `ffprobe` |
| `mkt-11-earned-media` | Track outlets and prepare one request at a time | settings: `competitors` |
| `mkt-12-ai-search-citations` | Measure mentions and citations from answers Claude writes from a web search | settings: `ai_search_questions`, `brand_terms` |
| `mkt-12-ai-search-citations` | Ask OpenAI's model with web search | settings: `ai_search_questions`, `brand_terms`<br>credential: OpenAI (paid)<br>domains to allow: `api.openai.com`<br>Paid: only when you ask and approve an amount |
| `mkt-12-ai-search-citations` | Ask Perplexity | settings: `ai_search_questions`, `brand_terms`<br>credential: Perplexity (paid)<br>domains to allow: `api.perplexity.ai`<br>Paid: only when you ask and approve an amount |
| `mkt-13-cvr-improvement` | Judge an A/B test or before/after numbers from a file | Nothing to set |
| `mkt-13-cvr-improvement` | Find landing-page drop-off and compare before/after from GA4 | settings: `funnel_stages`, `ga4_property_id`, `funnel_ga4_events`<br>credential: Search Console / GA4 / Google Ads (OAuth)<br>domains to allow: `analyticsdata.googleapis.com`, `oauth2.googleapis.com` |
| `mkt-13-cvr-improvement` | See what visitors searched for (Search Console) | settings: `gsc_property`<br>credential: Search Console / GA4 / Google Ads (OAuth)<br>domains to allow: `searchconsole.googleapis.com`, `oauth2.googleapis.com` |
| `mkt-14-outreach` | Track leads and draft one individual message each | settings: `outreach_sender`, `outreach_daily_limit` |
| `mkt-15-lifecycle` | Check guidance rules, size who they reach, group support messages | settings: `funnel_stages` |
<!-- END SKILL SETUP -->

## Network access

Scripts call these hosts. Allow them only when you use the skill (see the common rules in each `SKILL.md` for the steps in the Claude app, Claude Code cloud environments and Claude Code on your machine). In Claude Code cloud environments, `*.googleapis.com` is already in the default allowed list, and a host that has a network secret is reachable even when it is not in the list.

| Host | Used by |
|---|---|
| `searchconsole.googleapis.com`, `analyticsdata.googleapis.com`, `oauth2.googleapis.com` | Search Console and GA4 (02, 07, 08, 09, 13); `oauth2.googleapis.com` also for Google Ads (04) |
| `googleads.googleapis.com` | Google Ads (04) |
| `www.googleapis.com` | YouTube (05) |
| `graph.facebook.com` (`graph.instagram.com`) | Meta Ad Library, Meta ads reporting and status, Instagram insights (03, 04, 05) |
| `api.x.com` | X API, paid route only (01, 05, 06) |
| `api.openai.com`, `api.perplexity.ai` | Paid route of 12 |
| Your WordPress domain | Drafts from 07 and rewrite proposals from 09 |
| The public web pages being studied (competitor pages, ranking pages, your site and sitemap) | 01, 07, 08, 09. Only public addresses are read, robots.txt is respected (also after a redirect), and one page is read at a time, at least a second apart per site. A page robots.txt refuses is added only from text you copy in your browser; a page the shell cannot reach is added from your copy or from Claude's web fetch, with `--supplement` |

## Credentials

Only set up the services you use. Never put keys in chat, in a repository or in a file in the data repository.

### Where to put them

| Where you run the skills | Where credentials go |
|---|---|
| Claude Code cloud sessions (claude.ai/code, and cloud sessions started from the Claude desktop or mobile app) | The cloud environment: **network secrets** where the table below allows it, otherwise **environment variables**. Edit the environment from the environment selector under the message box when you start a new session (official guide: [Configure cloud environments](https://code.claude.com/docs/en/cloud-environments)). |
| Claude Code on your machine | Environment variables in your shell (or a `.env` you keep outside every repository). |
| Claude app chats (claude.ai) | No place to store credentials was found in the official documentation. Run tasks that need credentials in a Claude Code cloud session. |

The difference matters:

- A **network secret** is stored outside the session. The proxy adds it to requests for the host you list, so it never appears inside the session, and it cannot be read back after it is saved. One secret per host.
- An **environment variable** in a cloud environment can be read by anyone who uses that environment, and by Claude inside the session. Use it only in an environment of your own, and only for credentials that cannot be network secrets.

The scripts send every credential in a request header, never in a URL, and never print it. When a variable is not set, they send the request without the credential so that a network secret can add it.

### Services

| Service | Environment variables | Network secret (host / header / prefix) | Notes |
|---|---|---|---|
| Search Console, GA4, Google Ads | `GOOGLE_REFRESH_TOKEN`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Not possible | Exchanging the refresh token sends the client secret in the request body; access tokens expire after about an hour. |
| Google Ads developer token | `GOOGLE_ADS_DEVELOPER_TOKEN` (and optionally `GOOGLE_ADS_LOGIN_CUSTOMER_ID`) | `googleads.googleapis.com` / `developer-token` / none | |
| YouTube Data API | `YOUTUBE_API_KEY` | `www.googleapis.com` / `x-goog-api-key` / none | |
| Meta ads, Ad Library, Instagram with Facebook Login | `META_ACCESS_TOKEN` (`IG_ACCESS_TOKEN` for Instagram if it is a different token) | `graph.facebook.com` / `Authorization` / `Bearer` | One secret serves the host, so give one token the permissions for every Meta task you use. |
| Instagram with Instagram Login (`graph.instagram.com`) | `IG_ACCESS_TOKEN` | Not used | The official reference shows the token only as a URL parameter on this host. |
| X API (paid) | `X_BEARER_TOKEN` | `api.x.com` / `Authorization` / `Bearer` | |
| OpenAI (paid) | `OPENAI_API_KEY` | `api.openai.com` / `Authorization` / `Bearer` | |
| Perplexity (paid) | `PERPLEXITY_API_KEY` | `api.perplexity.ai` / `Authorization` / `Bearer` | |
| WordPress | `WP_USER`, `WP_APP_PASSWORD` | your site's host / secret type "username and password" | Use an application password, not your login password. |
| (optional) | `MKT_TIMEZONE` | | Time zone when the data repository does not set one. |

### Checking

```
python3 skills/mkt-00-context/scripts/mkt_common.py credentials            # names only: which variables are set
python3 skills/mkt-00-context/scripts/mkt_common.py credentials --probe    # one free read-only request each: google youtube meta openai
python3 skills/mkt-00-context/scripts/mkt_common.py credentials --probe google --ga4-property 123456789
python3 skills/mkt-00-context/scripts/mkt_common.py credentials --probe wordpress --wp-site https://example.com --data-repo <path> --product <slug>
```

The WordPress probe needs the data repository and product, so the password is sent only to the product's own site (`cms_site_url`, or `site_url` and its subdomains).

The probe works the same with environment variables and network secrets, prints no values and never calls the paid X or Perplexity APIs.

### Google (Search Console, GA4, Google Ads)

Read-only access for Search Console and GA4, from the official OAuth 2.0 Playground guide ([Google Ads API: OAuth Playground](https://developers.google.com/google-ads/api/docs/oauth/playground)):

1. In the Google Cloud console, create a project (or use one), enable the **Google Search Console API** and the **Google Analytics Data API** (and the **Google Ads API** if you use 04).
2. Set up the OAuth consent screen with user type External and add yourself as a test user.
3. Create an OAuth client ID of type **Web application** with the authorized redirect URI `https://developers.google.com/oauthplayground`. Note the client ID and client secret.
4. Set the consent screen's publishing status to **In production**. While it is in Testing, refresh tokens expire after 7 days. Until the app is verified, Google may show an "unverified app" screen before the consent screen when you sign in.
5. Open the OAuth 2.0 Playground, click the gear icon, check **Use your own OAuth credentials** and enter the client ID and secret.
6. In Step 1 enter the scopes `https://www.googleapis.com/auth/webmasters.readonly` and `https://www.googleapis.com/auth/analytics.readonly` (add `https://www.googleapis.com/auth/adwords` only if you use 04; Google Ads has no read-only scope), authorize, then in Step 2 exchange the code for tokens and copy the refresh token.
7. Remove the Playground redirect URI from the OAuth client (keep at least one redirect URI), as the guide recommends.
8. Put `GOOGLE_REFRESH_TOKEN`, `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` in the environment variables of a cloud environment that only you use, then run the probe.

If the credentials leak, remove the app's access on your Google Account's third-party connections page and delete the OAuth client in the Google Cloud console. With the read-only scopes the credentials can read Search Console and GA4 data but not change it.

### Other services

- **YouTube:** in the Google Cloud console enable **YouTube Data API v3**, create an API key and restrict it to that API.
- **Meta:** get a token in the Graph API Explorer as described in the official [Marketing API authentication](https://developers.facebook.com/docs/marketing-api/get-started/authentication) guide, with the permissions your tasks need (`ads_read`, `ads_management` for 04's status changes, and the Instagram insights permissions for 05). The Ad Library API also needs the identity confirmation described in its official guide. Check the token's expiry in the Access Token Debugger and replace it before it expires.
- **X, OpenAI, Perplexity:** create a key in each service's developer console. These are paid: the skills use them only after you approve an amount for a specific request.
- **WordPress:** create an application password in your WordPress user profile.

## Money and safety

- The spending limit is 0 unless you approve an amount for a specific request. Grants are recorded in `budget.json` with the price source and exchange rate, and closed when the request is done.
- Scripts reserve the cost before each paid call and refuse calls that would exceed the grant or whose price is unknown. Two runs cannot spend from the same grant at once. A reservation is returned only for what certainly cost nothing: a call refused with a 4xx error, results that did not come (X search), and the part of the reservation the API's reported usage leaves unused (OpenAI, Perplexity). A server error or a lost answer stays charged.
- `save` commits only `products/` and `mkt-data.json` in the data repository and refuses files that look like credentials.
- API calls do not follow a redirect to another host, so a credential header never reaches it.
- Outreach (`mkt-14`) rejects near-identical messages to different people, requires the sender and an opt-out sentence, sends at most one message per lead unless they reply, and enforces a daily limit you set.
- `mkt-10` refuses to plan changes to a person's face or voice without recorded consent.
- Personal data is not stored: social listening drops names, handles, email addresses and phone numbers, and URLs that name a person; support message grouping saves no message text; lifecycle sizing saves counts only.

## Responsible use

You are responsible for following the terms of service of every platform you use with these skills and the laws that apply to you (advertising, anti-spam, privacy, copyright, publicity rights). The skills are written to respect them, not to work around them. Do not use them to scrape at scale, to evade rate limits or logins, or to send unsolicited bulk messages.

## Development

```
python3 tools/sync.py          # copy lib/common_rules.md, lib/mkt_common.py and the shared scripts into the skills
python3 -m pytest              # tests (no network)
python3 tools/package.py       # build dist/<skill>.zip
python3 tools/run_evals.py -h  # run the eval cases inside the current Claude session
claude plugin validate .       # check the plugin and marketplace manifests
```

- Edit `lib/mkt_common.py` and `lib/common_rules.md`. `tools/sync.py` overwrites the copies inside `skills/`, so never edit those. Scripts that one skill's steps borrow from another (listed in `SHARED` in `tools/sync.py`) are copied too, because each skill is installed on its own; edit only the owning skill's copy.
- `evals/<skill>/<case>/` holds the test cases for each skill's behaviour (at least three per skill): the user's message (`prompt.md`), what must and must not happen (`graders/`), and `place-files.sh`, which builds the data repository the case starts from with `tools/eval_fixture.py` and the case's `fixture.json`.
- Run the cases after every change to a skill. The Claude that is doing the work runs them itself, in its own session; no second Claude is started and nothing has to be installed or signed in:
  1. `python3 tools/run_evals.py prepare` builds a fresh workspace per case and prints each case's message.
  2. For each case, Claude chooses the skill from the message (`python3 tools/run_evals.py start <case> --skill <name>`), follows that skill's `SKILL.md`, runs every command through `python3 tools/run_evals.py run <case> '<command>'` (it runs in the case's workspace and is recorded), and records the reply it would send (`reply <case> --file <file>`).
  3. `python3 tools/run_evals.py check` compares the recorded skill, commands and written files with the graders and prints, for each grader that reads the reply, the criterion next to the reply; Claude records those verdicts with `judge <case> <grader> pass|fail --reason "<why>"`. `check` exits 0 only when every grader of every case passes.
- See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[Apache License 2.0](LICENSE)
