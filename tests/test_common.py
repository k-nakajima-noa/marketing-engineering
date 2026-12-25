import json

import pytest

import mkt_common as mc
from conftest import ROOT


# --- data repository ---


def test_init_data_repo_refuses_code_repo():
    with pytest.raises(mc.MktError, match="code repository"):
        mc.init_data_repo(ROOT)


def test_require_data_repo_refuses_code_repo():
    with pytest.raises(mc.MktError, match="code repository"):
        mc.require_data_repo(ROOT)


def test_require_data_repo_needs_marker(tmp_path):
    with pytest.raises(mc.MktError, match="mkt-data.json"):
        mc.require_data_repo(tmp_path)


def test_init_data_repo_twice(data_repo):
    with pytest.raises(mc.MktError, match="already exists"):
        mc.init_data_repo(data_repo)


def test_init_data_repo_bad_currency(tmp_path):
    with pytest.raises(mc.MktError, match="ISO"):
        mc.init_data_repo(tmp_path, None, "yen")


def test_timezone_from_marker(tmp_path):
    mc.init_data_repo(tmp_path, "Asia/Tokyo", "JPY")
    mc.require_data_repo(tmp_path)
    assert mc.now().utcoffset().total_seconds() == 9 * 3600


def test_unknown_timezone():
    with pytest.raises(mc.MktError, match="time zone"):
        mc.set_timezone("Mars/Base")


def test_slug_validation():
    assert mc.validate_slug("my-app1") == "my-app1"
    for bad in ["", "My", "-a", "a_b", "../x", "a" * 64]:
        with pytest.raises(mc.MktError):
            mc.validate_slug(bad)


def test_require_product_missing(data_repo):
    with pytest.raises(mc.MktError, match="mkt-00-context"):
        mc.require_product(data_repo, "demo")


def test_save_and_previous_run(product):
    mc.save_run(product, "s", "n", {"v": 1}, date="2026-01-01")
    mc.save_run(product, "s", "n", {"v": 2}, date="2026-01-08")
    assert mc.previous_run(product, "s", "n", before_date="2026-01-08") == {"v": 1}
    assert mc.previous_run(product, "s", "n", before_date="2026-01-09") == {"v": 2}
    assert mc.previous_run(product, "s", "n", before_date="2026-01-01") is None


def test_save_run_rejects_bad_date(product):
    with pytest.raises(mc.MktError):
        mc.save_run(product, "s", "n", {}, date="../x")


def test_history(product):
    mc.append_history(product, "s", {"decision": "a"})
    mc.append_history(product, "s", {"decision": "b"})
    h = mc.read_history(product, "s")
    assert [e["decision"] for e in h] == ["a", "b"]
    assert all("at" in e for e in h)


def test_parse_range():
    assert mc.parse_range("2026-01-01:2026-01-31") == ("2026-01-01", "2026-01-31")
    for bad in ["2026-01-31:2026-01-01", "2026-01-01", "x:y"]:
        with pytest.raises(mc.MktError):
            mc.parse_range(bad)


# --- spending cap ---


def test_default_budget_blocks_paid_call(product):
    with pytest.raises(mc.BudgetExceeded, match="limit 0"):
        mc.charge(product, "svc", 1, 0.01, "https://example.com/pricing")


def test_unknown_price_blocks(product):
    mc.grant_budget(product, "request", 100, 150.0, "fx")
    with pytest.raises(mc.UnknownPrice):
        mc.charge(product, "svc", 1, None, None)
    with pytest.raises(mc.UnknownPrice):
        mc.charge(product, "svc", 1, 0.01, "")


def test_grant_charge_refund_close(product):
    mc.grant_budget(product, "fetch competitor posts", 100, 150.0, "fx-source")
    cost = mc.charge(product, "svc", 100, 0.005, "src")  # 100 * 0.005 * 150 = 75
    assert cost == pytest.approx(75.0)
    with pytest.raises(mc.BudgetExceeded, match="remaining"):
        mc.charge(product, "svc", 100, 0.005, "src")
    mc.refund(product, "svc", 25.0, "unused")
    assert mc.load_budget(product)["active_grant"]["spent"] == pytest.approx(50.0)
    closed = mc.close_budget(product)
    assert closed["spent"] == pytest.approx(50.0)
    b = mc.load_budget(product)
    assert b["active_grant"] is None
    assert [e["type"] for e in b["ledger"]] == ["grant", "charge", "refund", "close"]
    with pytest.raises(mc.BudgetExceeded):
        mc.charge(product, "svc", 1, 0.005, "src")


