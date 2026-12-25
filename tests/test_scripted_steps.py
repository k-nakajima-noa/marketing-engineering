"""Tests for the steps that were moved from instructions into scripts."""

import json
import shutil
import subprocess

import pytest

import mkt_common as mc
from conftest import FakeWeb, load_script, write

pages = load_script("mkt-01-competitor-watch", "fetch_pages")
snap = load_script("mkt-01-competitor-watch", "snapshot_diff")
stages = load_script("mkt-02-growth-strategy", "fetch_stages")
funnel = load_script("mkt-02-growth-strategy", "funnel")
archive = load_script("mkt-03-competitor-ads", "ads_archive_fetch")
adpat = load_script("mkt-03-competitor-ads", "ad_patterns")
meta = load_script("mkt-04-ad-rotation", "fetch_meta_ads")
csvads = load_script("mkt-04-ad-rotation", "import_ads_csv")
fatigue = load_script("mkt-04-ad-rotation", "fatigue")
csvposts = load_script("mkt-05-social-content", "import_posts_csv")
rank = load_script("mkt-05-social-content", "post_rank")
listen = load_script("mkt-06-social-listening", "cluster_mentions")
serp = load_script("mkt-07-seo-articles", "serp_pages")
sitemap = load_script("mkt-07-seo-articles", "sitemap_pages")
kplan = load_script("mkt-07-seo-articles", "keyword_plan")
gen = load_script("mkt-08-programmatic-seo", "generate_pages")
theme = load_script("mkt-08-programmatic-seo", "theme_performance")
drop = load_script("mkt-09-rank-recovery", "rank_drop")
vmat = load_script("mkt-10-ugc-variants", "variant_matrix")
render = load_script("mkt-10-ugc-variants", "render_variants")
chg = load_script("mkt-13-cvr-improvement", "compare_change")


@pytest.fixture(autouse=True)
def no_tokens(monkeypatch):
    for k in ("GOOGLE_ACCESS_TOKEN", "GOOGLE_REFRESH_TOKEN", "META_ACCESS_TOKEN"):
        monkeypatch.delenv(k, raising=False)


def set_config(product, **kw):
    for k, v in kw.items():
        mc.set_config(product, k, v)


# --- mkt-01: fetch every competitor page, supplement the ones that failed ---


def test_fetch_pages_then_supplement_then_diff(product, data_repo, tmp_path):
    set_config(product, competitors=[{"name": "Acme", "urls": {"pricing": "https://acme.example/pricing", "jobs": "https://acme.example/jobs"}}])
    web = FakeWeb({
        "https://acme.example/robots.txt": (200, "User-agent: *\nDisallow: /jobs\n", "text/plain"),
        "https://acme.example/pricing": (200, "<h1>Plans</h1><p>Starter 10</p><script>x()</script>", "text/html"),
    })
    rows = pages.fetch_all(pages.targets(mc.load_config(product), None), web)
    mc.save_run(product, pages.SKILL, "fetched", rows)
    by = {r["page"]: r for r in rows}
    assert by["pricing"]["text"] == "Plans\nStarter 10" and by["pricing"]["error"] is None
    assert "robots.txt" in by["jobs"]["error"] and by["jobs"]["robots_refused"] is True
    assert "Refused by robots.txt" in pages.summarize(rows)
    with pytest.raises(mc.MktError, match="only text the user copied"):
        pages.supplement(product, [{"competitor": "Acme", "page": "jobs", "read_with": "web_fetch", "text": "Engineer"}])
    with pytest.raises(mc.MktError, match="read_with"):
        pages.supplement(product, [{"competitor": "Acme", "page": "jobs", "text": "Engineer"}])
    with pytest.raises(mc.MktError, match="only pages that failed"):
        pages.supplement(product, [{"competitor": "Acme", "page": "pricing", "read_with": "user_copy", "text": "x"}])
    pages.supplement(product, [{"competitor": "Acme", "page": "jobs", "read_with": "user_copy", "text": "Engineer"}])
    with pytest.raises(mc.MktError, match="not one of today's pages"):
        pages.supplement(product, [{"competitor": "Acme", "page": "blog", "read_with": "user_copy", "text": "x"}])
    result = snap.run(data_repo, "demo", None)  # reads today's fetched.json
    assert {c["page"]: c["status"] for c in result["changes"]} == {"pricing": "first_seen", "jobs": "first_seen"}
    with pytest.raises(mc.MktError, match="No competitor pages"):
        pages.targets({"competitors": []}, None)


