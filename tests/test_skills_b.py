"""Tests for mkt-06 to mkt-15."""

import json

import pytest

import mkt_common as mc
from conftest import load_script, write

listen = load_script("mkt-06-social-listening", "cluster_mentions")
gscf = load_script("mkt-07-seo-articles", "gsc_fetch")
kplan = load_script("mkt-07-seo-articles", "keyword_plan")
wp = load_script("mkt-07-seo-articles", "wp_draft")
gen = load_script("mkt-08-programmatic-seo", "generate_pages")
theme = load_script("mkt-08-programmatic-seo", "theme_performance")
drop = load_script("mkt-09-rank-recovery", "rank_drop")
recov = load_script("mkt-09-rank-recovery", "recovery")
vmat = load_script("mkt-10-ugc-variants", "variant_matrix")
vcmp = load_script("mkt-10-ugc-variants", "compare_variants")
media = load_script("mkt-11-earned-media", "media_tracker")
cite = load_script("mkt-12-ai-search-citations", "citation_stats")
ask = load_script("mkt-12-ai-search-citations", "ask_engines")
lpf = load_script("mkt-13-cvr-improvement", "lp_funnel")
chg = load_script("mkt-13-cvr-improvement", "compare_change")
out = load_script("mkt-14-outreach", "outreach")
life = load_script("mkt-15-lifecycle", "lifecycle")
supp = load_script("mkt-15-lifecycle", "support_themes")


@pytest.fixture(autouse=True)
def no_tokens(monkeypatch):
    for k in ("GOOGLE_ACCESS_TOKEN", "GOOGLE_REFRESH_TOKEN", "WP_USER", "WP_APP_PASSWORD", "OPENAI_API_KEY", "PERPLEXITY_API_KEY"):
        monkeypatch.delenv(k, raising=False)


def set_config(product, **kw):
    cfg = mc.load_config(product)
    cfg.update(kw)
    mc.write_json(product / "config.json", cfg)


# --- mkt-06 ---


def test_cluster_mentions_trend(product, data_repo, tmp_path, monkeypatch):
    first = [{"text": "料金が高すぎる", "source": "x", "author": "@someone"}, {"text": "料金が高すぎる"}, {"text": "設定が難しい"}]
    monkeypatch.setattr(mc, "today_str", lambda: "2026-01-01")
    r1 = listen.run(data_repo, "demo", [write(tmp_path / "a.json", first)], 0.35)
    assert r1["duplicates_removed"] == 1 and all(g["trend"] == "first_run" for g in r1["groups"])
    saved = mc.load_run(mc.list_runs(product, "mkt-06-social-listening", "clusters")[0])
    assert "author" not in str(saved)
    second = [{"text": "料金が高すぎる", "source": "x"}, {"text": "料金が高すぎて無理"}, {"text": "解約方法が分からない"}]
    monkeypatch.setattr(mc, "today_str", lambda: "2026-01-08")
    r2 = listen.run(data_repo, "demo", [write(tmp_path / "b.json", second)], 0.35)
    trends = {g["representative"]: g["trend"] for g in r2["groups"]}
    assert trends["料金が高すぎる"] == "growing" and trends["解約方法が分からない"] == "new"


# --- mkt-07 ---


def test_gsc_fetch(product, data_repo):
    set_config(product, gsc_property="sc-domain:example.com")
    data = gscf.fetch(data_repo, "demo", "2026-01-01:2026-01-31", ["query", "page"], http=lambda *a, **k: {"rows": [{"keys": ["q", "/p"], "clicks": 1, "impressions": 2, "ctr": 0.5, "position": 3}]})
    assert data["rows"][0]["query"] == "q" and data["period"] == "2026-01-01..2026-01-31"
    with pytest.raises(mc.MktError, match="Unknown dimensions"):
        gscf.fetch(data_repo, "demo", "2026-01-01:2026-01-31", ["bogus"], http=lambda *a, **k: {})