def test_grant_cannot_replace_active(product):
    mc.grant_budget(product, "a", 100, 150.0, "fx")
    with pytest.raises(mc.MktError, match="already active"):
        mc.grant_budget(product, "b", 100, 150.0, "fx")


def test_expired_grant_can_be_replaced(product):
    mc.grant_budget(product, "a", 100, 150.0, "fx", expires_at="2000-01-01")
    mc.grant_budget(product, "b", 100, 150.0, "fx")
    assert mc.load_budget(product)["active_grant"]["request"] == "b"


def test_grant_rejects_bad_values(product):
    for args in [(0, 150.0, "fx"), (100, 0, "fx"), (100, 150.0, "")]:
        with pytest.raises(mc.MktError):
            mc.grant_budget(product, "a", *args)
    with pytest.raises(mc.MktError):
        mc.grant_budget(product, "a", 100, 150.0, "fx", expires_at="tomorrow")


def test_expired_grant_blocks(product):
    mc.grant_budget(product, "a", 100, 150.0, "fx", expires_at="2000-01-01")
    with pytest.raises(mc.BudgetExceeded, match="expired"):
        mc.charge(product, "svc", 1, 0.001, "src")


def test_tampered_default_blocks(product):
    p = product / "budget.json"
    data = json.loads(p.read_text())
    data["default_limit"] = 1000
    p.write_text(json.dumps(data))
    with pytest.raises(mc.BudgetExceeded):
        mc.charge(product, "svc", 1, 0.001, "src")


def test_budget_cli(product, data_repo, capsys):
    mc._main(["budget", "show", "--data-repo", str(data_repo), "--product", "demo"])
    assert "limit 0 JPY" in capsys.readouterr().out
    mc._main(
        [
            "budget",
            "grant",
            "--data-repo",
            str(data_repo),
            "--product",
            "demo",
            "--request",
            "r",
            "--limit",
            "500",
            "--fx-rate",
            "150",
            "--fx-source",
            "s",
        ]
    )
    assert "limit 500.00 JPY" in capsys.readouterr().out
    mc._main(["budget", "close", "--data-repo", str(data_repo), "--product", "demo"])
    assert "back to 0" in capsys.readouterr().out
    with pytest.raises(SystemExit) as e:
        mc._main(["budget", "grant", "--data-repo", str(data_repo), "--product", "demo"])
    assert e.value.code == 2


# --- statistics ---


def test_proportion_test_detects_drop():
    r = mc.proportion_test(20, 2000, 60, 2000, "less")
    assert r["valid"] and r["p_value"] < 0.001


def test_proportion_test_no_difference():
    r = mc.proportion_test(50, 1000, 50, 1000, "less")
    assert r["valid"] and r["p_value"] == pytest.approx(0.5)


def test_proportion_test_small_sample_invalid():
    r = mc.proportion_test(1, 10, 2, 10, "less")
    assert not r["valid"] and "expected" in r["reason"]
    assert not mc.proportion_test(0, 0, 2, 10, "less")["valid"]


def test_proportion_test_greater_and_min_n():
    r = mc.proportion_test(80, 1000, 50, 1000, "greater")
    assert r["valid"] and r["p_value"] < 0.01
    assert not mc.proportion_test(80, 1000, 50, 1000, "greater", min_n=5000)["valid"]


def test_proportion_test_bad_input():
    with pytest.raises(mc.MktError):
        mc.proportion_test(11, 10, 1, 10)
    with pytest.raises(ValueError):
        mc.proportion_test(1, 10, 1, 10, "two-sided")


# --- text ---


def test_similarity_and_cluster():
    texts = [
        "料金が高すぎて続けられない",
        "料金が高すぎて続けられないです",
        "設定方法がわからない",
        "ＵＲＬ https://a.example 料金が高すぎて続けられない",
    ]
    clusters = mc.cluster_texts(texts, threshold=0.5)
    assert clusters[0] == [0, 1, 3]
    assert [2] in clusters
    with pytest.raises(mc.MktError):
        mc.cluster_texts(texts, threshold=0)