def test_snapshot_diff_needs_todays_fetch_and_same_reading(product, data_repo, monkeypatch, tmp_path):
    monkeypatch.setattr(mc, "today_str", lambda: "2026-01-01")
    with pytest.raises(mc.MktError, match="Nothing was fetched today"):
        snap.run(data_repo, "demo", None)
    mc.save_run(product, pages.SKILL, "fetched", [{"competitor": "A", "page": "p", "url": "u", "text": "one", "error": None, "read_with": "script"}])
    snap.run(data_repo, "demo", None)
    monkeypatch.setattr(mc, "today_str", lambda: "2026-01-08")
    with pytest.raises(mc.MktError, match="Nothing was fetched today"):  # an older fetch is never compared as today's
        snap.run(data_repo, "demo", None)
    mc.save_run(product, pages.SKILL, "fetched", [{"competitor": "A", "page": "p", "url": "u", "text": "other", "error": None, "read_with": "web_fetch"}])
    r = snap.run(data_repo, "demo", None)
    assert r["changes"][0]["status"] == "read_differently"


# --- mkt-02: default months, saved stages, funnel reads the latest ---


def _funnel(rows):
    return {"funnelTable": {"dimensionHeaders": [{"name": "funnelStepName"}], "metricHeaders": [{"name": "activeUsers"}],
                            "rows": [{"dimensionValues": [{"value": f"{i}. s"}], "metricValues": [{"value": str(n)}]} for i, n in enumerate(rows, 1)]}}


def test_fetch_stages_defaults_and_funnel_latest(product, data_repo, monkeypatch):
    set_config(product, ga4_property_id="123", funnel_stages=["visit", "signup"], funnel_ga4_events={"visit": "session_start", "signup": "sign_up"})
    monkeypatch.setattr(mc, "today_str", lambda: "2026-03-10")
    seen = []

    def fake(method, url, headers=None, body=None, **kw):
        seen.append(body["dateRanges"][0])
        return _funnel([0, 0]) if body["dateRanges"][0]["startDate"].startswith("2025") else _funnel([1000, 30])

    path = stages.run(data_repo, "demo", None, None, None, http=fake)
    assert path.parent.name == "2026-03-10"
    # the last 28 full days (GA4 takes a day), the 28 days before, and the same days a year earlier
    assert seen == [{"startDate": "2026-02-10", "endDate": "2026-03-09"}, {"startDate": "2026-01-13", "endDate": "2026-02-09"},
                    {"startDate": "2025-02-11", "endDate": "2025-03-10"}]
    saved = mc.load_run(path)
    assert saved["year_ago"] is None and "data retention" in saved["year_ago_note"]
    r = funnel.run(data_repo, "demo", None)
    assert r["total"]["current_label"] == "2026-02-10..2026-03-09"
    with pytest.raises(mc.MktError, match="needs --current"):
        stages.run(data_repo, "demo", None, "2026-01-01:2026-01-31", None, http=fake)


# --- mkt-03: one file per day, several sources combined ---


def test_ads_archive_saves_and_patterns_combine(product, data_repo, tmp_path):
    a = [{"advertiser": "A", "ad_id": "1", "text": "初月無料", "start_date": "2026-01-01"}]
    archive.save_today(product, a)
    _, total = archive.save_today(product, [{"advertiser": "B", "ad_id": "2", "text": "別の訴求", "start_date": "2026-02-01"}, a[0]])
    assert total == 2
    site = write(tmp_path / "site.json", [{"advertiser": "A", "ad_id": "1", "text": "初月無料", "start_date": "2026-01-01"},
                                          {"advertiser": "C", "text": "画面で見た広告", "start_date": "2026-03-01"}])
    r = adpat.run(data_repo, "demo", ["latest", str(site)], "2026-03-31", 0.45)
    assert sorted(x["advertiser"] for x in r["ads_by_duration"]) == ["A", "B", "C"]
    with pytest.raises(mc.MktError, match="not a list"):
        adpat.combine([{"x": 1}])


# --- mkt-04: default periods, CSV import, fatigue reads the latest ---