def test_keyword_plan(product, data_repo, tmp_path):
    gsc = {"dimensions": ["query", "page"], "rows": [
        {"query": "crm 比較", "page": "/a", "clicks": 3, "impressions": 80, "position": 8},
        {"query": "crm 比較", "page": "/b", "clicks": 1, "impressions": 40, "position": 11},
        {"query": "top", "page": "/c", "clicks": 50, "impressions": 500, "position": 2},
        {"query": "rare", "page": "/d", "clicks": 0, "impressions": 3, "position": 9},
    ], "query_rows": [  # one search showing both /a and /b counts once here
        {"query": "crm 比較", "clicks": 4, "impressions": 90, "position": 9.0},
        {"query": "top", "clicks": 50, "impressions": 500, "position": 2},
        {"query": "rare", "clicks": 0, "impressions": 3, "position": 9},
    ]}
    serp = [
        {"keyword": "crm 比較", "results": [{"url": u, "headings": ["料金", "機能"]} for u in ("u1", "u2", "u3", "u4")]},
        {"keyword": "crm おすすめ", "results": [{"url": u, "headings": ["料金"]} for u in ("u1", "u2", "u3", "u9")]},
        {"keyword": "other", "results": [{"url": "z"}]},
    ]
    r = kplan.run(data_repo, "demo", write(tmp_path / "g.json", gsc), write(tmp_path / "s.json", serp), 50, 3)
    assert [o["query"] for o in r["opportunities"]] == ["crm 比較"]
    assert r["opportunities"][0]["cannibalised"] and r["opportunities"][0]["avg_position"] == 9.0
    assert r["opportunities"][0]["impressions"] == 90  # not 80 + 40
    with pytest.raises(mc.MktError, match="query-only rows"):
        kplan.run(data_repo, "demo", write(tmp_path / "g2.json", {"dimensions": ["query", "page"], "rows": gsc["rows"]}), None, 50, 3)
    g = r["intent_groups"][0]
    assert sorted(g["keywords"]) == ["crm おすすめ", "crm 比較"]
    assert g["common_headings"][0] == {"heading": "料金", "pages": 8}
    with pytest.raises(mc.MktError):
        kplan.run(data_repo, "demo", None, None, 50, 3)


def test_wp_draft(product, data_repo, monkeypatch):
    monkeypatch.setenv("WP_USER", "u")
    monkeypatch.setenv("WP_APP_PASSWORD", "p")
    calls = []

    current = {"status": "publish", "content": {"raw": "<p>old</p>"}}

    def fake(method, url, headers=None, body=None, params=None, **kw):
        calls.append((method, url, headers, body))
        if method == "GET":
            return current
        return {"id": 5, "status": body.get("status") or current["status"], "link": "https://example.com/?p=5"}

    with pytest.raises(mc.MktError, match="site_url"):
        wp.save_draft(data_repo, "demo", "https://example.com", "T", "<p>x</p>", None, None, None, http=fake)
    assert calls == []
    cfg_path = product / "config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["site_url"] = "https://example.com/"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    for other in ("https://evil.example.net", "https://example.com.evil.net", "https://notexample.com"):
        with pytest.raises(mc.MktError, match="subdomain"):
            wp.save_draft(data_repo, "demo", other, "T", "<p>x</p>", None, None, None, http=fake)
    assert calls == []
    r = wp.save_draft(data_repo, "demo", "https://example.com", "T", "<p>x</p>", "my-post", None, None, http=fake)
    assert r["post_id"] == 5 and calls[0][3]["status"] == "draft" and calls[0][2]["Authorization"].startswith("Basic ")
    assert calls[0][1] == "https://example.com/wp-json/wp/v2/posts"
    calls.clear()
    proposal = wp.save_draft(data_repo, "demo", "https://example.com", "T", "<p>new</p>", None, None, 7, skill="mkt-09-rank-recovery", http=fake)
    assert [c[0] for c in calls] == ["GET"]  # a published post is never written to
    assert proposal["proposal"].startswith("drafts/mkt-09/") and "+<p>new</p>" in (product / proposal["diff"]).read_text()
    assert mc.read_history(product, "mkt-09-rank-recovery")[-1]["type"] == "cms_rewrite_proposal"
    current = {"status": "pending"}
    calls.clear()
    pend = wp.save_draft(data_repo, "demo", "https://example.com", "T", "x", None, None, 7, http=fake)
    assert pend["post_status"] == "pending" and "status" not in calls[1][3]  # a post waiting for review stays pending
    current = {"status": "publish", "content": {"raw": "<p>old</p>"}}
    with pytest.raises(mc.MktError, match="https"):
        wp.save_draft(data_repo, "demo", "http://example.com", "T", "x", None, None, None, http=fake)
    with pytest.raises(mc.MktError, match="instead of draft"):
        wp.save_draft(data_repo, "demo", "https://example.com", "T", "x", None, None, None, http=lambda *a, **k: {"id": 1, "status": "publish"})
    calls.clear()
    wp.save_draft(data_repo, "demo", "https://blog.example.com", "T", "x", None, None, None, http=fake)
    cfg["cms_site_url"] = "https://cms.other.org"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    with pytest.raises(mc.MktError, match="cms_site_url"):
        wp.save_draft(data_repo, "demo", "https://example.com", "T", "x", None, None, None, http=fake)
    wp.save_draft(data_repo, "demo", "https://cms.other.org", "T", "x", None, None, None, http=fake)
    assert [c[1] for c in calls] == ["https://blog.example.com/wp-json/wp/v2/posts", "https://cms.other.org/wp-json/wp/v2/posts"]


