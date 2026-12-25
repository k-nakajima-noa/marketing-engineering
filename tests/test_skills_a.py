"""Tests for mkt-00 to mkt-05."""

import json

import pytest

import mkt_common as mc
from conftest import load_script, write

init = load_script("mkt-00-context", "init_product")
snap = load_script("mkt-01-competitor-watch", "snapshot_diff")
funnel = load_script("mkt-02-growth-strategy", "funnel")
stages = load_script("mkt-02-growth-strategy", "fetch_stages")
adpat = load_script("mkt-03-competitor-ads", "ad_patterns")
archive = load_script("mkt-03-competitor-ads", "ads_archive_fetch")
fatigue = load_script("mkt-04-ad-rotation", "fatigue")
meta = load_script("mkt-04-ad-rotation", "fetch_meta_ads")
gads = load_script("mkt-04-ad-rotation", "fetch_google_ads")
status = load_script("mkt-04-ad-rotation", "set_meta_ad_status")
rank = load_script("mkt-05-social-content", "post_rank")
yt = load_script("mkt-05-social-content", "fetch_youtube")
ig = load_script("mkt-05-social-content", "fetch_instagram")


# --- mkt-00 ---


def test_init_product_creates_and_keeps(data_repo):
    r = init.init_product(data_repo, "demo", "Demo")
    assert set(r["created"]) == {"context.md", "config.json", "budget.json"}
    pdir = data_repo / "products" / "demo"
    assert mc.load_budget(pdir)["currency"] == "JPY"
    (pdir / "context.md").write_text("changed")
    assert init.init_product(data_repo, "demo")["created"] == []
    assert (pdir / "context.md").read_text() == "changed"
    assert mc.unfilled_sections(init.context_template("X")) == [t for t, _ in init.CONTEXT_SECTIONS]


def test_init_product_requires_data_repo(tmp_path):
    with pytest.raises(mc.MktError, match="mkt-data.json"):
        init.init_product(tmp_path, "demo")


# --- mkt-01 ---


def test_snapshot_diff_flow(product, data_repo, tmp_path):
    f1 = write(
        tmp_path / "a.json",
        [
            {"competitor": "A", "page": "pricing", "url": "u", "text": "Plan 10\nPlan 20"},
            {"competitor": "A", "page": "jobs", "url": "u2", "text": "Engineer"},
        ],
    )
    r1 = snap.run(data_repo, "demo", f1, date="2026-01-01")
    assert {c["status"] for c in r1["changes"]} == {"first_seen"} and not r1["had_previous"]
    f2 = write(
        tmp_path / "b.json",
        [
            {"competitor": "A", "page": "pricing", "url": "u", "text": "Plan 10\nPlan 30"},
            {"competitor": "A", "page": "jobs", "url": "u2", "text": "", "error": "403"},
        ],
    )
    r2 = snap.run(data_repo, "demo", f2, date="2026-01-08")
    by = {c["page"]: c for c in r2["changes"]}
    assert by["pricing"]["status"] == "changed" and by["pricing"]["added"] == ["Plan 30"] and by["pricing"]["removed"] == ["Plan 20"]
    assert by["jobs"]["status"] == "fetch_failed"
    # the last good text of the failed page is kept as the baseline
    f3 = write(tmp_path / "c.json", [{"competitor": "A", "page": "jobs", "url": "u2", "text": "Engineer\nDesigner"}])
    r3 = snap.run(data_repo, "demo", f3, date="2026-01-15")
    by3 = {c["page"]: c for c in r3["changes"]}
    assert by3["jobs"]["status"] == "changed" and by3["jobs"]["added"] == ["Designer"]
    assert by3["pricing"]["status"] == "not_checked"
    assert "changed 1" in snap.summarize(r3)


def test_snapshot_diff_rejects_bad_input(product, data_repo, tmp_path):
    with pytest.raises(mc.MktError, match="Duplicate"):
        snap.run(data_repo, "demo", write(tmp_path / "d.json", [{"competitor": "A", "page": "p"}] * 2))
    with pytest.raises(mc.MktError):
        snap.run(data_repo, "demo", write(tmp_path / "e.json", {"x": 1}))


# --- mkt-02 ---

STAGES = ["visit", "signup", "pay"]


