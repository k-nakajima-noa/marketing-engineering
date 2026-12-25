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
    assert "robots.txt" in by["jobs"]["error"]
    assert "Read these with web fetch" in pages.summarize(rows)
    pages.supplement(product, [{"competitor": "Acme", "page": "jobs", "text": "Engineer"}])
    with pytest.raises(mc.MktError, match="not one of today's pages"):
        pages.supplement(product, [{"competitor": "Acme", "page": "blog", "text": "x"}])
    result = snap.run(data_repo, "demo", None)  # reads the latest fetched.json
    assert {c["page"]: c["status"] for c in result["changes"]} == {"pricing": "first_seen", "jobs": "first_seen"}
    with pytest.raises(mc.MktError, match="No competitor pages"):
        pages.targets({"competitors": []}, None)


# --- mkt-02: default months, saved stages, funnel reads the latest ---


def test_fetch_stages_defaults_and_funnel_latest(product, data_repo, monkeypatch):
    set_config(product, ga4_property_id="123", funnel_stages=["visit", "signup"], funnel_ga4_events={"visit": "session_start", "signup": "sign_up"})
    monkeypatch.setattr(mc, "today_str", lambda: "2026-03-10")
    seen = []

    def fake(method, url, headers=None, body=None, **kw):
        seen.append(body["dateRanges"][0])
        return {"dimensionHeaders": [{"name": "eventName"}], "metricHeaders": [{"name": "totalUsers"}],
                "rows": [{"dimensionValues": [{"value": "session_start"}], "metricValues": [{"value": "1000"}]},
                         {"dimensionValues": [{"value": "sign_up"}], "metricValues": [{"value": "30"}]}]}

    path = stages.run(data_repo, "demo", None, None, None, http=fake)
    assert path.parent.name == "2026-03-10"
    assert seen == [{"startDate": "2026-02-01", "endDate": "2026-02-28"}, {"startDate": "2026-01-01", "endDate": "2026-01-31"}]
    r = funnel.run(data_repo, "demo", None)
    assert r["total"]["current_label"] == "2026-02-01..2026-02-28"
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


def test_meta_default_periods(monkeypatch):
    monkeypatch.setattr(mc, "today_str", lambda: "2026-03-31")
    assert meta.periods(None, None) == ("2026-02-17:2026-03-16", "2026-03-17:2026-03-30")
    with pytest.raises(mc.MktError, match="both"):
        meta.periods("2026-01-01:2026-01-28", None)


def test_import_ads_csv_then_fatigue(product, data_repo, tmp_path):
    header = "Ad ID,Ad name,Impr.,Clicks,Conv.,Cost\n"
    base = write(tmp_path / "b.csv", header + '1,A,"20,000","2,000",100,"¥12,000"\n2,B,100,10,1,500\n,Total,1,1,1,1\n')
    rec = write(tmp_path / "r.csv", header + '1,A,"10,000","1,000",20,"¥6,000"\n1,A,"10,000","1,000",30.7,"¥6,000"\n3,New,10,1,0,1\n')
    cols = {"id": "Ad ID", "name": "Ad name", "impressions": "Impr.", "clicks": "Clicks", "conversions": "Conv.", "spend": "Cost"}
    data = csvads.build(str(base), str(rec), cols, "b", "r", "tiktok_ads")
    assert [a["ad_id"] for a in data["ads"]] == ["1"]
    assert data["ads"][0]["recent"] == {"impressions": 20000, "clicks": 2000, "conversions": 50, "spend": 12000.0}
    mc.save_run(product, csvads.SKILL, "ads", data)
    assert fatigue.run(data_repo, "demo", None, 0.05, 0)["fatigued_ids"] == ["1"]
    with pytest.raises(mc.MktError, match="Columns"):
        csvads.build(str(base), str(rec), {**cols, "clicks": "Klicks"}, "b", "r", "x")
    bad = write(tmp_path / "bad.csv", header + "1,A,10,20,1,1\n")
    with pytest.raises(mc.MktError, match="impressions >= clicks"):
        csvads.build(str(bad), str(rec), cols, "b", "r", "x")


# --- mkt-05: CSV import, tags file, several saved fetches ---


def test_import_posts_and_rank_with_tags(product, data_repo, tmp_path):
    csv = write(tmp_path / "tt.csv", "Video ID,Link,Caption,Date,Views,Likes,Shares\nv1,https://t/1,hi,2026/11/02,\"1,000\",50,10\nv2,,yo,,500,5,0\n")
    cols = {"id": "Video ID", "url": "Link", "text": "Caption", "date": "Date", "views": "Views", "likes": "Likes", "shares": "Shares"}
    posts = csvposts.convert(str(csv), "tiktok", "@you", cols, None)
    assert posts[0]["posted_at"] == "2026-11-02" and posts[0]["metrics"] == {"views": 1000, "likes": 50, "shares": 10}
    mc.save_run(product, rank.SKILL, "own_tiktok", posts)
    mc.save_run(product, rank.SKILL, "own_instagram", [{"platform": "instagram", "post_id": "m1", "metrics": {"views": 100, "saves": 9}, "tags": ["format:carousel_album"]}])
    tags = write(tmp_path / "tags.json", {"v1": ["hook:question"], "m1": ["hook:question", "format:carousel_album"]})
    r = rank.run(data_repo, "demo", ["latest:own_tiktok", "latest:own_instagram"], "own", 0, str(tags))
    by = {p["post_id"]: p for p in r["posts"]}
    assert by["m1"]["tags"] == ["format:carousel_album", "hook:question"] and by["v1"]["tags"] == ["hook:question"]
    assert next(t for t in r["tags"] if t["tag"] == "hook:question")["posts"] == 2
    with pytest.raises(mc.MktError, match="not in the input"):
        rank.run(data_repo, "demo", ["latest:own_tiktok"], "own", 0, str(write(tmp_path / "t2.json", {"zzz": ["x"]})))
    with pytest.raises(mc.MktError, match="latest:<name>"):
        rank.run(data_repo, "demo", ["latest"], "own", 0)


