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
| `mkt-04-ad-rotation` | Detects creatives whose conversion rate dropped; swaps them after approval without budget changes | Meta and Google Ads reporting APIs, CSV exports from any ads manager | Data connectors |
| `mkt-05-social-content` | Finds what works in your genre, writes post scripts, learns from your results | YouTube API, Instagram insights, CSV analytics exports, public pages | X API |
| `mkt-06-social-listening` | Groups what prospects complain about and ask; turns it into topics, messages and FAQ | Web search | X API |
| `mkt-07-seo-articles` | Keyword research, intent grouping, writing, drafts in the CMS | Search Console, headings of ranking pages, your sitemap, WordPress | SEO tools |
| `mkt-08-programmatic-seo` | Generates pages from data, publishes small batches, expands proven themes | Templates, live-page check, Search Console | SEO tools |
| `mkt-09-rank-recovery` | Detects ranking drops, rewrites, tracks recovery | Search Console (with year-ago and site-wide comparison), page status check | SEO tools |
| `mkt-10-ugc-variants` | Plans one-change variants of a winning video and compares them (rights checked first) | Planning, editing with ffmpeg, statistics | AI video and voice services |
| `mkt-11-earned-media` | Finds comparison articles and press requests; prepares materials; one approved request at a time | Web search, tracker | Press databases |
| `mkt-12-ai-search-citations` | Measures how often AI answers mention and cite you and competitors; proposes content | Claude's own search answers | OpenAI and Perplexity APIs |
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

## Network access

Scripts call these hosts. Allow them only when you use the skill (see the common rules in each `SKILL.md` for the steps in the Claude app, Claude Code cloud environments and Claude Code on your machine). In Claude Code cloud environments, `*.googleapis.com` is already in the default allowed list, and a host that has a network secret is reachable even when it is not in the list.

| Host | Used by |
|---|---|
| `searchconsole.googleapis.com`, `analyticsdata.googleapis.com`, `oauth2.googleapis.com` | Search Console and GA4 (02, 07, 08, 09, 13) |
| `googleads.googleapis.com` | Google Ads (04) |
| `www.googleapis.com` | YouTube (05) |
| `graph.facebook.com` (`graph.instagram.com`) | Meta Ad Library, Meta ads reporting and status, Instagram insights (03, 04, 05) |
| `api.x.com` | X API, paid route only (01, 05, 06) |
| `api.openai.com`, `api.perplexity.ai` | Paid route of 12 |
| Your WordPress domain | Drafts from 07 |
| The public web pages being studied (competitor pages, ranking pages, your site and sitemap) | 01, 07, 08, 09. robots.txt is respected and one page is read at a time, at least a second apart per site. Where the shell cannot reach a site, Claude reads the page with its web fetch tool and passes it with `--supplement` |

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
```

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
python3 tools/package.py       # build dist/<skill>.zip (each skill's evals/ is left out)
claude plugin validate .       # check the plugin and marketplace manifests
```

- Edit `lib/mkt_common.py` and `lib/common_rules.md`. `tools/sync.py` overwrites the copies inside `skills/`, so never edit those.
- Each skill's `evals/` holds test cases for the skill's behaviour (at least three per skill) in the official layout that `claude plugin eval` reads. Running them runs real, billed model calls (for example, from a skill folder: `claude plugin eval . --scaffold --allow-tools Write,Edit,Bash`).
- See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[Apache License 2.0](LICENSE)