def test_funnel_ranks_significant_drop(product, data_repo, tmp_path):
    data = {
        "stages": STAGES,
        "current": {"label": "now", "counts": {"visit": 10000, "signup": 300, "pay": 30}},
        "previous": {"label": "before", "counts": {"visit": 10000, "signup": 500, "pay": 50}},
        "segments": {"organic": {"current": {"counts": {"visit": 100, "signup": 5, "pay": 1}}}},
    }
    r = funnel.run(data_repo, "demo", write(tmp_path / "f.json", data))
    t = r["total"]
    assert t["bottlenecks"][0] == "visit->signup"
    s0 = t["steps"][0]
    assert s0["significant_drop"] and s0["expected_final_loss"] == pytest.approx((0.05 - 0.03) * 10000 * 0.1)
    assert t["steps"][1]["expected_final_loss"] == 0  # signup->pay rate did not fall
    assert r["segments"]["organic"]["bottlenecks"] == []
    assert "visit->signup" in funnel.summarize(r)


def test_funnel_validation(product, data_repo, tmp_path):
    bad = {"stages": STAGES, "current": {"counts": {"visit": 10, "signup": 20, "pay": 1}}}
    with pytest.raises(mc.MktError, match="larger than"):
        funnel.run(data_repo, "demo", write(tmp_path / "g.json", bad))
    with pytest.raises(mc.MktError, match="distinct"):
        funnel.run(data_repo, "demo", write(tmp_path / "h.json", {"current": {"counts": {}}}))
    with pytest.raises(mc.MktError, match="no count"):
        funnel.run(data_repo, "demo", write(tmp_path / "i.json", {"stages": STAGES, "current": {"counts": {"visit": 1}}}))