def test_text_diff():
    assert mc.text_diff("a\nb\nc", "a\nc\nd") == {"added": ["d"], "removed": ["b"], "changed": True}
    assert mc.text_diff("a", "a")["changed"] is False


def test_page_sizes():
    assert mc.page_sizes(5, 10, 100) == [10]
    assert mc.page_sizes(105, 10, 100) == [100, 10]
    assert mc.page_sizes(250, 10, 100) == [100, 100, 50]


def test_unfilled_sections_and_missing_config():
    text = "# T\n\n## A\n<!-- hint -->\n(not filled in)\n\n## B\nanswer\n\n## C\n"
    assert mc.unfilled_sections(text) == ["A", "C"]
    cfg = {"a": "", "b": {"c": "x", "d": []}, "e": 1}
    assert mc.missing_config(cfg, ["a", "b.c", "b.d", "e", "zz"]) == ["a", "b.d", "zz"]


def test_check_cli_exit_codes(product, data_repo, capsys):
    with pytest.raises(SystemExit) as e:
        mc._main(["check", "--data-repo", str(data_repo), "--product", "demo", "--require", "gsc_property"])
    assert e.value.code == 1
    out = capsys.readouterr().out
    assert "gsc_property" in out and "Product overview" in out


def test_main_unknown_command(capsys):
    with pytest.raises(SystemExit) as e:
        mc._main(["nope"])
    assert e.value.code == 2


# --- APIs (network replaced) ---


@pytest.fixture
def no_google_env(monkeypatch):
    for k in ("GOOGLE_ACCESS_TOKEN", "GOOGLE_REFRESH_TOKEN", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"):
        monkeypatch.delenv(k, raising=False)


def test_gsc_query_paginates(no_google_env):
    calls = []

    def fake_http(method, url, headers=None, body=None, **kw):
        calls.append(body["startRow"])
        assert headers == {}
        if body["startRow"] == 0:
            return {"rows": [{"keys": ["q1", "/a"], "clicks": 1, "impressions": 10, "ctr": 0.1, "position": 3}] * 2}
        return {"rows": [{"keys": ["q2", "/b"], "clicks": 0, "impressions": 5, "ctr": 0, "position": 9}]}

    rows = mc.gsc_query("sc-domain:example.com", "2026-01-01", "2026-01-31", ["query", "page"], row_limit=2, http=fake_http)
    assert calls == [0, 2]
    assert len(rows) == 3 and rows[2] == {"query": "q2", "page": "/b", "clicks": 0, "impressions": 5, "ctr": 0, "position": 9}


def test_gsc_query_uses_token(monkeypatch):
    monkeypatch.setenv("GOOGLE_ACCESS_TOKEN", "tok")
    seen = {}

    def fake_http(method, url, headers=None, body=None, **kw):
        seen.update(headers)
        return {}

    def fake_url(method, url, headers=None, body=None, **kw):
        seen.update(headers)
        seen["url"] = url
        return {}

    mc.gsc_query("sc-domain:example.com", "2026-01-01", "2026-01-31", ["query"], http=fake_url)
    assert seen == {
        "Authorization": "Bearer tok",
        "url": "https://searchconsole.googleapis.com/webmasters/v3/sites/sc-domain%3Aexample.com/searchAnalytics/query",
    }


class _Resp:
    def __init__(self, data: bytes):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.data


def test_google_token_exchange_is_cached(no_google_env, monkeypatch):
    monkeypatch.setattr(mc, "_google_token_cache", {})
    monkeypatch.setenv("GOOGLE_REFRESH_TOKEN", "r")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "c")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "s")
    calls = []

    def opener(req, timeout=None):
        calls.append(req.full_url)
        assert b"client_secret=s" in req.data
        return _Resp(b'{"access_token": "a1", "expires_in": 3599}')

    assert mc.google_access_token(opener) == "a1"
    assert mc.google_access_token(opener) == "a1"
    assert calls == ["https://oauth2.googleapis.com/token"]