def test_ad_default_periods(monkeypatch):
    monkeypatch.setattr(mc, "today_str", lambda: "2026-03-31")
    assert mc.ad_periods(None, None) == ("2026-02-17:2026-03-16", "2026-03-17:2026-03-30")
    with pytest.raises(mc.MktError, match="both"):
        mc.ad_periods("2026-01-01:2026-01-28", None)
    with pytest.raises(mc.MktError, match="before"):
        mc.ad_periods("2026-01-01:2026-01-28", "2026-01-20:2026-02-01")


def test_import_ads_csv_then_fatigue(product, data_repo, tmp_path):
    header = "Ad ID,Ad name,Impr.,Clicks,Conv.,Cost\n"
    base = write(tmp_path / "b.csv", header + '1,A,"20,000","2,000",100,"¥12,000"\n2,B,100,10,1,500\n,Total,1,1,1,1\n')
    rec = write(tmp_path / "r.csv", header + '1,A,"10,000","1,000",20,"¥6,000"\n1,A,"10,000","1,000",30.7,"¥6,000"\n3,New,10,1,0,1\n')
    cols = {"id": "Ad ID", "name": "Ad name", "impressions": "Impr.", "clicks": "Clicks", "conversions": "Conv.", "spend": "Cost"}
    data = csvads.build(str(base), str(rec), cols, "2026-01-01:2026-01-28", "2026-01-29:2026-02-11", "tiktok_ads")
    assert [a["ad_id"] for a in data["ads"]] == ["1"]
    assert data["ads"][0]["recent"] == {"impressions": 20000, "clicks": 2000, "conversions": 50, "spend": 12000.0}
    mc.save_run(product, csvads.SKILL, "ads", data)
    assert fatigue.run(data_repo, "demo", None, 0.05, 0)["fatigued_ids"] == ["1"]
    assert data["baseline_label"] == "2026-01-01..2026-01-28"
    with pytest.raises(mc.MktError, match="No header line"):
        csvads.build(str(base), str(rec), {**cols, "clicks": "Klicks"}, "2026-01-01:2026-01-28", "2026-01-29:2026-02-11", "x")
    # a Google Ads "Excel CSV": UTF-16, tab separated, with report title lines above the header
    utf16 = tmp_path / "g.csv"
    utf16.write_bytes(("Ad report\nJan 1, 2026 - Jan 28, 2026\nAd ID\tAd name\tImpr.\tClicks\tConv.\tCost\n1\tA\t1.000\t100\t5\t12,50\n").encode("utf-16"))
    one = csvads.read_period(str(utf16), cols, ",")
    assert one["1"]["impressions"] == 1000 and one["1"]["spend"] == 12.5
    bad = write(tmp_path / "bad.csv", header + "1,A,10,20,1,1\n")
    with pytest.raises(mc.MktError, match="impressions >= clicks"):
        csvads.build(str(bad), str(rec), cols, "2026-01-01:2026-01-28", "2026-01-29:2026-02-11", "x")


# --- mkt-05: CSV import, tags file, several saved fetches ---