# --- mkt-06: X search results combined, trend by share ---


def test_cluster_x_search_and_share_trend(product, data_repo, tmp_path, monkeypatch):
    monkeypatch.setattr(mc, "today_str", lambda: "2026-01-01")
    # first run: two groups of one mention each (a share of 50% each)
    listen.run(data_repo, "demo", [write(tmp_path / "a.json", [{"text": "料金が高すぎる"}, {"text": "設定が難しい"}])], 0.35)
    monkeypatch.setattr(mc, "today_str", lambda: "2026-01-08")
    mc.save_run(product, listen.SKILL, "x_mentions", {"source": "x_api", "query": "q", "posts": [
        {"id": "11", "text": "設定が難しいです", "created_at": "2026-01-07T00:00:00Z", "author_id": "999"},
        {"id": "12", "text": "設定が難しすぎる", "created_at": "2026-01-07T00:00:00Z", "author_id": "998"},
    ]})
    web = write(tmp_path / "b.json", [{"text": "料金が高すぎる"}, {"text": "料金が高すぎて無理"}, {"text": "設定が難しい"}])
    r = listen.run(data_repo, "demo", [str(web), "latest:x_mentions"], 0.35)
    assert r["total"] == 5
    trend = {g["representative"][:4]: g for g in r["groups"]}
    assert trend["設定が難"]["trend"] == "growing" and trend["設定が難"]["share"] == 0.6  # 3 of 5 now, 1 of 2 before
    assert trend["料金が高"]["trend"] == "shrinking"  # 2 of 5 is a smaller share, even though the count rose
    assert all(not g["clear_change"] for g in r["groups"] if "clear_change" in g)  # far too few mentions to be sure
    saved = json.dumps(mc.latest_run(product, listen.SKILL, "clusters")[1])
    assert "999" not in saved and "x.com/i/status/11" in saved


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
    serp.supplement(product, [{"url": "https://r3.example/c", "title": "T3", "headings": ["H2 料金"]}])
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
    rows = {"rows": [{"keys": ["https://E.example/tools/a/"], "clicks": 3, "impressions": 90}]}
    r = theme.run(data_repo, "demo", None, None, None, "https://e.example/tools/", True, http=lambda *a, **k: rows, opener=web)
    ind = next(t for t in r["themes"] if t["theme"] == "industry")
    assert ind["pages"] == 1 and ind["impressions"] == 90  # trailing slash and host case do not matter
    assert [p["url"] for p in r["not_live"]] == ["https://e.example/tools/b"]
    r2 = theme.run(data_repo, "demo", None, None, "2026-01-01:2026-01-28", "https://e.example/tools", False, http=lambda *a, **k: rows)
    assert sum(t["pages"] for t in r2["themes"]) == 3 and r2["not_live"] == []


# --- mkt-09: default periods and the facts for ruling out other causes ---


def test_rank_drop_defaults_and_context(product, data_repo, monkeypatch):
    set_config(product, gsc_property="sc-domain:e.example")
    monkeypatch.setattr(mc, "today_str", lambda: "2026-03-31")
    asked = []

    def fake(method, url, headers=None, body=None, **kw):
        asked.append((body["startDate"], body["endDate"], tuple(body["dimensions"])))
        dims = body["dimensions"]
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
        "elements": {"hook": "old line", "cta": "old cta", "voice": "A"}, "alternatives": {"hook": ["new line"], "cta": ["new cta"]}}))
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
        "elements": {"hook": "h", "voice": "A"}, "alternatives": {"hook": ["h2"], "voice": ["B"]}}))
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


# --- mkt-13: before/after numbers for one page from GA4 ---


def test_compare_change_from_ga4(product, data_repo, monkeypatch):
    set_config(product, ga4_property_id="1", funnel_stages=["visit", "signup", "first_use"],
               funnel_ga4_events={"visit": "session_start", "signup": "sign_up", "first_use": "first_use"})
    ranges = []

    def fake(method, url, headers=None, body=None, **kw):
        r = body["dateRanges"][0]
        ranges.append((r["startDate"], r["endDate"]))
        before = r["startDate"] < "2026-02-01"
        users = {"session_start": 4000, "sign_up": 120 if before else 180}
        return {"dimensionHeaders": [{"name": "eventName"}, {"name": "landingPagePlusQueryString"}], "metricHeaders": [{"name": "totalUsers"}],
                "rows": [{"dimensionValues": [{"value": ev}, {"value": "/lp-a"}], "metricValues": [{"value": str(n)}]} for ev, n in users.items()]}

    ga4 = {"page": "/lp-a", "change_date": "2026-02-01", "days": 28, "from_stage": None, "to_stage": None}
    data = chg.from_ga4(product, http=fake, today="2026-03-10", **ga4)
    assert ranges == [("2026-01-04", "2026-01-31"), ("2026-02-02", "2026-03-01")]  # the change day is left out
    assert data["control"]["conversions"] == 120 and data["treatment"]["conversions"] == 180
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