def test_google_token_partial_and_expired(no_google_env, monkeypatch):
    import io
    import urllib.error

    monkeypatch.setattr(mc, "_google_token_cache", {})
    monkeypatch.setenv("GOOGLE_REFRESH_TOKEN", "r")
    with pytest.raises(mc.MktError, match="all three"):
        mc.google_access_token()
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "c")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "client-secret-value")

    def expired(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(b'{"error": "invalid_grant"}'))

    with pytest.raises(mc.MktError, match="7 days") as e:
        mc.google_access_token(expired)
    assert "client-secret-value" not in str(e.value) and "invalid_grant" in str(e.value)


def test_credentials_overview_never_shows_values(monkeypatch, capsys):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-very-secret")
    mc._main(["credentials"])
    out = capsys.readouterr().out
    assert "OPENAI_API_KEY=set" in out and "sk-very-secret" not in out
    assert "api.openai.com, header Authorization, prefix Bearer" in out


def test_probe_uses_headers_and_reports(no_google_env, monkeypatch):
    monkeypatch.setenv("YOUTUBE_API_KEY", "k")
    monkeypatch.setenv("META_ACCESS_TOKEN", "m")
    monkeypatch.setenv("GOOGLE_ACCESS_TOKEN", "g")
    seen = []

    def fake(method, url, headers=None, params=None, **kw):
        seen.append((url, headers, params))
        if "youtube" in url:
            return {"items": [{}]}
        if "graph.facebook.com" in url:
            return {"id": "1"}
        if url.endswith("/metadata"):
            return {"metrics": [1, 2]}
        return {"siteEntry": [{}]}

    assert mc.probe("youtube", http=fake).startswith("YouTube")
    assert seen[-1][1] == {"x-goog-api-key": "k"} and "key" not in seen[-1][2]
    assert mc.probe("meta", http=fake) == "Meta: token accepted"
    assert seen[-1][1] == {"Authorization": "Bearer m"} and "access_token" not in seen[-1][2]
    assert mc.probe("google", ga4_property="123", http=fake) == "Search Console: 1 properties visible; GA4: 2 metrics available"
    assert all(h == {"Authorization": "Bearer g"} for u, h, _ in seen[-2:])
    for bad in ("x", "perplexity", "nope"):
        with pytest.raises(mc.MktError):
            mc.probe(bad, http=fake)
    with pytest.raises(mc.MktError, match="google-ads-version"):
        mc.probe("google-ads", http=fake)
    with pytest.raises(mc.MktError, match="wp-site"):
        mc.probe("wordpress", wp_site="http://insecure", http=fake)
    monkeypatch.delenv("GOOGLE_ACCESS_TOKEN")
    with pytest.raises(mc.MktError, match="not set"):
        mc.probe("google", http=fake)


def test_credentials_cli_probe_exit_code(no_google_env, monkeypatch, capsys):
    def fail(*a, **k):
        raise mc.MktError("api.openai.com returned an error (HTTP 401)")

    monkeypatch.setattr(mc, "http_json", fail)  # no network: the CLI must pass the module-level function
    with pytest.raises(SystemExit) as e:
        mc._main(["credentials", "--probe", "openai"])
    assert e.value.code == 1 and "FAIL openai" in capsys.readouterr().out


def test_gsc_query_rejects_bad_input():
    with pytest.raises(mc.MktError):
        mc.gsc_query("x", "2026-02-01", "2026-01-01", ["query"], http=lambda *a, **k: {})
    with pytest.raises(mc.MktError):
        mc.gsc_query("", "2026-01-01", "2026-01-02", ["query"], http=lambda *a, **k: {})


def test_ga4_run_report_parses(no_google_env):
    resp = {
        "dimensionHeaders": [{"name": "eventName"}],
        "metricHeaders": [{"name": "eventCount"}, {"name": "rate"}],
        "rows": [{"dimensionValues": [{"value": "sign_up"}], "metricValues": [{"value": "12"}, {"value": "0.5"}]}],
    }
    assert mc.ga4_run_report("123", {}, http=lambda *a, **k: resp) == [{"eventName": "sign_up", "eventCount": 12, "rate": 0.5}]
    with pytest.raises(mc.MktError):
        mc.ga4_run_report("abc", {}, http=lambda *a, **k: resp)