def test_import_posts_and_rank_with_tags(product, data_repo, tmp_path):
    csv = write(tmp_path / "tt.csv", "Video ID,Link,Caption,Date,Views,Likes,Shares\nv1,https://t/1,hi,2026/11/02,\"1,000\",50,10\nv2,,yo,,500,5,0\n")
    cols = {"id": "Video ID", "url": "Link", "text": "Caption", "date": "Date", "views": "Views", "likes": "Likes", "shares": "Shares"}
    posts = csvposts.convert(str(csv), "tiktok", "@you", cols, None)
    assert posts[0]["posted_at"] == "2026-11-02" and posts[0]["metrics"] == {"views": 1000, "likes": 50, "shares": 10}
    mc.save_run(product, rank.SKILL, "own_tiktok", posts)
    mc.save_run(product, rank.SKILL, "own_instagram", [{"platform": "instagram", "post_id": "m1", "metrics": {"views": 100, "saves": 9}, "tags": ["format:carousel_album"]}])
    tags = write(tmp_path / "tags.json", {"tiktok:v1": ["hook:question"], "instagram:m1": ["hook:question", "format:carousel_album"]})
    r = rank.run(data_repo, "demo", ["latest:own_tiktok", "latest:own_instagram"], "own", 0, str(tags))
    by = {p["post_id"]: p for p in r["posts"]}
    assert by["m1"]["tags"] == ["format:carousel_album", "hook:question"] and by["v1"]["tags"] == ["hook:question"]
    # tags are counted per platform (and per what the rate is divided by), never across them
    assert sorted((t["platform"], t["posts"]) for t in r["tags"] if t["tag"] == "hook:question") == [("instagram", 1), ("tiktok", 1)]
    assert {(g["platform"], g["rate_basis"]) for g in r["groups"]} == {("instagram", "views"), ("tiktok", "views")}
    with pytest.raises(mc.MktError, match="not in the input"):
        rank.run(data_repo, "demo", ["latest:own_tiktok"], "own", 0, str(write(tmp_path / "t2.json", {"x:zzz": ["x"]})))
    dup = write(tmp_path / "dup.csv", "Video ID,Views\nv1,10\nv1,5\n")
    with pytest.raises(mc.MktError, match="several rows"):
        csvposts.convert(str(dup), "tiktok", "@you", {"id": "Video ID", "views": "Views"}, None)
    assert csvposts.convert(str(dup), "tiktok", "@you", {"id": "Video ID", "views": "Views"}, None, sum_duplicates=True)[0]["metrics"] == {"views": 15}
    other = write(tmp_path / "o.csv", "Video ID,Date\nv1,\"Jan 02, 2026\"\n")
    with pytest.raises(mc.MktError, match="date-format"):
        csvposts.convert(str(other), "tiktok", "@you", {"id": "Video ID", "date": "Date"}, None)
    assert csvposts.convert(str(other), "tiktok", "@you", {"id": "Video ID", "date": "Date"}, None, "%b %d, %Y")[0]["posted_at"] == "2026-01-02"
    with pytest.raises(mc.MktError, match="latest:<name>"):
        rank.run(data_repo, "demo", ["latest"], "own", 0)


# --- mkt-06: X search results combined, trend by share ---


def test_cluster_x_search_and_share_trend(product, data_repo, tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "today_str", lambda: "2026-01-01")
    # first run: two groups of one mention each (a share of 50% each)
    listen.run(data_repo, "demo", [write(tmp_path / "a.json", [{"text": "料金が高すぎる", "source": "web"}, {"text": "設定が難しい", "source": "x"}])], 0.35)
    monkeypatch.setattr(mc, "today_str", lambda: "2026-01-08")
    mc.save_run(product, listen.SKILL, "x_mentions", {"source": "x_api", "query": "q", "posts": [
        {"id": "11", "text": "設定が難しいです", "created_at": "2026-01-07T00:00:00Z", "author_id": "999"},
        {"id": "12", "text": "設定が難しすぎる", "created_at": "2026-01-07T00:00:00Z", "author_id": "998"},
    ]})
    web = write(tmp_path / "b.json", [{"text": "料金が高すぎる", "source": "web"}, {"text": "料金が高すぎて無理", "source": "web",
                                       "url": "https://x.com/someone/status/5"}, {"text": "設定が難しい", "source": "web"}])
    r = listen.run(data_repo, "demo", [str(web), "latest:x_mentions"], 0.35)
    assert r["total"] == 5
    trend = {g["representative"][:4]: g for g in r["groups"]}
    assert trend["設定が難"]["trend"] == "growing" and trend["設定が難"]["share"] == 0.6  # 3 of 5 now, 1 of 2 before
    assert trend["料金が高"]["trend"] == "shrinking"  # 2 of 5 is a smaller share, even though the count rose
    assert all(not g["clear_change"] for g in r["groups"] if "clear_change" in g)  # far too few mentions to be sure
    saved = json.dumps(mc.latest_run(product, listen.SKILL, "clusters")[1], ensure_ascii=False)
    assert "999" not in saved and "x.com/i/status/11" in saved and "someone" not in saved
    # another way of collecting is not compared
    monkeypatch.setattr(mc, "today_str", lambda: "2026-01-15")
    r = listen.run(data_repo, "demo", [write(tmp_path / "c.json", [{"text": "設定が難しい", "source": "reddit"}])], 0.35)
    assert {g["trend"] for g in r["groups"]} == {"not_compared"}