# --- mkt-08 ---


def test_generate_pages(product, data_repo, tmp_path):
    tpl = write(tmp_path / "t.html", "<h1>CRM for {industry}</h1><p>{intro}</p><ul>{tools_html}</ul>")
    rows = [
        {"slug": "dentists", "theme": "industry", "industry": "Dentists <&>", "intro": "Long specific text " * 5, "tools_html": "<li>A</li>"},
        {"slug": "lawyers", "theme": "industry", "industry": "Lawyers", "intro": "x", "tools_html": "<li>B</li>"},
        {"slug": "tokyo", "theme": "city", "industry": "Tokyo", "intro": "y", "tools_html": "<li>C</li>"},
    ]
    r = gen.run(data_repo, "demo", write(tmp_path / "r.json", rows), tpl, "industry", None)
    assert [p["slug"] for p in r["pages"]] == ["dentists", "lawyers"]
    html = (product / "drafts" / "mkt-08").glob("*/pages/dentists.html").__next__().read_text()
    assert "Dentists &lt;&amp;&gt;" in html and "<li>A</li>" in html
    shares = {p["slug"]: p["data_share"] for p in r["pages"]}
    assert shares["dentists"] > shares["lawyers"]
    for bad in ([{"slug": "Bad", "theme": "t"}], [{"slug": "a", "theme": "t", "industry": "x", "intro": "y"}]):
        with pytest.raises(mc.MktError):
            gen.render(bad, "{industry}{intro}{tools_html}", None, None)
    with pytest.raises(mc.MktError, match="Unsupported"):
        gen.render(rows, "{industry.__class__}", None, None)


def test_theme_performance(product, data_repo, tmp_path):
    pages = [{"url": "https://e.com/a", "theme": "industry"}, {"url": "https://e.com/b", "theme": "industry"}, {"url": "https://e.com/c", "theme": "city"}]
    gsc = {"period": "2026-01-01..2026-01-28", "dimensions": ["page"], "rows": [{"page": "https://e.com/a", "impressions": 100, "clicks": 5}]}
    r = theme.run(data_repo, "demo", write(tmp_path / "p.json", pages), write(tmp_path / "g.json", gsc), None)
    ind = next(t for t in r["themes"] if t["theme"] == "industry")
    assert ind["pages"] == 2 and ind["share_with_impressions"] == 0.5 and ind["impressions_per_page"] == 50
    with pytest.raises(mc.MktError, match="exactly one of --pages or --base-url"):
        theme.run(data_repo, "demo", None, write(tmp_path / "g2.json", gsc), None)
    with pytest.raises(mc.MktError, match="gsc_property"):  # no --gsc: the default is to fetch
        theme.run(data_repo, "demo", write(tmp_path / "p2.json", pages), None, None)


# --- mkt-09 ---


def _gsc(period, rows):
    return {"period": period, "dimensions": ["query", "page"], "rows": [dict(zip(("query", "page", "clicks", "impressions", "position"), r)) for r in rows]}


def test_rank_drop(product, data_repo, tmp_path):
    prev = _gsc("2026-01-01..2026-01-28", [("a", "/x", 56, 1000, 3.0), ("b", "/x", 28, 500, 5.0), ("c", "/y", 28, 300, 4.0)])
    cur = _gsc("2026-01-29..2026-02-25", [("a", "/x", 28, 900, 6.0), ("b", "/x", 30, 500, 4.0)])
    r = drop.run(data_repo, "demo", None, None, write(tmp_path / "p.json", prev), write(tmp_path / "c.json", cur), 1)
    assert [(d["query"], d["page"]) for d in r["drops"]] == [("a", "/x"), ("c", "/y")]
    assert r["drops"][0]["clicks_per_day_lost"] == 1.0
    assert r["pages"][0] == {"page": "/x", "clicks_per_day_lost": 1.0, "queries": ["a"]}
    with pytest.raises(mc.MktError):
        drop.run(data_repo, "demo", "2026-01-01:2026-01-31", None, None, None, 1)