def test_ga4_stage_users(no_google_env):
    resp = {
        "dimensionHeaders": [{"name": "eventName"}, {"name": "sessionDefaultChannelGroup"}],
        "metricHeaders": [{"name": "totalUsers"}],
        "rows": [
            {"dimensionValues": [{"value": "session_start"}, {"value": "Organic"}], "metricValues": [{"value": "100"}]},
            {"dimensionValues": [{"value": "sign_up"}, {"value": "Organic"}], "metricValues": [{"value": "7"}]},
            {"dimensionValues": [{"value": "session_start"}, {"value": "Paid"}], "metricValues": [{"value": "50"}]},
        ],
    }
    seen = {}

    def fake_http(method, url, headers=None, body=None, **kw):
        seen["body"] = body
        return resp

    out = mc.ga4_stage_users(
        "1",
        "2026-01-01",
        "2026-01-31",
        {"visit": "session_start", "signup": "sign_up"},
        extra_dimension="sessionDefaultChannelGroup",
        http=fake_http,
    )
    assert out == {"Organic": {"visit": 100, "signup": 7}, "Paid": {"visit": 50, "signup": 0}}
    assert seen["body"]["dimensionFilter"]["filter"]["inListFilter"]["values"] == ["session_start", "sign_up"]
    with pytest.raises(mc.MktError):
        mc.ga4_stage_users("1", "2026-01-01", "2026-01-31", {}, http=fake_http)


def test_x_search_requires_grant(product):
    with pytest.raises(mc.BudgetExceeded):
        mc.x_recent_search(product, "q", 10, 0.005, "src", http=lambda *a, **k: {})


def test_x_search_charges_and_refunds(product):
    mc.grant_budget(product, "X", 1000, 150.0, "fx")
    pages = iter(
        [
            {"data": [{"id": str(i)} for i in range(100)], "meta": {"next_token": "t"}},
            {"data": [{"id": "x"}] * 5, "meta": {}},
        ]
    )
    posts = mc.x_recent_search(product, "q", 150, 0.005, "src", http=lambda *a, **k: next(pages))
    assert len(posts) == 105
    assert mc.load_budget(product)["active_grant"]["spent"] == pytest.approx(105 * 0.005 * 150)


def test_x_search_refunds_on_error(product):
    mc.grant_budget(product, "X", 1000, 150.0, "fx")

    def boom(*a, **k):
        raise mc.MktError("network")

    with pytest.raises(mc.MktError):
        mc.x_recent_search(product, "q", 50, 0.005, "src", http=boom)
    assert mc.load_budget(product)["active_grant"]["spent"] == pytest.approx(0)


def test_x_search_reserves_whole_pages(product):
    # 5 requested -> one page of 10 is billable, so 10 units must fit in the grant
    mc.grant_budget(product, "X", 5.0, 150.0, "fx")  # 5 posts cost 3.75, a page of 10 costs 7.5
    with pytest.raises(mc.BudgetExceeded):
        mc.x_recent_search(product, "q", 5, 0.005, "src", http=lambda *a, **k: {})


# --- broken state files ---


def test_broken_state_files_give_clear_errors(product):
    (product / "budget.json").write_text("{broken")
    with pytest.raises(mc.MktError, match="not valid JSON"):
        mc.load_budget(product)
    (product / "history").mkdir(exist_ok=True)
    (product / "history" / "s.jsonl").write_text('{"a": 1}\nnot json\n')
    with pytest.raises(mc.MktError, match="line 2"):
        mc.read_history(product, "s")


def test_http_json_wraps_os_errors(monkeypatch):
    def boom(*a, **k):
        raise TimeoutError("timed out")

    monkeypatch.setattr(mc.urllib.request, "urlopen", boom)
    with pytest.raises(mc.MktError, match="failed"):
        mc.http_json("GET", "https://example.com/x")


def test_next_page_url_stays_on_host():
    assert mc.next_page_url(None, "graph.facebook.com") is None
    assert mc.next_page_url("https://graph.facebook.com/v25.0/x?after=1", "graph.facebook.com") == "https://graph.facebook.com/v25.0/x?after=1"
    for bad in ("https://evil.example/x", "http://graph.facebook.com/x", "https://graph.facebook.com.evil.example/x"):
        with pytest.raises(mc.MktError, match="another host"):
            mc.next_page_url(bad, "graph.facebook.com")