def test_mentions_are_anonymised():
    assert listen.anonymize_text("ask @bob_1 or mail a@b.co, tel 090-1234-5678") == "ask @[handle] or mail [email], tel [phone]"
    assert listen.anonymize_url("https://x.com/alice/status/123?s=20") == "https://x.com/i/status/123"
    assert listen.anonymize_url("https://www.youtube.com/watch?v=xyz&ab_channel=Bob") == "https://www.youtube.com/watch?v=xyz"
    for personal in ("https://www.reddit.com/user/bob", "https://www.youtube.com/@bob", "https://www.youtube.com/user/bob",
                     "https://bob.substack.com/p/x", "https://note.com/bob/n/n1", "https://www.tiktok.com/@bob/video/1", "https://x.com/bob"):
        assert listen.anonymize_url(personal) == ""
    assert listen.anonymize_url("https://www.reddit.com/r/saas/comments/abc/x/") == "https://www.reddit.com/r/saas/comments/abc/x/"
    assert listen.anonymize_url("https://example.com/a?utm=1") == "https://example.com/a"


# --- mkt-07: ranking pages read by script, site pages from the sitemap ---


def test_serp_pages_then_keyword_plan(product, data_repo, tmp_path):
    web = FakeWeb({
        "https://r1.example/a": (200, "<title>T1</title><h2>料金</h2><h2>機能</h2>", "text/html"),
        "https://r2.example/b": (200, "<title>T2</title><h2>料金</h2>", "text/html"),
        "https://r3.example/c": (500, "", "text/html"),
    })
    kws = serp.validate([{"keyword": "crm 比較", "urls": ["https://r1.example/a", "https://r2.example/b", "https://r3.example/c"]},
                         {"keyword": "crm おすすめ", "urls": ["https://r1.example/a", "https://r2.example/b"]}], 10)
    data = serp.collect(kws, web)
    assert web.requests.count("https://r1.example/a") == 1  # a page shared by two keywords is read once
    mc.save_run(product, serp.SKILL, "serp", data)
    assert "https://r3.example/c (HTTP 500)" in serp.summarize(data)
    with pytest.raises(mc.MktError, match="read_with"):
        serp.supplement(product, [{"url": "https://r3.example/c", "title": "T3", "headings": ["H2 料金"]}])
    serp.supplement(product, [{"url": "https://r3.example/c", "read_with": "web_fetch", "title": "T3", "headings": ["H2 料金"]}])
    r = kplan.run(data_repo, "demo", None, "latest", 50, 2)
    assert r["intent_groups"][0]["common_headings"][0] == {"heading": "h2 料金", "pages": 5}
    with pytest.raises(mc.MktError, match="not http"):
        serp.validate([{"keyword": "k", "urls": ["ftp://x"]}], 10)


def test_sitemap_pages_follow_index():
    web = FakeWeb({
        "https://s.example/robots.txt": (200, "Sitemap: https://s.example/index.xml\n", "text/plain"),
        "https://s.example/index.xml": (200, '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><sitemap><loc>https://s.example/a.xml</loc></sitemap><sitemap><loc>https://s.example/b.xml</loc></sitemap></sitemapindex>', "application/xml"),
        "https://s.example/a.xml": (200, '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://s.example/p1</loc><lastmod>2026-01-01</lastmod></url></urlset>', "application/xml"),
        "https://s.example/p1": (200, "<title>Page one</title>", "text/html"),
    })
    found, problems = sitemap.collect("https://s.example", None, 20, web)
    assert [p["url"] for p in found] == ["https://s.example/p1"] and found[0]["lastmod"] == "2026-01-01"
    assert problems == ["https://s.example/b.xml: HTTP 404"]
    sitemap.add_titles(found, 1, web)
    assert found[0]["title"] == "Page one"
    with pytest.raises(mc.MktError, match="No pages found"):
        sitemap.collect("https://none.example", None, 20, FakeWeb({}))


# --- mkt-08: pages from manifests, live check, URL normalisation ---