def test_recovery(product, data_repo):
    set_config(product, gsc_property="sc-domain:e.com")
    recov.record(data_repo, "demo", "https://e.com/x", ["a"], "2026-01-10", "updated prices")
    recov.record(data_repo, "demo", "https://e.com/y", ["b"], "2026-02-20", "new")
    asked = []

    def fake(method, url, headers=None, body=None, **kw):
        if body["dimensions"] == ["date"]:
            return {"rows": [{"keys": ["2026-02-18"]}, {"keys": ["2026-02-19"]}]}  # final data ends three days ago
        assert body["dimensionFilterGroups"][0]["filters"][0]["expression"] == "https://e.com/x"
        asked.append(body["startDate"])
        if body["startDate"] < "2025-06-01":  # a year earlier: clicks doubled over the same dates (seasonal)
            clicks = 7 if body["startDate"] < "2025-01-11" else 14
            return {"rows": [{"keys": ["a", "https://e.com/x"], "clicks": clicks, "impressions": 100, "position": 8}]}
        if body["startDate"] < "2026-01-10":
            return {"rows": [{"keys": ["a", "https://e.com/x"], "clicks": 7, "impressions": 100, "position": 8}]}
        return {"rows": [{"keys": ["a", "https://e.com/x"], "clicks": 14, "impressions": 120, "position": 4}]}

    r = recov.check(data_repo, "demo", 7, today="2026-02-22", http=fake)
    q = r["checked"][0]["queries"][0]
    assert q["before"]["clicks_per_day"] == 1.0 and q["expected_clicks_per_day"] == 2.0 and q["seasonality_used"]
    assert q["recovered"] is False  # the rise matches last year's seasonal rise
    assert r["waiting"][0]["page"] == "https://e.com/y" and r["waiting"][0]["data_until"] == "2026-02-19"
    assert sorted(asked) == ["2025-01-04", "2025-01-12", "2026-01-03", "2026-01-11"]
    with pytest.raises(mc.MktError):
        recov.record(data_repo, "demo", "/relative", ["a"], "2026-01-10", "")


# --- mkt-10 ---


def test_variant_matrix(product, data_repo, tmp_path):
    base = {"base_id": "v1", "rights": {"basis": "own", "evidence": "contract.pdf"}, "elements": {"hook": "h", "voice": "A"}, "alternatives": {"hook": ["h2", "h3"]},
            "original_results": {"views": 10000, "retained": 3000, "signups": 100}, "min_lift": 0.2}
    r = vmat.run(data_repo, "demo", write(tmp_path / "a.json", base))
    assert [v["variant_id"] for v in r["variants"]] == ["v1.hook1", "v1.hook2"]
    # sign-ups at 1% need the most views: two-sided test, power 0.8, alpha 0.05 over 4 decisions
    assert r["views_needed"] == r["views_needed_by_rate"]["signups"] == mc.views_needed(0.01, 0.2, 0.05, 0.8, 4)
    for bad in ({"min_lift": 0}, {"original_results": {"views": 10}}, {"original_results": {"views": 100, "retained": 0, "signups": 1}}):
        with pytest.raises(mc.MktError):
            vmat.plan({**base, **bad})
    with pytest.raises(mc.MktError, match="consent"):
        vmat.plan({**base, "alternatives": {"voice": ["B"]}})
    assert vmat.plan({**base, "rights": {**base["rights"], "synthetic_media_consent": True}, "alternatives": {"voice": ["B"]}})["variants"]
    with pytest.raises(mc.MktError, match="rights"):
        vmat.plan({**base, "rights": {"basis": "found online"}})
    with pytest.raises(mc.MktError, match="same as the original"):
        vmat.plan({**base, "alternatives": {"hook": ["h"]}})


def test_compare_variants(product, data_repo, tmp_path):
    data = {
        "base": {"id": "b", "views": 10000, "retained": 3000, "signups": 100},
        "variants": [
            {"id": "good", "views": 10000, "retained": 3600, "signups": 105},
            {"id": "bad", "views": 10000, "retained": 2400, "signups": 95},
            {"id": "tiny", "views": 10, "retained": 3, "signups": 0},
        ],
    }
    with pytest.raises(mc.MktError, match="No saved 'plan'"):
        vcmp.run(data_repo, "demo", write(tmp_path / "v.json", data), 0.05)
    mc.save_run(product, vcmp.SKILL, "plan", {"variants": [], "views_needed": 5000})
    r = vcmp.run(data_repo, "demo", write(tmp_path / "v.json", data), 0.05)
    v = {x["id"]: x["rates"] for x in r["variants"]}
    assert v["good"]["retained"]["verdict"] == "better" and v["good"]["signups"]["verdict"] == "no clear difference"
    assert v["bad"]["retained"]["verdict"] == "worse"
    assert v["tiny"]["signups"]["verdict"] == "waiting for views (10 of 5000)"  # judged only at the planned size
    assert vcmp.compare(data)["variants"][2]["rates"]["signups"]["verdict"] == "not enough data"
    assert mc.holm([0.01, None, 0.04, 0.03]) == [0.03, None, 0.06, 0.06]