# --- default periods ---


def test_periods():
    assert mc.trailing_range(28, 3, today="2026-03-31") == "2026-03-01:2026-03-28"
    assert mc.preceding_range("2026-03-01:2026-03-28") == "2026-02-01:2026-02-28"
    assert mc.preceding_range("2026-03-15:2026-03-28", 28) == "2026-02-15:2026-03-14"
    assert mc.shift_range("2026-03-01:2026-03-28", 364) == "2025-03-02:2025-03-29"
    assert mc.month_range(1, today="2026-03-10") == "2026-02-01:2026-02-28"
    assert mc.month_range(2, today="2026-01-05") == "2025-11-01:2025-11-30"
    assert mc.range_days("2026-01-01..2026-01-31") == 31
    for bad in (lambda: mc.trailing_range(0, 1), lambda: mc.trailing_range(1, -1), lambda: mc.month_range(0)):
        with pytest.raises(mc.MktError):
            bad()


# --- saved runs, history, config, git ---


def test_resolve_input(product, tmp_path):
    with pytest.raises(mc.MktError, match="No saved"):
        mc.resolve_input(None, product, "s", "n")
    mc.save_run(product, "s", "n", [1], date="2026-01-01")
    mc.save_run(product, "s", "n", [2], date="2026-01-08")
    mc.save_run(product, "s", "other", [9], date="2026-01-08")
    assert mc.resolve_input(None, product, "s", "n")[1] == [2]
    assert mc.resolve_input("latest:other", product, "s", "n")[1] == [9]
    saved = product / "data" / "s" / "2026-01-01" / "n.json"
    assert mc.resolve_input(str(saved), product, "s", "n")[1] == [1]  # a saved file is unwrapped
    plain = tmp_path / "plain.json"
    plain.write_text('{"a": 1}')
    assert mc.resolve_input(plain, product, "s", "n")[1] == {"a": 1}
    with pytest.raises(mc.MktError, match="Not a saved run name"):
        mc.resolve_input("latest:../x", product, "s", "n")


def test_record_cli(product, data_repo, tmp_path, capsys):
    entry = tmp_path / "e.json"
    entry.write_text(json.dumps({"changes": [{"page": "pricing"}], "proposals": ["update comparison table"]}))
    mc._main(["record", "--data-repo", str(data_repo), "--product", "demo", "--skill", "mkt-01-competitor-watch",
              "--type", "analysis", "--status", "pending_approval", "--entry-file", str(entry), "--field", "competitors=2"])
    h = mc.read_history(product, "mkt-01-competitor-watch")[-1]
    assert h["type"] == "analysis" and h["status"] == "pending_approval" and h["competitors"] == 2 and h["proposals"]
    base = {"--skill": "mkt-01-competitor-watch", "--type": "analysis", "--status": "recorded"}
    for override, extra in (({"--skill": "../x"}, []), ({"--type": "Bad Type"}, []), ({"--status": "done"}, []), ({}, ["--field", "at=now"]), ({}, ["--field", "novalue"])):
        opts = {**base, **override}
        args = ["record", "--data-repo", str(data_repo), "--product", "demo", *[x for kv in opts.items() for x in kv], "--field", "x=1", *extra]
        with pytest.raises(SystemExit) as e:
            mc._main(args)
        assert e.value.code == 2


def test_config_set_checks_values(product, data_repo, capsys):
    run = lambda *a: mc._main(["config", *a, "--data-repo", str(data_repo), "--product", "demo"])
    run("set", "--key", "site_url", "--value", "https://example.com")
    run("set", "--key", "competitors", "--json", '[{"name": "Acme", "urls": {"pricing": "https://acme.com/pricing"}}]')
    run("set", "--key", "outreach_daily_limit", "--json", "5")
    cfg = mc.load_config(product)
    assert cfg["site_url"] == "https://example.com" and cfg["competitors"][0]["name"] == "Acme" and cfg["outreach_daily_limit"] == 5
    for args in (
        ("set", "--key", "site_url", "--value", "example.com"),
        ("set", "--key", "competitors", "--json", '[{"name": "Acme", "urls": {"pricing": "acme.com"}}]'),
        ("set", "--key", "funnel_stages", "--json", '["visit"]'),
        ("set", "--key", "ga4_property_id", "--json", "123"),
        ("set", "--key", "outreach_daily_limit", "--json", "0"),
        ("set", "--key", "typo_key", "--value", "x"),
        ("set", "--key", "language"),
    ):
        with pytest.raises(SystemExit) as e:
            run(*args)
        assert e.value.code == 2
    run("unset", "--key", "outreach_daily_limit")
    assert mc.load_config(product)["outreach_daily_limit"] is None
    run("show")
    assert '"site_url": "https://example.com"' in capsys.readouterr().out