def test_theme_performance_from_manifests(product, data_repo, tmp_path):
    set_config(product, gsc_property="sc-domain:e.example")
    tpl = write(tmp_path / "t.html", "<h1>{name}</h1>")
    gen.run(data_repo, "demo", write(tmp_path / "r.json", [{"slug": "a", "theme": "industry", "name": "A"},
                                                           {"slug": "b", "theme": "industry", "name": "B"},
                                                           {"slug": "c", "theme": "city", "name": "C"}]), tpl, None, None)
    web = FakeWeb({"https://e.example/robots.txt": (404, "", "text/plain"),
                   "https://e.example/tools/a": (200, "<p>a</p>", "text/html"),
                   "https://e.example/tools/c": (200, "<p>c</p>", "text/html")})
    def gsc(method, url, headers=None, body=None, **kw):
        if body["dimensions"] == ["date"]:
            return {"rows": [{"keys": ["2026-03-27"]}, {"keys": ["2026-03-28"]}]}
        return {"rows": [{"keys": ["https://E.example/tools/a/"], "clicks": 3, "impressions": 90}]}

    with pytest.raises(mc.MktError, match="not recorded as published"):
        theme.run(data_repo, "demo", None, None, None, "https://e.example/tools/", True, http=gsc, opener=web)
    mc.record_history(product, theme.SKILL, "published", "applied", {"date": "2026-01-10", "slugs": "a,b"})
    mc.record_history(product, theme.SKILL, "published", "applied", {"date": "2026-03-20", "slugs": "c"})
    r = theme.run(data_repo, "demo", None, None, None, "https://e.example/tools/", True, http=gsc, opener=web)
    assert r["period"] == "2026-03-01..2026-03-28"  # the 28 days ending on the last day with data
    ind = next(t for t in r["themes"] if t["theme"] == "industry")
    assert ind["pages"] == 1 and ind["impressions"] == 90  # trailing slash and host case do not matter
    assert [p["url"] for p in r["not_live"]] == ["https://e.example/tools/b"]
    assert [p["url"] for p in r["too_new"]] == ["https://e.example/tools/c"]  # published 8 days before the period ended
    r2 = theme.run(data_repo, "demo", None, None, "2026-04-01:2026-04-28", "https://e.example/tools", False, http=gsc)
    assert sum(t["pages"] for t in r2["themes"]) == 3 and r2["not_live"] == [] and r2["too_new"] == []


# --- mkt-09: default periods and the facts for ruling out other causes ---


def test_rank_drop_defaults_and_context(product, data_repo, monkeypatch):
    set_config(product, gsc_property="sc-domain:e.example")
    monkeypatch.setattr(mc, "today_str", lambda: "2026-03-31")
    asked = []

    def fake(method, url, headers=None, body=None, **kw):
        asked.append((body["startDate"], body["endDate"], tuple(body["dimensions"])))
        dims = body["dimensions"]
        if dims == ["date"]:
            return {"rows": [{"keys": ["2026-03-27"]}, {"keys": ["2026-03-28"]}]}
        if dims == ["query", "page"]:
            if body["startDate"] == "2026-02-01":
                return {"rows": [{"keys": ["crm", "https://e.example/p"], "clicks": 280, "impressions": 2000, "position": 3}]}
            return {"rows": [{"keys": ["crm", "https://e.example/p"], "clicks": 28, "impressions": 1500, "position": 9}]}
        if dims == []:
            return {"rows": [{"clicks": 2800 if body["startDate"] == "2026-02-01" else 2500, "impressions": 1}]}
        return {"rows": [{"keys": ["https://e.example/p/"], "clicks": 56}]}

    web = FakeWeb({"https://e.example/robots.txt": (404, "", "text/plain"), "https://e.example/p": (200, "<p>x</p>", "text/html", "https://e.example/q")})
    r = drop.run(data_repo, "demo", None, None, None, None, 1, 10, http=fake, opener=web)
    assert r["current_period"] == "2026-03-01..2026-03-28" and r["previous_period"] == "2026-02-01..2026-02-28"
    assert ("2025-03-02", "2025-03-29", ()) in asked  # the same 28 days a year earlier, same weekdays
    assert r["context"]["site"]["current"]["clicks_per_day"] == round(2500 / 28, 3)
    page = r["context"]["pages"][0]
    assert page["clicks_per_day_year_ago"] == 2.0 and page["now"]["redirected"] is True
    assert "redirects to https://e.example/q" in drop.summarize(r)
    with pytest.raises(mc.MktError, match="both"):
        drop.run(data_repo, "demo", None, "2026-03-01:2026-03-28", None, None, 1, http=fake)