# --- mkt-11 ---


def test_media_tracker(product):
    targets = [{"outlet": "Blog", "url": "https://b.com/best", "type": "comparison_article", "deadline": "2999-01-01"},
               {"outlet": "Old", "url": "https://o.com/req", "type": "press_request", "deadline": "2000-01-01"}]
    assert media.add(product, targets) == {"added": 2, "skipped_duplicates": 0}
    assert media.add(product, targets[:1]) == {"added": 0, "skipped_duplicates": 1}
    media.pitch(product, "https://b.com/best", "send the comparison request")
    with pytest.raises(mc.MktError, match="already contacted"):
        media.pitch(product, "https://b.com/best", "again")
    with pytest.raises(mc.MktError, match="deadline"):
        media.pitch(product, "https://o.com/req", "ok")
    media.update(product, "https://b.com/best", "listed", "added to the table")
    assert media.report(product)["counts"] == {"listed": 1, "found": 1}
    with pytest.raises(mc.MktError):
        media.add(product, [{"outlet": "x", "url": "ftp://x", "type": "other"}])


# --- mkt-12 ---


def test_citation_stats(product, data_repo, tmp_path, monkeypatch):
    set_config(product, display_name="Demo", brand_terms=["Demo", "デモ"], site_url="https://www.demo.app",
               competitors=[{"name": "Rival", "urls": {"top": "https://rival.com"}}])
    answers = [
        {"engine": "openai", "model": "m", "question": "best crm?", "run": 1, "answer_text": "Try ＤＥＭＯ or Rival", "cited_urls": ["https://blog.demo.app/x", "https://review.com/r"]},
        {"engine": "openai", "model": "m", "question": "best crm?", "run": 2, "answer_text": "Rival is good; democracy matters", "cited_urls": []},
        {"engine": "openai", "model": "m", "question": "best crm?", "run": 2, "answer_text": "duplicate of run 2", "cited_urls": []},
        {"engine": "assistant_web_search", "question": "cheap crm?", "answer_text": "デモアプリが安い", "cited_urls": ["https://rival.com/pricing"]},
    ]
    monkeypatch.setattr(mc, "today_str", lambda: "2026-01-01")
    r = cite.run(data_repo, "demo", [str(write(tmp_path / "a.json", answers))])
    e = r["engines"]["openai"]
    assert e["answers"] == 2  # the same engine, model, question and run counted once
    assert e["entities"]["Demo"] == {"mention_rate": 0.5, "citation_rate": 0.5}  # "Demo" is not found inside "democracy"
    assert r["engines"]["assistant_web_search"]["entities"]["Demo"]["mention_rate"] == 1.0  # Japanese terms match inside words
    assert r["engines"]["assistant_web_search"]["kind"].startswith("assistant")
    many = [{"engine": "openai", "model": "m", "question": f"q{i}", "run": 1, "answer_text": "Demo" if i < 2 else "none", "cited_urls": []} for i in range(40)]
    r1 = cite.run(data_repo, "demo", [str(write(tmp_path / "m1.json", many))])
    for a in many:
        a["answer_text"] = "Demo"
    monkeypatch.setattr(mc, "today_str", lambda: "2026-01-08")
    r2 = cite.run(data_repo, "demo", [str(write(tmp_path / "m2.json", {"data": many}))])
    ch = r2["engines"]["openai"]["changes"]["mentioned"]
    assert ch["before"] == 0.05 and ch["now"] == 1.0 and ch["clear"] is True
    assert r1["engines"]["openai"]["changes"] == {} or "mentioned" in r1["engines"]["openai"]["changes"]


def _openai_answer(text="ans", urls=("https://a.com", "https://a.com"), inp=1000, out=100, searches=1):
    output = [{"type": "web_search_call"}] * searches + [
        {"type": "message", "content": [{"type": "output_text", "text": text, "annotations": [{"type": "url_citation", "url": u} for u in urls]}]}]
    return {"output": output, "usage": {"input_tokens": inp, "output_tokens": out}}