def test_save_data_repo(tmp_path):
    import subprocess

    git = lambda *a, cwd: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True)
    remote = tmp_path / "remote.git"
    git("init", "-q", "--bare", str(remote), cwd=tmp_path)
    repo = tmp_path / "data"
    repo.mkdir()
    git("init", "-q", cwd=repo)
    git("config", "user.email", "t@example.com", cwd=repo)
    git("config", "user.name", "t", cwd=repo)
    git("remote", "add", "origin", str(remote), cwd=repo)
    mc.init_data_repo(repo, None, "USD")
    git("add", "-A", cwd=repo)
    git("commit", "-qm", "init", cwd=repo)
    git("push", "-q", "-u", "origin", "HEAD", cwd=repo)
    (repo / "note.json").write_text("{}")
    assert mc.save_data_repo(repo, "mkt-01 run") == "Committed and pushed"
    assert mc.save_data_repo(repo, "again") == "Nothing to commit and pushed"
    assert "mkt-01 run" in git("log", "--oneline", "-1", cwd=remote).stdout  # it reached the remote
    with pytest.raises(mc.MktError, match="message"):
        mc.save_data_repo(repo, " ")
    (repo / "sub").mkdir()
    (repo / "sub" / "mkt-data.json").write_text((repo / "mkt-data.json").read_text())
    with pytest.raises(mc.MktError, match="top folder"):
        mc.save_data_repo(repo / "sub", "x")


# --- HTTP retries ---


def _http_error(code, retry_after=None):
    import email.message
    import io
    import urllib.error

    headers = email.message.Message()
    if retry_after:
        headers["Retry-After"] = retry_after
    return urllib.error.HTTPError("https://api.example.com/x", code, "err", headers, io.BytesIO(b'{"error": "x"}'))


def test_http_json_retries(monkeypatch, _no_waiting):
    calls = []

    def flaky(req, timeout=None):
        calls.append(req.get_method())
        if len(calls) == 1:
            raise _http_error(429, "5")
        if len(calls) == 2:
            raise _http_error(503)
        return _Resp(b'{"ok": true}')

    monkeypatch.setattr(mc.urllib.request, "urlopen", flaky)
    assert mc.http_json("GET", "https://api.example.com/x") == {"ok": True}
    assert _no_waiting == [5.0, 4.0]  # Retry-After honoured, then the second backoff step


def test_http_json_does_not_repeat_unsafe_post(monkeypatch, _no_waiting):
    calls = []

    def fail(req, timeout=None):
        calls.append(1)
        raise _http_error(500)

    monkeypatch.setattr(mc.urllib.request, "urlopen", fail)
    with pytest.raises(mc.MktError, match="HTTP 500"):
        mc.http_json("POST", "https://api.example.com/x", body={})
    assert calls == [1] and _no_waiting == []
    calls.clear()
    with pytest.raises(mc.MktError, match="HTTP 500"):
        mc.http_json("POST", "https://api.example.com/x", body={}, idempotent=True)
    assert len(calls) == 1 + mc.HTTP_RETRIES


def test_http_json_rate_limit_retried_even_for_post(monkeypatch, _no_waiting):
    calls = []

    def limited(req, timeout=None):
        calls.append(1)
        if len(calls) < 3:
            raise _http_error(429, "999")
        return _Resp(b"{}")

    monkeypatch.setattr(mc.urllib.request, "urlopen", limited)
    assert mc.http_json("POST", "https://api.example.com/x", body={}) == {}
    assert _no_waiting == [mc.HTTP_MAX_RETRY_AFTER] * 2