def test_fetch_stages_builds_input(product, data_repo, monkeypatch):
    for k in ("GOOGLE_ACCESS_TOKEN", "GOOGLE_REFRESH_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    cfg = mc.load_config(product)
    cfg.update(ga4_property_id="123", funnel_stages=["visit", "signup"], funnel_ga4_events={"visit": "session_start", "signup": "sign_up"})
    mc.write_json(product / "config.json", cfg)

    def fake(method, url, headers=None, body=None, **kw):
        seg = "funnelBreakdown" in body
        dims = [{"name": "funnelStepName"}] + ([{"name": "sessionDefaultChannelGroup"}] if seg else [])
        rows = []
        for key in (["RESERVED_TOTAL", "Organic"] if seg else [None]):
            for i, n in ((1, 100), (2, 9)):
                rows.append({"dimensionValues": [{"value": f"{i}. s"}] + ([{"value": key}] if key else []), "metricValues": [{"value": str(n)}]})
        return {"funnelTable": {"dimensionHeaders": dims, "metricHeaders": [{"name": "activeUsers"}], "rows": rows}}

    out = stages.build(data_repo, "demo", "2026-11-01:2026-11-30", "2026-10-01:2026-10-31", "sessionDefaultChannelGroup", http=fake)
    assert out["current"]["counts"] == {"visit": 100, "signup": 9}
    assert out["segments"]["Organic"]["previous"]["counts"] == {"visit": 100, "signup": 9}


def test_fetch_stages_requires_config(product, data_repo):
    with pytest.raises(mc.MktError, match="ga4_property_id"):
        stages.build(data_repo, "demo", "2026-11-01:2026-11-30", None, None, http=lambda *a, **k: {})


# --- mkt-03 ---


def test_ad_patterns(product, data_repo, tmp_path):
    ads = [
        {"advertiser": "A", "text": "初月無料で今すぐ始めよう", "start_date": "2026-01-01", "end_date": None},
        {"advertiser": "B", "text": "初月無料で今すぐ始めよう！", "start_date": "2026-03-01", "end_date": "2026-03-10"},
        {"advertiser": "C", "text": "全く別の訴求です", "start_date": None},
    ]
    r = adpat.run(data_repo, "demo", [write(tmp_path / "ads.json", ads)], "2026-03-31", 0.45)
    assert r["ads_by_duration"][0]["advertiser"] == "A" and r["ads_by_duration"][0]["running_days"] == 90
    assert r["ads_by_duration"][-1]["running_days"] is None
    top = r["message_groups"][0]
    assert top["size"] == 2 and top["advertisers"] == ["A", "B"] and top["max_running_days"] == 90
    assert "Repeated messages" in adpat.summarize(r)
    with pytest.raises(mc.MktError, match="ends before"):
        adpat.analyze([{"advertiser": "A", "text": "x", "start_date": "2026-02-01", "end_date": "2026-01-01"}], "2026-03-01")


def test_ads_archive_fetch(monkeypatch):
    monkeypatch.setenv("META_ACCESS_TOKEN", "tok")
    calls = []

    def fake(method, url, params=None, headers=None, **kw):
        calls.append((url, params))
        assert headers == {"Authorization": "Bearer tok"}
        if len(calls) == 1:
            return {
                "data": [
                    {"id": "1", "page_name": "A", "ad_creative_bodies": ["copy"], "ad_delivery_start_time": "2026-01-01T00:00:00+0000"}
                ],
                "paging": {"next": "https://graph.facebook.com/next"},
            }
        return {"data": [{"id": "2", "page_name": "B", "ad_creative_bodies": []}]}

    rows = archive.fetch("v25.0", ["DE"], [], "crm", "ALL", 200, http=fake)
    assert rows == [
        {
            "advertiser": "A",
            "ad_id": "1",
            "text": "copy",
            "start_date": "2026-01-01",
            "end_date": None,
            "platforms": [],
            "url": "https://www.facebook.com/ads/library/?id=1",
            "source": "ads_archive_api",
        }
    ]
    assert calls[0][1]["ad_reached_countries"] == "['DE']" and "access_token" not in calls[0][1]
    assert calls[1] == ("https://graph.facebook.com/next", None)
    with pytest.raises(mc.MktError, match="another host"):
        archive.fetch("v25.0", ["DE"], [], "crm", "ALL", 200, http=lambda *a, **k: {"data": [], "paging": {"next": "https://evil.example/next"}})
    for args in [("25", ["DE"], [], "x"), ("v25.0", [], [], "x"), ("v25.0", ["DE"], [], None), ("v25.0", ["D E"], [], "x")]:
        with pytest.raises(mc.MktError):
            archive.fetch(*args, "ALL", 10, http=fake)


# --- mkt-04 ---


def _ad(aid, base, rec):
    return {
        "ad_id": aid,
        "name": aid,
        "baseline": dict(zip(("impressions", "clicks", "conversions"), base)),
        "recent": dict(zip(("impressions", "clicks", "conversions"), rec)),
    }


def test_fatigue(product, data_repo, tmp_path):
    data = {
        "ads": [
            _ad("tired", (20000, 2000, 100), (20000, 2000, 50)),
            _ad("fine", (20000, 2000, 100), (20000, 2000, 98)),
            _ad("small", (100, 10, 1), (100, 10, 0)),
        ]
    }
    r = fatigue.run(data_repo, "demo", write(tmp_path / "ads.json", data), 0.05, 0)
    assert r["fatigued_ids"] == ["tired"]
    small = next(a for a in r["ads"] if a["ad_id"] == "small")
    assert not small["tests"]["cvr"]["valid"]  # too few conversions for the test
    tired = next(a for a in r["ads"] if a["ad_id"] == "tired")
    assert tired["dropped"] == ["cvr"] and tired["cpa_ratio"] is None
    ctr = fatigue.evaluate({"ads": [_ad("ctr", (20000, 2000, 100), (20000, 1000, 50))]})
    assert ctr["ads"][0]["dropped"] == ["ctr"]  # fewer clicks per impression, same conversions per click
    view = fatigue.evaluate({"ads": [_ad("view", (20000, 2000, 100), (20000, 50, 80))]})
    assert "cvr" not in view["ads"][0]["tests"] and "after a view" in view["ads"][0]["notes"][0]
    r2 = fatigue.evaluate(data, 0.05, min_impressions=50000)
    assert r2["fatigued_ids"] == [] and all(not a["judged"] for a in r2["ads"])
    with pytest.raises(mc.MktError, match="impressions >= clicks"):
        fatigue.evaluate({"ads": [_ad("x", (10, 20, 1), (10, 5, 1))]})
    with pytest.raises(mc.MktError, match="alpha"):
        fatigue.evaluate(data, 0.6)


def test_fetch_meta_ads(monkeypatch):
    monkeypatch.delenv("META_ACCESS_TOKEN", raising=False)

    def fake(method, url, params=None, **kw):
        assert "inline_link_clicks" in params["fields"].split(",")  # link clicks, not every click
        since = json.loads(params["time_range"])["since"]
        clicks = 100 if since < "2026-10-29" else 80
        return {
            "data": [
                {
                    "ad_id": "1",
                    "ad_name": "A",
                    "impressions": "1000",
                    "clicks": "999",
                    "inline_link_clicks": str(clicks),
                    "spend": "12.5",
                    "actions": [{"action_type": "lead", "value": "7"}, {"action_type": "link_click", "value": "90"}],
                },
                {"ad_id": "2", "ad_name": "new", "impressions": "10", "inline_link_clicks": "1"}
                if since >= "2026-10-29"
                else {"ad_id": "3", "ad_name": "old", "impressions": "5", "inline_link_clicks": "0"},
            ]
        }

    out = meta.fetch("v25.0", "123", "2026-10-01:2026-10-28", "2026-10-29:2026-11-11", "lead", http=fake)
    assert [a["ad_id"] for a in out["ads"]] == ["1"]
    assert out["ads"][0]["recent"] == {"impressions": 1000, "clicks": 80, "conversions": 7, "spend": 12.5}
    with pytest.raises(mc.MktError, match="before the recent"):
        meta.fetch("v25.0", "123", "2026-10-01:2026-10-30", "2026-10-29:2026-11-11", "lead", http=fake)


def test_fetch_google_ads(monkeypatch):
    monkeypatch.setenv("GOOGLE_ADS_DEVELOPER_TOKEN", "dev")
    monkeypatch.setenv("GOOGLE_ACCESS_TOKEN", "tok")
    seen = []

    def fake(method, url, headers=None, body=None, **kw):
        seen.append((headers, body))
        row = {
            "adGroupAd": {"ad": {"id": "9", "name": "A"}, "status": "ENABLED"},
            "metrics": {"impressions": "100", "clicks": "10", "conversions": 2.6, "costMicros": "1500000"},
        }
        if "pageToken" not in body:
            return {"results": [row], "nextPageToken": "p2"}
        return {"results": [row]}

    out = gads.fetch("v22", "123-456-7890", "2026-10-01:2026-10-28", "2026-10-29:2026-11-11", http=fake)
    ad = out["ads"][0]
    assert ad["recent"] == {"impressions": 200, "clicks": 20, "conversions": 5, "spend": 3.0}
    assert seen[0][0]["developer-token"] == "dev" and seen[0][0]["Authorization"] == "Bearer tok"
    monkeypatch.delenv("GOOGLE_ADS_DEVELOPER_TOKEN")  # a network secret adds the header instead
    gads.fetch("v22", "1234567890", "2026-10-01:2026-10-28", "2026-10-29:2026-11-11", http=fake)
    assert "developer-token" not in seen[-1][0] and seen[-1][0]["Authorization"] == "Bearer tok"
    monkeypatch.delenv("GOOGLE_ACCESS_TOKEN")
    with pytest.raises(mc.MktError, match="OAuth credentials"):
        gads.fetch("v22", "1234567890", "2026-10-01:2026-10-28", "2026-10-29:2026-11-11", http=fake)


def test_set_meta_ad_status(product, data_repo, monkeypatch):
    monkeypatch.delenv("META_ACCESS_TOKEN", raising=False)
    calls = []
    monkeypatch.setenv("META_ACCESS_TOKEN", "tok")
    done = status.apply(
        data_repo,
        "demo",
        "v25.0",
        ["111"],
        ["222"],
        "swap A for B",
        http=lambda m, u, params=None, headers=None, **k: calls.append((m, u, params, headers))
        or ({"success": True} if m == "POST" else {"effective_status": "ADSET_PAUSED" if u.endswith("/222") else params and "PAUSED"}),
    )
    assert done == [{"ad_id": "111", "status": "PAUSED", "effective_status": "PAUSED"}, {"ad_id": "222", "status": "ACTIVE", "effective_status": "ADSET_PAUSED"}]
    assert calls[1][2] == {"fields": "status,effective_status"}
    assert calls[0] == ("POST", "https://graph.facebook.com/v25.0/111", {"status": "PAUSED"}, {"Authorization": "Bearer tok"})
    with pytest.raises(mc.MktError, match="did not confirm"):
        status.apply(data_repo, "demo", "v25.0", ["111"], [], "ok", http=lambda *a, **k: {"success": False})
    h = mc.read_history(product, "mkt-04-ad-rotation")
    assert h[-1]["approved"] == "swap A for B"
    for args in [(["1"], ["1"], "ok"), ([], [], "ok"), (["1"], [], " ")]:
        with pytest.raises(mc.MktError):
            status.apply(data_repo, "demo", "v25.0", *args, http=lambda *a, **k: None)
    with pytest.raises(mc.MktError):
        status._ids("1,abc")


def test_set_meta_ad_status_records_partial(product, data_repo):
    def fail_second(m, u, params=None, **k):
        if u.endswith("/222"):
            raise mc.MktError("boom")
        return {"success": True} if m == "POST" else {"effective_status": "PAUSED"}

    with pytest.raises(mc.MktError):
        status.apply(data_repo, "demo", "v25.0", ["111", "222"], [], "ok", http=fail_second)
    assert mc.read_history(product, "mkt-04-ad-rotation")[-1]["changes"] == [{"ad_id": "111", "status": "PAUSED", "effective_status": "PAUSED"}]


# --- mkt-05 ---


def test_post_rank(product, data_repo, tmp_path):
    posts = [
        {"post_id": "1", "metrics": {"views": 1000, "likes": 50, "saves": 30}, "tags": ["format:carousel"]},
        {"post_id": "2", "metrics": {"views": 1000, "likes": 10}, "tags": ["format:video"]},
        {"post_id": "3", "followers": 500, "metrics": {"likes": 25}, "tags": ["format:carousel"]},
        {"post_id": "4", "metrics": {"views": 5}},
    ]
    r = rank.run(data_repo, "demo", [write(tmp_path / "p.json", posts)], "genre", 10)
    # per-view and per-follower rates are ranked apart
    assert [(p["post_id"], p["rate_basis"]) for p in r["posts"]] == [("3", "followers"), ("1", "views"), ("2", "views")]
    assert r["skipped_low_views"] == 1
    views_tags = [t for t in r["tags"] if t["rate_basis"] == "views"]
    assert views_tags[0]["tag"] == "format:carousel" and views_tags[0]["posts"] == 1
    with pytest.raises(mc.MktError):
        rank.score([{"post_id": "x", "metrics": {"views": -1}}])


def test_fetch_youtube(monkeypatch):
    monkeypatch.setenv("YOUTUBE_API_KEY", "k")
    cid = "UC" + "a" * 22

    def fake(method, url, params=None, headers=None, **kw):
        assert headers == {"x-goog-api-key": "k"} and "key" not in params
        if url.endswith("/channels"):
            return {
                "items": [
                    {
                        "id": cid,
                        "contentDetails": {"relatedPlaylists": {"uploads": "UU1"}},
                        "statistics": {"subscriberCount": "1000"},
                        "snippet": {"title": "Ch"},
                    }
                ]
            }
        if url.endswith("/playlistItems"):
            return {"items": [{"contentDetails": {"videoId": "v1"}}, {"contentDetails": {"videoId": "v2"}}]}
        return {
            "items": [
                {
                    "id": v,
                    "snippet": {"title": v, "publishedAt": "2026-11-01T00:00:00Z"},
                    "statistics": {"viewCount": "100", "likeCount": "5"},
                }
                for v in params["id"].split(",")
            ]
        }

    posts = yt.fetch([cid], 30, http=fake)
    assert [p["post_id"] for p in posts] == ["v1", "v2"] and posts[0]["followers"] == 1000 and posts[0]["metrics"]["views"] == 100
    with pytest.raises(mc.MktError):
        yt.fetch(["bad"], 30, http=fake)


def test_fetch_instagram(monkeypatch):
    monkeypatch.setenv("IG_ACCESS_TOKEN", "t")

    def fake(method, url, params=None, **kw):
        if url.endswith("/media"):
            return {
                "data": [
                    {
                        "id": "m1",
                        "caption": "hi",
                        "media_type": "CAROUSEL_ALBUM",
                        "permalink": "p",
                        "timestamp": "2026-11-01T00:00:00+0000",
                        "like_count": 3,
                        "comments_count": 1,
                    }
                ]
            }
        return {
            "data": [
                {"name": "views", "values": [{"value": 200}]},
                {"name": "saved", "total_value": {"value": 9}},
                {"name": "shares", "values": [{"value": 2}]},
            ]
        }

    posts = ig.fetch("v25.0", "1784", 10, ["views", "saved", "shares"], http=fake)
    assert posts[0]["metrics"] == {"likes": 3, "comments": 1, "views": 200, "saves": 9, "shares": 2}
    seen = []

    def spy(method, url, params=None, headers=None, **kw):
        seen.append((url, params, headers))
        return fake(method, url, params)

    ig.fetch("v25.0", "1784", 10, ["views"], http=spy)
    assert all(h == {"Authorization": "Bearer t"} and "access_token" not in p for _, p, h in seen)
    seen.clear()
    ig.fetch("v25.0", "1784", 10, ["views"], host="graph.instagram.com", http=spy)
    assert all(h == {} and p["access_token"] == "t" for _, p, h in seen)
    monkeypatch.delenv("IG_ACCESS_TOKEN")
    monkeypatch.delenv("META_ACCESS_TOKEN", raising=False)
    seen.clear()
    ig.fetch("v25.0", "1784", 10, ["views"], http=spy)  # network secret mode: no credential sent from here
    assert all(h == {} and "access_token" not in p for _, p, h in seen)
    with pytest.raises(mc.MktError, match="IG_ACCESS_TOKEN"):
        ig.fetch("v25.0", "1784", 10, ["views"], host="graph.instagram.com", http=spy)
    assert posts[0]["tags"] == ["format:carousel_album"]
    with pytest.raises(mc.MktError):
        ig.fetch("v25.0", "1784", 10, ["views"], host="evil.example.com", http=fake)