def test_ask_engines_budget_and_parsing(product, data_repo, monkeypatch):
    set_config(product, ai_search_questions=["q1", "q2", "q1"])
    prices = ask.prices(1.0, 4.0, 0.01)  # USD per million input / output tokens, per search
    with pytest.raises(mc.MktError, match="engine"):
        ask.run(data_repo, "demo", "bing", "m", prices, "src", 8000, 500, 1, None)
    est = ask.run(data_repo, "demo", "openai", "m", prices, "src", 8000, 500, 3, None, estimate=True)["estimate"]
    assert est["answers"] == 6 and est["usd_per_answer"] == pytest.approx(0.008 + 0.002 + 0.01)  # duplicate questions asked once
    r = ask.run(data_repo, "demo", "openai", "m", prices, "src", 8000, 500, 1, None, http=lambda *a, **k: {})
    assert r["answers"] == [] and r["stopped"]  # no grant -> nothing is called
    mc.grant_budget(product, "ask openai", 0.1 * 150, 150.0, "fx")
    seen = []

    def fake(method, url, headers=None, body=None, **kw):
        seen.append(body)
        assert body["tools"] == [{"type": "web_search"}] and body["max_tool_calls"] == 1 and body["max_output_tokens"] == 500
        return _openai_answer()

    monkeypatch.setattr(mc, "today_str", lambda: "2026-01-01")
    r = ask.run(data_repo, "demo", "openai", "m", prices, "src", 8000, 500, 2, None, http=fake)
    assert len(r["answers"]) == 4 and r["answers"][0]["cited_urls"] == ["https://a.com"] and [a["run"] for a in r["answers"]] == [1, 2, 1, 2]
    actual = (1000 * 1.0 + 100 * 4.0) / 1e6 + 0.01  # 0.0114 USD each
    assert mc.load_budget(product)["active_grant"]["spent"] == pytest.approx(4 * actual * 150)
    # a second run the same day does not pay again for answers it already has
    seen.clear()
    ask.run(data_repo, "demo", "openai", "m", prices, "src", 8000, 500, 2, None, http=fake)
    assert seen == []
    # an answer that cost more than was reserved stops the run and is recorded
    mc.close_budget(product)
    mc.grant_budget(product, "ask openai", 10, 150.0, "fx")
    monkeypatch.setattr(mc, "today_str", lambda: "2026-01-02")
    r = ask.run(data_repo, "demo", "openai", "m", prices, "src", 10, 64, 1, None, http=lambda *a, **k: _openai_answer(inp=50000))
    assert len(r["answers"]) == 1 and "more than was reserved" in r["stopped"]
    assert mc.load_budget(product)["ledger"][-1]["type"] == "overrun"


def test_ask_engines_failures(product, data_repo, monkeypatch):
    set_config(product, ai_search_questions=["q1", "q2"])
    prices = ask.prices(1.0, 4.0, 0.01)
    mc.grant_budget(product, "ask", 100, 150.0, "fx")
    seen = {}

    def agent(method, url, **k):
        seen.update(url=url, body=k["body"])
        return {"status": "completed", "output": [
            {"type": "search_results", "results": [{"id": 1, "url": "https://a.com"}, {"id": 2, "url": "https://b.com"}, {"id": 3, "url": "https://c.com"}]},
            {"type": "message", "content": [{"type": "output_text", "text": "x [1][3]"}]}],
            "usage": {"input_tokens": 5, "output_tokens": 7, "tool_calls_details": {"search_web": {"invocation": 1}},
                      "cost": {"currency": "USD", "total_cost": 0.004, "tool_calls_cost": 0.0025}}}

    p = ask.ask_perplexity("q", "perplexity/sonar", 100, agent)
    # the Agent API, the model named directly, the web search tool and at most one tool call
    assert seen["url"] == "https://api.perplexity.ai/v1/agent"
    assert seen["body"] == {"model": "perplexity/sonar", "input": "q", "tools": [{"type": "web_search"}], "max_tool_calls": 1, "max_output_tokens": 100}
    assert p["cited_urls"] == ["https://a.com", "https://c.com"]  # only the results the answer marks as [n]
    assert p["usage"] == {"input_tokens": 5, "output_tokens": 7, "searches": 1, "reported_usd": 0.004}
    assert ask.actual_usd(prices, p["usage"]) == 0.004  # the cost the API reports is the one settled
    with pytest.raises(ask.ShapeError, match="did not finish"):
        ask.ask_perplexity("q", "perplexity/sonar", 100, lambda *a, **k: {"status": "failed", "output": [], "usage": {}})
    with pytest.raises(ask.ShapeError, match="unexpected shape"):
        ask.ask_perplexity("q", "perplexity/sonar", 100, lambda *a, **k: {"choices": []})  # the old Sonar shape
    unmarked = ask.ask_perplexity("q", "perplexity/sonar", 100, lambda *a, **k: {"status": "incomplete", "output": [
        {"type": "search_results", "results": [{"id": 1, "url": "https://a.com"}]}, {"type": "message", "content": [{"type": "output_text", "text": "x"}]}],
        "usage": {"input_tokens": 5, "output_tokens": 7}})
    assert unmarked["cited_urls"] == ["https://a.com"] and "reported_usd" not in unmarked["usage"]

    def refused(*a, **k):
        raise mc.HttpStatusError("bad request", 400)

    r = ask.run(data_repo, "demo", "perplexity", "perplexity/sonar", prices, "src", 100, 100, 1, None, http=refused)
    assert r["answers"] == [] and mc.load_budget(product)["active_grant"]["spent"] == pytest.approx(0)  # refused: returned
    monkeypatch.setattr(mc, "today_str", lambda: "2026-01-03")

    def lost(*a, **k):
        raise mc.OutcomeUnknown("timed out")

    r = ask.run(data_repo, "demo", "perplexity", "perplexity/sonar", prices, "src", 100, 100, 1, None, http=lost)
    reserved = ask.bound_usd(prices, 100, 100) * 150
    assert "stays charged" in r["stopped"] and len(r["skipped"]) == 2  # the first stays charged, the second is not asked
    assert mc.load_budget(product)["active_grant"]["spent"] == pytest.approx(reserved)
    with pytest.raises(mc.MktError):
        ask.ask_openai("q", "m", 100, lambda *a, **k: {"output": []})  # no usage: unexpected shape


