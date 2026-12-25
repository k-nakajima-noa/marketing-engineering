"""Save an article to WordPress as a draft through the REST API (never publishes).

New posts are created with status "draft". With --post-id an existing post is changed only if
it is not public yet: a draft stays a draft and a post pending review stays pending. A post that
is public, scheduled or private is never written to: its current content is read, and the new
content and a line-by-line diff are saved under drafts/<skill>/<date>/ for review.

Needs: WP_USER and WP_APP_PASSWORD (a WordPress application password), or a username-and-password
network secret for the site's host, and the site's domain allowed. The password is sent only to
the product's own site (cms_site_url, or site_url and its subdomains).

Usage:
  python3 wp_draft.py --data-repo PATH --product SLUG --site https://example.com --title "Title" \
      --content-file article.html [--slug my-article] [--excerpt "..."] [--post-id 123] [--skill mkt-09-rank-recovery]
--skill decides whose history and drafts folder are used (default mkt-07-seo-articles).
"""

from __future__ import annotations

import argparse
import base64
import difflib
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

DEFAULT_SKILL = "mkt-07-seo-articles"
NOT_PUBLIC = {"draft": "draft", "auto-draft": "draft", "pending": "pending"}


def _auth() -> dict:
    user, pw = mc.env_token("WP_USER"), mc.env_token("WP_APP_PASSWORD")
    if not (user and pw):
        return {}
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()}


def save_draft(
    data_repo: str,
    product: str,
    site: str,
    title: str,
    content: str,
    slug: str | None,
    excerpt: str | None,
    post_id: int | None,
    skill: str = DEFAULT_SKILL,
    http=mc.http_json,
) -> dict:
    pdir = mc.require_product(data_repo, product)
    if not mc.SKILL_RE.match(skill):
        raise mc.MktError(f"Not a skill name: {skill}")
    parts = urllib.parse.urlsplit(site)
    if parts.scheme != "https" or not parts.netloc:
        raise mc.MktError("--site must be an https URL")
    mc.check_own_wp_site(parts.hostname or "", mc.load_config(pdir))
    if not title.strip() or not content.strip():
        raise mc.MktError("Title and content are required")
    if slug and not re.fullmatch(r"[a-z0-9-]+", slug):
        raise mc.MktError("--slug may contain lowercase letters, digits and hyphens")
    base = f"{parts.scheme}://{parts.netloc}{parts.path.rstrip('/')}/wp-json/wp/v2/posts"
    body: dict = {"title": title, "content": content}
    if slug:
        body["slug"] = slug
    if excerpt:
        body["excerpt"] = excerpt
    if post_id is None:
        body["status"] = "draft"
        resp = http("POST", base, headers=_auth(), body=body) or {}
        expected = "draft"
    else:
        current = http("GET", f"{base}/{post_id}", headers=_auth(), params={"context": "edit"}) or {}
        status = current.get("status")
        if status not in NOT_PUBLIC:
            return _save_proposal(pdir, skill, post_id, status, current, title, content)
        expected = NOT_PUBLIC[status]
        resp = http("POST", f"{base}/{post_id}", headers=_auth(), body=body) or {}
    result = {"post_id": resp.get("id"), "post_status": resp.get("status"), "link": resp.get("link"), "title": title}
    if result["post_status"] != expected:
        raise mc.MktError(f"WordPress returned status '{result['post_status']}' instead of {expected}. Check the post now")
    mc.append_history(pdir, skill, {"type": "cms_draft", **result, "status": "pending_approval"})
    return result


def _save_proposal(pdir: Path, skill: str, post_id: int, status: object, current: dict, title: str, content: str) -> dict:
    """For a post that is already public (or scheduled or private): save the new content and a
    diff against the current content instead of writing to WordPress."""
    old = ((current.get("content") or {}).get("raw") if isinstance(current.get("content"), dict) else None) or ""
    out_dir = pdir / "drafts" / "-".join(skill.split("-")[:2]) / mc.today_str()
    out_dir.mkdir(parents=True, exist_ok=True)
    new_path = out_dir / f"post-{post_id}.html"
    diff_path = out_dir / f"post-{post_id}.diff"
    new_path.write_text(content, encoding="utf-8")
    diff = difflib.unified_diff(old.splitlines(), content.splitlines(), f"post {post_id} now", f"post {post_id} proposed", lineterm="")
    diff_path.write_text("\n".join(diff) + "\n", encoding="utf-8")
    result = {
        "post_id": post_id,
        "post_status": status,
        "title": title,
        "proposal": str(new_path.relative_to(pdir)),
        "diff": str(diff_path.relative_to(pdir)),
    }
    mc.append_history(pdir, skill, {"type": "cms_rewrite_proposal", **result, "status": "pending_approval"})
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
    ap.add_argument("--skill", default=DEFAULT_SKILL, help="Whose history and drafts folder to use")
    args = ap.parse_args()
    try:
        path = Path(args.content_file)
        if not path.is_file():
            raise mc.MktError(f"Content file not found: {path}")
        r = save_draft(
            args.data_repo, args.product, args.site, args.title, path.read_text(encoding="utf-8"),
            args.slug, args.excerpt, args.post_id, args.skill,
        )
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    if "proposal" in r:
        print(f"Post {r['post_id']} is '{r['post_status']}', so WordPress was not changed. New content: {r['proposal']}; diff: {r['diff']}")
    else:
        print(f"Saved as {r['post_status']}: post {r['post_id']} {r['link']}")


if __name__ == "__main__":
    main()