# --- mkt-10: render the editing-only variants with ffmpeg ---


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg is not installed")
def test_render_variants(product, data_repo, tmp_path):
    src = tmp_path / "src.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=30:duration=6", "-f", "lavfi",
                    "-i", "sine=frequency=440:duration=6", "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(src)], check=True)
    vmat.run(data_repo, "demo", write(tmp_path / "p.json", {
        "base_id": "v1", "rights": {"basis": "own", "evidence": "shot by us"},
        "elements": {"hook": "old line", "cta": "old cta", "voice": "A"}, "alternatives": {"hook": ["new line"], "cta": ["new cta"]},
        "original_results": {"views": 1000, "retained": 300, "signups": 10}, "min_lift": 0.2}))
    fonts = [p for p in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf") if shutil.os.path.exists(p)]
    if not fonts:
        pytest.skip("no font file available")
    spec = write(tmp_path / "spec.json", {"source": str(src), "font": fonts[0], "variants": [
        {"variant_id": "v1.hook1", "texts": [{"text": "新しい一言", "start": 0, "end": 2, "position": "top", "size": 32}]},
        {"variant_id": "v1.cta1", "segments": [[0, 2], [4, 6]]},
    ]})
    out_dir = tmp_path / "videos"
    done = render.render(data_repo, "demo", str(spec), str(out_dir))
    assert [d["variant_id"] for d in done] == ["v1.hook1", "v1.cta1"]
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", done[1]["file"]], capture_output=True, text=True)
    assert abs(float(probe.stdout) - 4.0) < 0.3  # two 2-second parts
    assert mc.latest_run(product, render.SKILL, "renders")[1]["variants"][0]["file"].endswith("v1.hook1.mp4")
    with pytest.raises(mc.MktError, match="outside the data repository"):
        render.render(data_repo, "demo", str(spec), str(data_repo / "videos"))


def test_render_variants_refuses_unplanned_and_identity(product, data_repo, tmp_path):
    vmat.run(data_repo, "demo", write(tmp_path / "p.json", {
        "base_id": "v1", "rights": {"basis": "own", "evidence": "e", "synthetic_media_consent": True},
        "elements": {"hook": "h", "voice": "A"}, "alternatives": {"hook": ["h2"], "voice": ["B"]},
        "original_results": {"views": 1000, "retained": 300, "signups": 10}, "min_lift": 0.2}))
    plan = mc.latest_run(product, render.SKILL, "plan")[1]
    src = write(tmp_path / "src.mp4", "x")
    with pytest.raises(mc.MktError, match="planned variants"):
        render.validate({"source": str(src), "variants": [{"variant_id": "other", "segments": [[0, 1]]}]}, plan)
    with pytest.raises(mc.MktError, match="re-shoot"):
        render.validate({"source": str(src), "variants": [{"variant_id": "v1.voice1", "segments": [[0, 1]]}]}, plan)
    with pytest.raises(mc.MktError, match="font"):
        render.validate({"source": str(src), "variants": [{"variant_id": "v1.hook1", "texts": [{"text": "x", "start": 0, "end": 1}]}]}, plan)
    with pytest.raises(mc.MktError, match="nothing to change"):
        render.validate({"source": str(src), "variants": [{"variant_id": "v1.hook1"}]}, plan)
    with pytest.raises(mc.MktError, match="finite"):
        render.validate({"source": str(src), "variants": [{"variant_id": "v1.hook1", "segments": [[0, float("inf")]]}]}, plan)
    with pytest.raises(mc.MktError, match="same file"):
        render.validate({"source": str(src), "variants": [{"variant_id": "v1.hook1", "segments": [[0, 1]]}, {"variant_id": "v1.hook1", "segments": [[1, 2]]}]}, plan)
    with pytest.raises(mc.MktError, match="after the video ends"):
        render.check_times([{"variant_id": "x", "segments": [[0, 9]]}], 6.0)
    with pytest.raises(mc.MktError, match="after the variant ends"):
        render.check_times([{"variant_id": "x", "segments": [[0, 2]], "texts": [{"start": 0, "end": 3}]}], 6.0)


# --- mkt-13: before/after numbers for one page from GA4 ---


def test_compare_change_from_ga4(product, data_repo, monkeypatch):
    set_config(product, ga4_property_id="1", funnel_stages=["visit", "signup", "first_use"],
               funnel_ga4_events={"visit": "session_start", "signup": "sign_up", "first_use": "first_use"})
    ranges = []

    def fake(method, url, headers=None, body=None, **kw):
        r = body["dateRanges"][0]
        ranges.append((r["startDate"], r["endDate"]))
        first = body["funnel"]["steps"][0]["filterExpression"]["andGroup"]["expressions"][1]["funnelFieldFilter"]["stringFilter"]["value"]
        assert first == "/lp-a"  # the query string is not part of the landing page
        if r["startDate"] < "2026-01-01":
            return _funnel([0, 0])  # outside GA4's data retention
        return _funnel([4000, 120 if r["startDate"] < "2026-02-01" else 180])

    ga4 = {"page": "/lp-a?utm_source=x", "change_date": "2026-02-01", "days": 28, "from_stage": None, "to_stage": None}
    data = chg.from_ga4(product, http=fake, today="2026-03-10", **ga4)
    assert ranges[:2] == [("2026-01-04", "2026-01-31"), ("2026-02-02", "2026-03-01")]  # the change day is left out
    assert ranges[2:] == [("2025-01-05", "2025-02-01"), ("2025-02-03", "2025-03-02")]  # the same dates a year earlier
    assert data["control"]["conversions"] == 120 and data["treatment"]["conversions"] == 180
    assert "year_ago" not in data and "data retention" in data["year_ago_note"]
    monkeypatch.setattr(mc, "today_str", lambda: "2026-03-10")
    r = chg.run(data_repo, "demo", None, "lp-a", 0.05, ga4, http=fake)
    assert r["verdict"] == "better" and r["caveat"]
    assert mc.latest_run(product, chg.SKILL, "lp-a")[1]["metric"] == "visit -> signup on /lp-a"
    with pytest.raises(mc.MktError, match="has not ended"):
        chg.from_ga4(product, http=fake, today="2026-03-01", **ga4)
    with pytest.raises(mc.MktError, match="must come before"):
        chg.from_ga4(product, http=fake, today="2026-03-10", **{**ga4, "from_stage": "signup", "to_stage": "visit"})
    with pytest.raises(mc.MktError, match="either --input"):
        chg.run(data_repo, "demo", None, "lp-a", 0.05, None)


def test_sitemap_refuses_doctype_and_other_hosts():
    with pytest.raises(mc.MktError, match="DOCTYPE"):
        sitemap._locs('<!DOCTYPE x [<!ENTITY a "b">]><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"/>')
    web = FakeWeb({
        "https://s.example/robots.txt": (200, "Sitemap: https://s.example/i.xml\nSitemap: https://other.example/x.xml\n", "text/plain"),
        "https://s.example/i.xml": (200, '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://s.example/a</loc></url>'
                                          '<url><loc>https://other.example/b</loc></url></urlset>', "application/xml"),
    })
    found, problems = sitemap.collect("https://s.example", None, 20, web)
    assert [p["url"] for p in found] == ["https://s.example/a"]
    assert any("other.example" in p and "not read" in p for p in problems)


def test_generate_pages_adds_to_the_days_manifest_and_records(product, data_repo, tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "today_str", lambda: "2026-01-01")
    tpl = write(tmp_path / "t.html", "<h1>{name}</h1>")
    gen.run(data_repo, "demo", write(tmp_path / "r1.json", [{"slug": "a", "theme": "t", "name": "A"}]), tpl, None, None)
    gen.run(data_repo, "demo", write(tmp_path / "r2.json", [{"slug": "b", "theme": "t", "name": "B"}]), tpl, None, None)
    manifest = mc.latest_run(product, gen.SKILL, "manifest")[1]
    assert sorted(p["slug"] for p in manifest["pages"]) == ["a", "b"]
    assert [e["slugs"] for e in mc.read_history(product, gen.SKILL) if e["type"] == "batch"] == [["a"], ["b"]]


def test_support_themes_stores_no_message_text(product, data_repo, tmp_path):
    sup = load_script("mkt-15-lifecycle", "support_themes")
    msgs = write(tmp_path / "m.json", [{"text": "設定で止まった a@b.co"}, {"text": "設定で止まった 090-1234-5678"}, {"text": "請求の質問"}])
    r = sup.run(data_repo, "demo", str(msgs), 0.35)
    saved = json.dumps(mc.latest_run(product, sup.SKILL, "support_themes")[1], ensure_ascii=False)
    assert "設定" not in saved and "a@b.co" not in saved and r["groups"][0]["messages"] == [0, 1]
    assert all("[email]" in e or "[phone]" in e for e in r["examples"][0])