# --- web pages ---


def test_parse_page():
    html = """<html><head><title> Pricing | Acme </title><style>.x{}</style></head>
    <body><nav>Home</nav><h1>Plans</h1><p>Starter <b>10</b> USD</p><script>var a=1</script>
    <h2>Team &amp; more</h2><div>Business</div><h4>skip</h4></body></html>"""
    p = mc.parse_page(html)
    assert p["title"] == "Pricing | Acme"
    assert p["headings"] == ["H1 Plans", "H2 Team & more"]
    assert p["text"].splitlines() == ["Home", "Plans", "Starter 10 USD", "Team & more", "Business", "skip"]


def test_fetch_page_respects_robots_and_delay(_no_waiting):
    from conftest import FakeWeb

    web = FakeWeb({
        "https://a.example/robots.txt": (200, "User-agent: *\nDisallow: /private\n", "text/plain"),
        "https://a.example/pricing": (200, "<title>P</title><p>x</p>", "text/html; charset=utf-8"),
        "https://a.example/pdf": (200, b"%PDF", "application/pdf"),
    })
    assert mc.fetch_page("https://a.example/pricing", web)["status"] == 200
    with pytest.raises(mc.MktError, match="robots.txt"):
        mc.fetch_page("https://a.example/private/x", web)
    with pytest.raises(mc.MktError, match="not a web page"):
        mc.fetch_page("https://a.example/pdf", web)
    with pytest.raises(mc.MktError, match="HTTP 404"):
        mc.fetch_page("https://a.example/missing", web)
    assert web.requests.count("https://a.example/robots.txt") == 1  # robots.txt is read once per site
    assert _no_waiting and all(0 < w <= mc.PAGE_DELAY_SECONDS for w in _no_waiting)


def test_robots_missing_and_forbidden():
    from conftest import FakeWeb

    web = FakeWeb({"https://b.example/x": (200, "<p>ok</p>", "text/html"), "https://c.example/robots.txt": (403, "", "text/plain")})
    assert mc.robots_allowed("https://b.example/x", web)  # no robots.txt (404): allowed
    assert not mc.robots_allowed("https://c.example/x", web)  # 401/403: treated as disallow all
    with pytest.raises(mc.MktError, match="Could not reach"):
        mc.robots_allowed("https://d.example/x", FakeWeb({"https://d.example/robots.txt": (OSError("blocked"), "", "")}))


def test_url_status_and_normalize():
    from conftest import FakeWeb

    web = FakeWeb({
        "https://e.example/old": (200, "<p>x</p>", "text/html", "https://e.example/new"),
        "https://e.example/ok/": (200, "<p>x</p>", "text/html"),
    })
    assert mc.url_status("https://e.example/old", web) == {"status": 200, "final_url": "https://e.example/new", "redirected": True}
    assert mc.url_status("https://e.example/ok", web)["status"] == 404
    assert mc.url_status("https://e.example/ok/", web)["redirected"] is False
    assert mc.normalize_url("HTTPS://Example.COM/a/b/#top") == "https://example.com/a/b"
    assert mc.normalize_url("https://example.com") == "https://example.com/"
    assert mc.normalize_url("https://example.com/?q=1") == "https://example.com/?q=1"


# --- CSV ---


def test_csv_helpers(tmp_path):
    p = tmp_path / "sjis.csv"
    p.write_bytes("広告ID,表示回数\n1,\"1,234\"\n".encode("cp932"))
    rows = mc.read_csv_rows(p)
    assert rows == [{"広告ID": "1", "表示回数": "1,234"}]
    assert mc.parse_number(rows[0]["表示回数"], "x") == 1234
    assert mc.parse_number("¥1,200.5", "x") == 1200.5 and mc.parse_number("", "x") == 0 and mc.parse_number("12%", "x") == 12
    with pytest.raises(mc.MktError, match="not a number"):
        mc.parse_number("abc", "x")
    with pytest.raises(mc.MktError, match="Columns"):
        mc.csv_column(rows[0], "Clicks", "clicks")
    (tmp_path / "empty.csv").write_text("a,b\n")
    with pytest.raises(mc.MktError, match="no data rows"):
        mc.read_csv_rows(tmp_path / "empty.csv")