# --- mkt-13 ---


def test_lp_funnel(product, data_repo, tmp_path):
    set_config(product, funnel_stages=["visit", "signup", "first_use"])
    pages = {"period": "p", "pages": {"/a": {"visit": 1000, "signup": 50, "first_use": 10}, "/b": {"visit": 500, "signup": 100, "first_use": 90}, "/c": {"visit": 20, "signup": 1}}}
    r = lpf.run(data_repo, "demo", None, write(tmp_path / "p.json", pages), 100)
    assert [p["page"] for p in r["pages"]] == ["/a", "/b"] and r["pages"][0]["worst_step"] == "visit->signup"
    assert r["too_little_data"] == [{"page": "/c", "visits": 20}]
    with pytest.raises(mc.MktError, match="not both"):
        lpf.run(data_repo, "demo", "2026-01-01:2026-01-31", "x", 100)


def test_compare_change(product, data_repo, tmp_path):
    base = {"control": {"visitors": 4000, "conversions": 120}, "treatment": {"visitors": 4000, "conversions": 170}}
    r = chg.run(data_repo, "demo", write(tmp_path / "a.json", {"design": "before_after", **base}), "lp-headline", 0.05)
    assert r["verdict"] == "better" and r["caveat"]
    r = chg.compare({"design": "ab", "control": {"visitors": 4000, "conversions": 170}, "treatment": {"visitors": 4000, "conversions": 120}}, 0.05)
    assert r["verdict"] == "worse" and not r["caveat"]
    assert chg.compare({"design": "ab", "control": {"visitors": 10, "conversions": 1}, "treatment": {"visitors": 10, "conversions": 2}}, 0.05)["verdict"].startswith("not enough")
    with pytest.raises(mc.MktError):
        chg.run(data_repo, "demo", write(tmp_path / "b.json", {"design": "ab", **base}), "Bad Name", 0.05)


# --- mkt-14 ---


def test_outreach_safeguards(product, monkeypatch):
    set_config(product, outreach_sender={"name": "N", "organization": "DemoCo", "contact": "c", "optout_text": "Reply STOP to opt out."})
    leads = [
        {"company": "A", "url": "https://a.com", "signal": "alt to X", "signal_url": "https://s/1", "channel": "contact_form", "contact": "https://a.com/contact"},
        {"company": "B", "url": "https://www.b.com", "signal": "alt to X", "signal_url": "https://s/2", "channel": "published_email", "contact": "sales@b.com"},
        {"company": "A again", "url": "https://www.a.com/about", "signal": "x", "signal_url": "https://s/3", "channel": "other", "contact": "c"},
    ]
    assert out.add(product, leads) == {"added": 2, "skipped_duplicates": 1, "leads": [{"id": "L0001", "company": "A"}, {"id": "L0002", "company": "B"}]}
    body_a = "Hello A team, saw your post about leaving X for invoicing. DemoCo automates invoices. Reply STOP to opt out."
    with pytest.raises(mc.MktError, match="opt-out"):
        out.draft(product, "L0001", "Hi", "no footer")
    out.draft(product, "L0001", "Hi", body_a)
    with pytest.raises(mc.MktError, match="similar"):
        out.draft(product, "L0002", "Hi", body_a.replace("A team", "B team"))
    with pytest.raises(mc.MktError, match="outreach_daily_limit"):
        out.sent(product, "L0001", "send it")
    set_config(product, outreach_daily_limit=1)
    out.sent(product, "L0001", "send it")
    with pytest.raises(mc.MktError, match="no approved draft"):
        out.sent(product, "L0001", "again")
    out.draft(product, "L0002", "Hi", "Dear B, your hiring post mentions manual reconciliation. DemoCo can help with that. Reply STOP to opt out.")
    with pytest.raises(mc.MktError, match="daily limit"):
        out.sent(product, "L0002", "ok")
    out.update(product, "L0001", "replied", "")
    out.update(product, "L0001", "meeting", "")
    rep = out.report(product)
    assert rep["by_signal"]["alt to X"] == {"sent": 1, "replied": 1, "meeting": 1, "won": 0}
    with pytest.raises(mc.MktError, match="contacted"):
        out.update(product, "L0002", "replied", "")


