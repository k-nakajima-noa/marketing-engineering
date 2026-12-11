"""Save an article to WordPress as a draft through the REST API (never publishes).

The status is always "draft". Publishing is done by the user, or by Claude only after approval,
in WordPress itself.

Needs: WP_USER and WP_APP_PASSWORD (a WordPress application password), or a username-and-password
network secret for the site's host, and the site's domain allowed.

Usage:
  python3 wp_draft.py --data-repo PATH --product SLUG --site https://example.com --title "Title" \
      --content-file article.html [--slug my-article] [--excerpt "..."] [--post-id 123]
--post-id updates an existing post's draft content instead of creating a new post; it refuses
to touch a post that is already published.
"""

from __future__ import annotations

import argparse
import base64
import re
import sys
import urllib.parse
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (_HERE, _HERE.parents[2] / "lib"):
    if (_p / "mkt_common.py").is_file():
        sys.path.insert(0, str(_p))
        break
import mkt_common as mc  # noqa: E402

SKILL = "mkt-07-seo-articles"


def _auth() -> dict:
    user, pw = mc.env_token("WP_USER"), mc.env_token("WP_APP_PASSWORD")
    if not (user and pw):
        return {}
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()}


def _check_own_site(host: str, config: dict) -> None:
    """The WordPress password is only sent to the product's own site.

    Allowed: the host of cms_site_url if set, otherwise the host of site_url or one of its subdomains.
    """
    own = urllib.parse.urlsplit(str(config.get("cms_site_url") or "")).hostname
    if own:
        if host != own:
            raise mc.MktError(f"--site must be the site in cms_site_url ({own})")
        return
    base = urllib.parse.urlsplit(str(config.get("site_url") or "")).hostname
    if not base:
        raise mc.MktError("Set site_url (or cms_site_url) in config.json before saving to WordPress")
    if host != base and not host.endswith("." + base):
        raise mc.MktError(f"--site must be {base} or a subdomain of it; for another host set cms_site_url in config.json")


def save_draft(
    data_repo: str,
    product: str,
    site: str,
    title: str,
    content: str,
    slug: str | None,
    excerpt: str | None,
    post_id: int | None,
    http=mc.http_json,
) -> dict:
    pdir = mc.require_product(data_repo, product)
    parts = urllib.parse.urlsplit(site)
    if parts.scheme != "https" or not parts.netloc:
        raise mc.MktError("--site must be an https URL")
    _check_own_site(parts.hostname or "", mc.load_config(pdir))
    if not title.strip() or not content.strip():
        raise mc.MktError("Title and content are required")
    if slug and not re.fullmatch(r"[a-z0-9-]+", slug):
        raise mc.MktError("--slug may contain lowercase letters, digits and hyphens")
    base = f"{parts.scheme}://{parts.netloc}{parts.path.rstrip('/')}/wp-json/wp/v2/posts"
    body = {"title": title, "content": content, "status": "draft"}
    if slug:
        body["slug"] = slug
    if excerpt:
        body["excerpt"] = excerpt
    if post_id is not None:
        current = http("GET", f"{base}/{post_id}", headers=_auth(), params={"context": "edit"}) or {}
        if current.get("status") not in ("draft", "pending", "auto-draft"):
            raise mc.MktError(f"Post {post_id} is '{current.get('status')}'. Only drafts are changed by this script")
        resp = http("POST", f"{base}/{post_id}", headers=_auth(), body=body) or {}
    else:
        resp = http("POST", base, headers=_auth(), body=body) or {}
    result = {"post_id": resp.get("id"), "post_status": resp.get("status"), "link": resp.get("link"), "title": title}
    if result["post_status"] != "draft":
        raise mc.MktError(f"WordPress returned status '{result['post_status']}' instead of draft. Check the post now")
    mc.append_history(pdir, SKILL, {"type": "cms_draft", **result, "status": "pending_approval"})
    return result


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--site", required=True)
    ap.add_argument("--title", required=True)
    ap.add_argument("--content-file", required=True)
    ap.add_argument("--slug")
    ap.add_argument("--excerpt")
    ap.add_argument("--post-id", type=int)
    args = ap.parse_args()
    try:
        path = Path(args.content_file)
        if not path.is_file():
            raise mc.MktError(f"Content file not found: {path}")
        r = save_draft(
            args.data_repo, args.product, args.site, args.title, path.read_text(encoding="utf-8"), args.slug, args.excerpt, args.post_id
        )
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    print(f"Saved as draft: post {r['post_id']} ({r['post_status']}) {r['link']}")


if __name__ == "__main__":
    main()