def test_outreach_similarity_includes_sent(product):
    set_config(product, outreach_sender={"name": "N", "organization": "Co", "contact": "c", "optout_text": "STOP"}, outreach_daily_limit=5)
    out.add(product, [
        {"company": "A", "url": "https://a.com", "signal": "s", "signal_url": "u", "channel": "other", "contact": "c"},
        {"company": "B", "url": "https://b.com", "signal": "s", "signal_url": "u", "channel": "other", "contact": "c"},
    ])
    body = "Hi, Co can help you with the problem in your post. Reply STOP."
    out.draft(product, "L0001", "s", body)
    out.sent(product, "L0001", "ok")
    out.update(product, "L0001", "replied", "")  # clears the draft, but the sent text stays
    with pytest.raises(mc.MktError, match="similar"):
        out.draft(product, "L0002", "s", body)


# --- mkt-15 ---


RULES = {
    "events": ["sign_up", "settings_completed", "first_project"],
    "rules": [
        {"id": "finish-setup", "after": "sign_up", "missing": ["settings_completed"], "wait_days": 2, "channel": "email", "message": "t1", "max_per_user": 1},
        {"id": "first-project", "after": "settings_completed", "missing": ["first_project"], "wait_days": 1, "channel": "in_app", "message": "t2", "max_per_user": 2},
    ],
}


def test_lifecycle(product, data_repo, tmp_path):
    events = [
        {"user": "u1", "event": "sign_up", "at": "2026-01-01T00:00:00Z"},
        {"user": "u2", "event": "sign_up", "at": "2026-01-01T00:00:00Z"},
        {"user": "u2", "event": "settings_completed", "at": "2026-01-02T00:00:00Z"},
        {"user": "u3", "event": "sign_up", "at": "2026-01-09T00:00:00Z"},
    ]
    r = life.run(data_repo, "demo", write(tmp_path / "r.json", RULES), write(tmp_path / "e.json", events), "2026-01-10")
    sizes = {s["rule"]: s for s in r["sizes"]}
    assert sizes["finish-setup"]["did_trigger"] == 2 and sizes["finish-setup"]["would_receive"] == 1
    assert sizes["first-project"]["would_receive"] == 1
    saved = mc.load_run(mc.list_runs(product, "mkt-15-lifecycle", "lifecycle")[-1])
    assert "u1" not in str(saved)


def test_lifecycle_rule_checks():
    import copy

    for mutate, msg in [
        (lambda s: s["rules"][0].update(after="nope"), "undeclared"),
        (lambda s: s["rules"][1].update(id="finish-setup"), "Duplicate"),
        (lambda s: s["rules"][0].update(channel="sms"), "channel"),
        (lambda s: s["rules"][0].update(max_per_user=0), "max_per_user"),
        (lambda s: s["rules"].append({**s["rules"][0], "id": "dup"}), "same reason"),
        (lambda s: s["rules"][0].update(missing=[]), "missing"),
    ]:
        spec = copy.deepcopy(RULES)
        mutate(spec)
        with pytest.raises(mc.MktError, match=msg):
            life.check_rules(spec)


def test_support_themes_masks(product, data_repo, tmp_path):
    msgs = [{"text": "設定画面でエラー mail me at a.b@example.com", "stage": "setup"}, {"text": "設定画面でエラーが出る 090-1234-5678"}, {"text": "請求書が届かない"}]
    r = supp.run(data_repo, "demo", write(tmp_path / "m.json", msgs), 0.3)
    assert r["groups"][0]["size"] == 2
    text = str(r)
    assert "example.com" not in text and "1234" not in text and "[email]" in text
