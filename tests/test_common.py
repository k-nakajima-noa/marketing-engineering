import json

import pytest

import mkt_common as mc
from conftest import ROOT, FakeWeb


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
    mc.save_run(product, "mkt-99-test", "n", {"v": 1}, date="2026-01-01")
    mc.save_run(product, "mkt-99-test", "n", {"v": 2}, date="2026-01-08")
    assert mc.previous_run(product, "mkt-99-test", "n", before_date="2026-01-08") == {"v": 1}
    assert mc.previous_run(product, "mkt-99-test", "n", before_date="2026-01-09") == {"v": 2}
    assert mc.previous_run(product, "mkt-99-test", "n", before_date="2026-01-01") is None


def test_save_run_rejects_bad_date(product):
    with pytest.raises(mc.MktError):
        mc.save_run(product, "s", "n", {}, date="../x")


def test_history(product):
    mc.append_history(product, "mkt-99-test", {"decision": "a"})
    mc.append_history(product, "mkt-99-test", {"decision": "b"})
    h = mc.read_history(product, "mkt-99-test")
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
    assert mc.refund(product, "svc", cost, "unused", amount=25.0) == pytest.approx(25.0)
    assert mc.load_budget(product)["active_grant"]["spent"] == pytest.approx(50.0)
    with pytest.raises(mc.MktError, match="reservation"):
        mc.refund(product, "svc", 25.0, "a plain number is not a reservation")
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


def test_expired_grant_can_be_replaced(product, monkeypatch):
    mc.grant_budget(product, "a", 100, 150.0, "fx", expires_at=mc.today_str())
    monkeypatch.setattr(mc, "today_str", lambda: "2999-01-01")
    mc.grant_budget(product, "b", 100, 150.0, "fx")
    b = mc.load_budget(product)
    assert b["active_grant"]["request"] == "b"
    assert [e["type"] for e in b["ledger"]] == ["grant", "close", "grant"]  # the expired one is closed first


def test_grant_rejects_bad_values(product):
    for args in [(0, 150.0, "fx"), (100, 0, "fx"), (100, 150.0, "")]:
        with pytest.raises(mc.MktError):
            mc.grant_budget(product, "a", *args)
    with pytest.raises(mc.MktError):
        mc.grant_budget(product, "a", 100, 150.0, "fx", expires_at="tomorrow")


def test_expired_grant_blocks(product, monkeypatch):
    mc.grant_budget(product, "a", 100, 150.0, "fx", expires_at=mc.today_str())
    monkeypatch.setattr(mc, "today_str", lambda: "2999-01-01")
    with pytest.raises(mc.BudgetExceeded, match="expired"):
        mc.charge(product, "svc", 1, 0.001, "src")


def test_grant_refuses_past_expiry_and_non_finite(product):
    with pytest.raises(mc.MktError, match="past"):
        mc.grant_budget(product, "a", 100, 150.0, "fx", expires_at="2000-01-01")
    for limit, rate in ((float("nan"), 150.0), (float("inf"), 150.0), (100, float("nan"))):
        with pytest.raises(mc.MktError):
            mc.grant_budget(product, "a", limit, rate, "fx")


def test_charge_refuses_non_finite_and_broken_grant(product):
    mc.grant_budget(product, "a", 10, 1.0, "fx")
    for units, price in ((float("nan"), 0.01), (1, float("nan")), (float("inf"), 0.01)):
        with pytest.raises(mc.MktError):
            mc.charge(product, "svc", units, price, "src")
    b = mc.load_budget(product)
    b["active_grant"]["limit"] = float("nan")
    mc.write_json(product / "budget.json", b)
    with pytest.raises(mc.BudgetExceeded, match="broken"):
        mc.charge(product, "svc", 1, 0.01, "src")


def test_refund_ignores_another_grant(product):
    mc.grant_budget(product, "a", 10, 1.0, "fx")
    r = mc.charge(product, "svc", 1, 1.0, "src")
    mc.close_budget(product)
    mc.grant_budget(product, "b", 10, 1.0, "fx")
    assert mc.refund(product, "svc", r, "from the old grant") == 0.0
    assert mc.load_budget(product)["active_grant"]["spent"] == 0.0


def test_budget_lock_and_ids(product):
    (product / "budget.lock").write_text("held")
    with pytest.raises(mc.BudgetExceeded, match="Another run"), mc._budget_lock(product, wait_seconds=0.01):
        pass
    (product / "budget.lock").unlink()
    assert len({mc._new_id() for _ in range(50)}) == 50


def test_settle_returns_or_records_overrun(product):
    mc.grant_budget(product, "a", 10, 2.0, "fx")
    r = mc.charge(product, "svc", 1, 1.0, "src")  # 2.0 reserved
    assert mc.settle(product, "svc", r, 0.5, "cheap") == 0.0
    assert mc.load_budget(product)["active_grant"]["spent"] == pytest.approx(0.5)
    r = mc.charge(product, "svc", 1, 1.0, "src")
    assert mc.settle(product, "svc", r, 3.0, "dear") == pytest.approx(1.0)
    b = mc.load_budget(product)
    assert b["active_grant"]["spent"] == pytest.approx(3.5) and b["ledger"][-1]["type"] == "overrun"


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
    sender = {"outreach_sender": {"name": "", "organization": "", "contact": "", "optout_text": ""}}
    assert mc.missing_config(sender, ["outreach_sender"]) == ["outreach_sender"]  # the default is unset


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


def _funnel_resp(rows, breakdown=None):
    dims = [{"name": "funnelStepName"}] + ([{"name": breakdown}] if breakdown else [])
    return {"funnelTable": {"dimensionHeaders": dims, "metricHeaders": [{"name": "activeUsers"}, {"name": "funnelStepCompletionRate"}],
                            "rows": [{"dimensionValues": [{"value": v} for v in dv], "metricValues": [{"value": str(n)}, {"value": "0.1"}]} for dv, n in rows]}}


def test_ga4_funnel(no_google_env):
    seen = {}
    resp = _funnel_resp(
        [(["1. visit", "RESERVED_TOTAL"], 150), (["2. signup", "RESERVED_TOTAL"], 7), (["1. visit", "Organic"], 100),
         (["2. signup", "Organic"], 7), (["1. visit", "Paid"], 50)],
        "sessionDefaultChannelGroup",
    )

    def fake_http(method, url, headers=None, body=None, **kw):
        seen.update(url=url, body=body)
        return resp

    out = mc.ga4_funnel("1", "2026-01-01", "2026-01-31", {"visit": "session_start", "signup": "sign_up"},
                        breakdown="sessionDefaultChannelGroup", http=fake_http)
    assert out == {"total": {"visit": 150, "signup": 7}, "by": {"Organic": {"visit": 100, "signup": 7}, "Paid": {"visit": 50, "signup": 0}}, "truncated": False}
    assert seen["url"].endswith("/v1alpha/properties/1:runFunnelReport")
    assert seen["body"]["funnel"]["isOpenFunnel"] is False
    assert [s["filterExpression"]["funnelEventFilter"]["eventName"] for s in seen["body"]["funnel"]["steps"]] == ["session_start", "sign_up"]
    mc.ga4_funnel("1", "2026-01-01", "2026-01-31", {"visit": "session_start", "signup": "sign_up"}, landing_page="/lp", http=fake_http)
    first = seen["body"]["funnel"]["steps"][0]["filterExpression"]["andGroup"]["expressions"]
    assert first[1]["funnelFieldFilter"] == {"fieldName": "landingPage", "stringFilter": {"matchType": "EXACT", "value": "/lp"}}
    for bad in ({"funnelTable": {}}, {}, {"funnelTable": {"dimensionHeaders": [{"name": "funnelStepName"}], "metricHeaders": [{"name": "activeUsers"}],
                                                          "rows": [{"dimensionValues": [{"value": "9. x"}], "metricValues": [{"value": "1"}]}]}}):
        with pytest.raises(mc.MktError):
            mc.ga4_funnel("1", "2026-01-01", "2026-01-31", {"visit": "session_start", "signup": "sign_up"}, http=lambda *a, bad=bad, **k: bad)
    with pytest.raises(mc.MktError):
        mc.ga4_funnel("abc", "2026-01-01", "2026-01-31", {"visit": "session_start"}, http=fake_http)
    with pytest.raises(mc.MktError):
        mc.ga4_funnel("1", "2026-01-01", "2026-01-31", {}, http=fake_http)


def test_x_search_charges_and_refunds(product):
    mc.grant_budget(product, "X", 1000, 150.0, "fx")
    pages = iter(
        [
            {"data": [{"id": str(i), "text": "t"} for i in range(100)], "meta": {"next_token": "t"}},
            {"data": [{"id": "x", "text": "t"}] * 5, "meta": {}},
        ]
    )
    posts, stopped = mc.x_recent_search(product, "q", 150, 0.005, "src", http=lambda *a, **k: next(pages))
    assert len(posts) == 105 and stopped is None
    assert mc.load_budget(product)["active_grant"]["spent"] == pytest.approx(105 * 0.005 * 150)


def test_x_search_keeps_paid_pages_and_charges_lost_ones(product):
    mc.grant_budget(product, "X", 1000, 1.0, "fx")
    calls = iter([{"data": [{"id": str(i), "text": "t"} for i in range(100)], "meta": {"next_token": "t"}}])

    def http(*a, **k):
        try:
            return next(calls)
        except StopIteration:
            raise mc.OutcomeUnknown("timed out after sending") from None

    posts, stopped = mc.x_recent_search(product, "q", 200, 0.01, "src", http=http)
    assert len(posts) == 100 and "timed out" in stopped
    assert mc.load_budget(product)["active_grant"]["spent"] == pytest.approx(200 * 0.01)  # the lost page stays charged
    mc.close_budget(product)
    mc.grant_budget(product, "X", 1000, 1.0, "fx")

    def refused(*a, **k):
        raise mc.HttpStatusError("bad query", 400)

    with pytest.raises(mc.MktError, match="bad query"):
        mc.x_recent_search(product, "q", 50, 0.01, "src", http=refused)
    assert mc.load_budget(product)["active_grant"]["spent"] == pytest.approx(0.0)
    with pytest.raises(mc.MktError, match="unexpected shape"):
        mc.x_recent_search(product, "q", 50, 0.01, "src", http=lambda *a, **k: {"data": [{"no": "id"}]})
    assert mc.load_budget(product)["active_grant"]["spent"] == pytest.approx(50 * 0.01)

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

    monkeypatch.setattr(mc._API_OPENER, "open", boom)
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
        mc.resolve_input(None, product, "mkt-99-test", "n")
    mc.save_run(product, "mkt-99-test", "n", [1], date="2026-01-01")
    mc.save_run(product, "mkt-99-test", "n", [2], date="2026-01-08")
    mc.save_run(product, "mkt-99-test", "other", [9], date="2026-01-08")
    assert mc.resolve_input(None, product, "mkt-99-test", "n")[1] == [2]
    assert mc.resolve_input("latest:other", product, "mkt-99-test", "n")[1] == [9]
    saved = product / "data" / "mkt-99-test" / "2026-01-01" / "n.json"
    assert mc.resolve_input(str(saved), product, "mkt-99-test", "n")[1] == [1]  # a saved file is unwrapped
    plain = tmp_path / "plain.json"
    plain.write_text('{"a": 1}')
    assert mc.resolve_input(plain, product, "mkt-99-test", "n")[1] == {"a": 1}
    with pytest.raises(mc.MktError, match="Not a saved run name"):
        mc.resolve_input("latest:../x", product, "mkt-99-test", "n")


def test_save_run_refuses_unsafe_names(product):
    for skill, name in (("../x", "n"), ("mkt-99-test", "../n"), ("mkt-99-test", "N!"), ("s", "n")):
        with pytest.raises(mc.MktError):
            mc.save_run(product, skill, name, [])
    with pytest.raises(mc.MktError):
        mc.append_history(product, "../x", {})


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
    (repo / "products" / "demo").mkdir(parents=True)
    (repo / "products" / "demo" / "note.json").write_text("{}")
    (repo / "scratch.txt").write_text("outside products/ is never committed")
    (repo / "products" / "demo" / "budget.lock").write_text("123")  # left by a killed run
    assert mc.save_data_repo(repo, "mkt-01 run") == "Committed and pushed"
    assert "budget.lock" not in git("ls-files", cwd=repo).stdout
    (repo / "products" / "demo" / "budget.lock").unlink()
    assert mc.save_data_repo(repo, "again") == "Nothing to commit and pushed"
    assert "scratch.txt" not in git("ls-files", cwd=repo).stdout
    assert "mkt-01 run" in git("log", "--oneline", "-1", cwd=remote).stdout  # it reached the remote
    with pytest.raises(mc.MktError, match="message"):
        mc.save_data_repo(repo, " ")
    (repo / "sub").mkdir()
    (repo / "sub" / "mkt-data.json").write_text((repo / "mkt-data.json").read_text())
    with pytest.raises(mc.MktError, match="top folder"):
        mc.save_data_repo(repo / "sub", "x")
    # credentials stop the commit; deleting a committed one is allowed
    (repo / "products" / "demo" / ".env").write_text("X=1")
    with pytest.raises(mc.MktError, match="credentials"):
        mc.save_data_repo(repo, "x")
    (repo / "products" / "demo" / ".env").unlink()
    (repo / "products" / "demo" / "notes.md").write_text("OPENAI_API_KEY=sk-abcdefghijklmnopqrstuvwxyz")
    with pytest.raises(mc.MktError, match="credential environment variable"):
        mc.save_data_repo(repo, "x")
    (repo / "products" / "demo" / "notes.md").write_text("Set OPENAI_API_KEY in the environment. A draft about API keys is fine.")
    (repo / "products" / "demo" / "tok.json").write_text('{"access_token": "abc"}')
    with pytest.raises(mc.MktError, match="credential keys"):
        mc.save_data_repo(repo, "x")
    (repo / "products" / "demo" / "tok.json").unlink()
    assert mc.save_data_repo(repo, "notes") == "Committed and pushed"
    git("rm", "-q", "--cached", "products/demo/notes.md", cwd=repo)
    (repo / "products" / "demo" / "notes.md").unlink()
    assert mc.save_data_repo(repo, "remove") == "Committed and pushed"


def test_save_data_repo_pushes_a_new_branch(tmp_path):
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
    assert mc.save_data_repo(repo, "first") == "Committed and pushed"  # no upstream yet: pushed with -u
    assert "first" in git("log", "--oneline", "-1", "--all", cwd=remote).stdout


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

    monkeypatch.setattr(mc._API_OPENER, "open", flaky)
    assert mc.http_json("GET", "https://api.example.com/x") == {"ok": True}
    assert _no_waiting == [5.0, 4.0]  # Retry-After honoured, then the second backoff step


def test_http_json_says_when_no_credential_was_sent(monkeypatch):
    def refused(req, timeout=None):
        raise _http_error(401)

    monkeypatch.setattr(mc._API_OPENER, "open", refused)
    with pytest.raises(mc.HttpStatusError, match="No credential was sent"):
        mc.http_json("GET", "https://api.example.com/x")
    with pytest.raises(mc.HttpStatusError) as e:
        mc.http_json("GET", "https://api.example.com/x", headers={"Authorization": "Bearer t"})
    assert "No credential" not in str(e.value)  # a credential was sent, so it was wrong, not missing


def test_http_json_does_not_repeat_unsafe_post(monkeypatch, _no_waiting):
    calls = []

    def fail(req, timeout=None):
        calls.append(1)
        raise _http_error(500)

    monkeypatch.setattr(mc._API_OPENER, "open", fail)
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

    monkeypatch.setattr(mc._API_OPENER, "open", limited)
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


# --- reading exports ---


def test_parse_number_separators_and_limits():
    assert mc.parse_number("1,234", "x") == 1234 and mc.parse_number("12,50", "x") == 12.5
    assert mc.parse_number("1.234,5", "x") == 1234.5 and mc.parse_number("１２３", "x") == 123
    assert mc.parse_number("1,234", "x", ",") == 1.234 and mc.parse_number("1.234", "x", ",") == 1234
    for bad in ("1,23,4", "nan", "inf", "1e3x", True, float("nan")):
        with pytest.raises(mc.MktError):
            mc.parse_number(bad, "x")


def test_parse_dates_strictly():
    assert mc.parse_date("2026-01-02T10:00:00Z", "d").isoformat() == "2026-01-02"
    for bad in ("2026-01-02xyz", "20260102", "2026-1-2", None):
        with pytest.raises(mc.MktError):
            mc.parse_date(bad, "d")
    assert mc.parse_export_date("2026/1/2 10:00", "d").isoformat() == "2026-01-02"
    assert mc.parse_export_date("Jan 2, 2026", "d", "%b %d, %Y").isoformat() == "2026-01-02"
    with pytest.raises(mc.MktError, match="date-format"):
        mc.parse_export_date("2 Jan 2026", "d")


def test_read_csv_rows_encodings_and_title_lines(tmp_path):
    p = tmp_path / "a.csv"
    p.write_bytes("Report\nID\tValue\n1\t２\n".encode("utf-16"))
    assert mc.read_csv_rows(p, header_has=["ID"]) == [{"ID": "1", "Value": "２"}]
    p.write_bytes("ID,名前\n1,あ\n".encode("cp932"))
    assert mc.read_csv_rows(p)[0]["名前"] == "あ"
    with pytest.raises(mc.MktError, match="No header line"):
        mc.read_csv_rows(p, header_has=["Missing"])


# --- web pages: public addresses, redirects, robots.txt ---


def test_check_public_host():
    for bad in ("http://localhost/x", "http://127.0.0.1/", "http://169.254.169.254/latest", "http://10.0.0.1/", "http://[::1]/", "http://a.localhost/"):
        with pytest.raises(mc.MktError, match="public"):
            mc.check_public_host(bad)
    mc.check_public_host("https://example.com/")  # not resolvable here: left to the proxy
    mc.check_public_host("https://93.184.216.34/")


def test_api_redirect_to_another_host_is_refused():
    import urllib.request

    h = mc._SameHostRedirect()
    req = urllib.request.Request("https://api.example.com/x", headers={"Authorization": "Bearer t"})
    with pytest.raises(mc.MktError, match="another host"):
        h.redirect_request(req, None, 302, "Found", {}, "https://evil.example/x")
    assert h.redirect_request(req, None, 302, "Found", {}, "https://api.example.com/y").full_url == "https://api.example.com/y"


def test_page_redirect_checks_address_and_robots(monkeypatch):
    import urllib.request

    h = mc._PageRedirect(check_robots=True)
    req = urllib.request.Request("https://a.example/x")
    with pytest.raises(mc.MktError, match="public"):
        h.redirect_request(req, None, 302, "Found", {}, "http://127.0.0.1/admin")
    monkeypatch.setattr(mc, "robots_allowed", lambda url, opener=None: False)
    with pytest.raises(mc.RobotsDisallowed):
        h.redirect_request(req, None, 302, "Found", {}, "https://b.example/x")


def test_robots_server_error_disallows_the_site():
    web = FakeWeb({"https://r.example/robots.txt": (503, "", "text/plain"), "https://r.example/p": (200, "<p>x</p>", "text/html")})
    with pytest.raises(mc.RobotsDisallowed, match="RFC 9309"):
        mc.fetch_page("https://r.example/p", web)


def test_url_status_reads_no_body():
    class NoRead:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, *a):
            raise AssertionError("the body was read")

        def geturl(self):
            return "https://s.example/p"

    def opener(req, timeout=None):
        if req.full_url.endswith("/robots.txt"):
            return FakeWeb({req.full_url: (404, "", "text/plain")})(req)
        return NoRead()

    assert mc.url_status("https://s.example/p", opener) == {"status": 200, "final_url": "https://s.example/p", "redirected": False}


def test_fetch_page_total_time_limit(monkeypatch):
    monkeypatch.setattr(mc, "PAGE_TOTAL_SECONDS", -1)  # any page now takes "too long"
    web = FakeWeb({"https://t.example/robots.txt": (404, "", "text/plain"), "https://t.example/p": (200, "x" * 200000, "text/html")})
    with pytest.raises(mc.MktError, match="longer than"):
        mc.fetch_page("https://t.example/p", web)


# --- Search Console: the last day with final data, no silent truncation ---


def test_gsc_last_data_date_and_truncation(no_google_env, monkeypatch):
    monkeypatch.setenv("GOOGLE_ACCESS_TOKEN", "t")
    rows = {"rows": [{"keys": ["2026-03-26"]}, {"keys": ["2026-03-28"]}]}
    assert mc.gsc_last_data_date("sc-domain:e.example", today="2026-03-31", http=lambda *a, **k: rows).isoformat() == "2026-03-28"
    with pytest.raises(mc.MktError, match="no data"):
        mc.gsc_last_data_date("sc-domain:e.example", today="2026-03-31", http=lambda *a, **k: {"rows": []})
    assert mc.range_ending(mc.parse_date("2026-03-28", "d"), 28) == "2026-03-01:2026-03-28"
    full = {"rows": [{"keys": [str(i)], "clicks": 1} for i in range(10)]}
    with pytest.raises(mc.MktError, match="more than 20 rows"):
        mc.gsc_query("sc-domain:e.example", "2026-01-01", "2026-01-31", ["query"], row_limit=10, max_rows=20, http=lambda *a, **k: full)


# --- statistics and text ---


def test_views_needed_and_holm():
    assert mc.views_needed(0.3, 0.2, 0.05) == 963  # the textbook value for 30% -> 36%, power 0.8
    assert mc.views_needed(0.3, 0.2, 0.05, tests=4) > 963
    for bad in ((0, 0.2, 0.05), (0.3, 0, 0.05), (0.9, 0.2, 0.05)):
        with pytest.raises(mc.MktError):
            mc.views_needed(*bad)
    assert mc.holm([0.01, None, 0.04, 0.03]) == [0.03, None, 0.06, 0.06]
    assert mc.mask_contacts("a@b.co 090-1234-5678") == "[email] [phone]"


# --- context.md, drafts and config history ---


def test_context_section_draft_and_config_history(product, tmp_path):
    left = mc.unfilled_sections((product / "context.md").read_text(encoding="utf-8"))
    title = left[0]
    still = mc.set_context_section(product, title, "Small clinics (the user's words)")
    assert title not in still and "Small clinics" in (product / "context.md").read_text(encoding="utf-8")
    with pytest.raises(mc.MktError, match="no section"):
        mc.set_context_section(product, "Nope", "x")
    with pytest.raises(mc.MktError, match="headings"):
        mc.set_context_section(product, title, "## another")
    src = tmp_path / "script.md"
    src.write_text("draft")
    rel = mc.save_draft_file(product, "mkt-05-social-content", src, date="2026-01-01")
    assert str(rel) == "drafts/mkt-05/2026-01-01/script.md"
    with pytest.raises(mc.MktError, match="already exists"):
        mc.save_draft_file(product, "mkt-05-social-content", src, date="2026-01-01")
    with pytest.raises(mc.MktError):
        mc.save_draft_file(product, "mkt-05-social-content", src, name="../x")
    mc.set_config(product, "language", "ja")
    mc.set_config(product, "language", "en")
    mc.set_config(product, "language", "")
    mc.set_config(product, "ad_accounts", {"meta": "123", "google_ads": "1234567890"})
    with pytest.raises(mc.MktError):
        mc.set_config(product, "ad_accounts", {"meta": "act_123"})
    h = [e for e in mc.read_history(product, "mkt-00-context") if e["type"] in ("config_update", "context_update")]
    assert [(e["type"], e.get("key") or e.get("section"), e.get("change")) for e in h] == [
        ("context_update", title, None), ("config_update", "language", "set"), ("config_update", "language", "changed"),
        ("config_update", "language", "cleared"), ("config_update", "ad_accounts", "set")]


def test_wordpress_site_check_and_probe_needs_config():
    with pytest.raises(mc.MktError, match="data-repo"):
        mc.probe("wordpress", wp_site="https://example.com", http=lambda *a, **k: {"id": 1})
    with pytest.raises(mc.MktError, match="subdomain"):
        mc.probe("wordpress", wp_site="https://evil.example", wp_config={"site_url": "https://example.com"}, http=lambda *a, **k: {"id": 1})
    assert mc.probe("wordpress", wp_site="https://www.example.com", wp_config={"site_url": "https://example.com"}, http=lambda *a, **k: {"id": 1}) == "WordPress: signed in"


def test_latest_runs(product):
    mc.save_run(product, "mkt-01-competitor-watch", "changes", [], date="2026-01-01")
    mc.save_run(product, "mkt-01-competitor-watch", "changes", [], date="2026-01-08")
    mc.save_run(product, "mkt-12-ai-search-citations", "citations", {}, date="2026-01-05")
    rows = mc.latest_runs(product)
    assert [(r["skill"], r["name"], r["date"]) for r in rows] == [
        ("mkt-01-competitor-watch", "changes", "2026-01-08"), ("mkt-12-ai-search-citations", "citations", "2026-01-05")]
    assert len(mc.latest_runs(product, "mkt-12-ai-search-citations")) == 1


def test_skill_setup_table_is_consistent():
    """Every skill is listed; the config keys, services and tools it names exist."""
    skills = sorted(p.name for p in (ROOT / "skills").iterdir() if p.is_dir())
    assert sorted(mc.SKILL_SETUP) == skills
    for skill, caps in mc.SKILL_SETUP.items():
        for cap in caps:
            assert cap["what"] and cap["ja"], skill
            for key in cap.get("config", []):
                cur = mc.DEFAULT_CONFIG
                for part in key.split("."):
                    assert isinstance(cur, dict) and part in cur, f"{skill}: unknown config key {key}"
                    cur = cur[part]
            assert set(cap.get("services", [])) <= set(mc.CREDENTIALS), skill
            assert cap.get("hosts_from") in (None, "competitors", "site", "wordpress"), skill
            assert not cap.get("paid") or cap.get("services"), skill


def test_readme_network_table_matches_skill_setup():
    """The skills named for each host in the README's network table are the ones SKILL_SETUP gives."""
    import re

    by_host: dict[str, set[str]] = {}
    for skill, caps in mc.SKILL_SETUP.items():
        for cap in caps:
            for host in cap.get("hosts", []):
                by_host.setdefault(host, set()).add(skill[4:6])
    for readme in ("README.md", "README.ja.md"):
        text = (ROOT / readme).read_text(encoding="utf-8")
        section = re.split(r"^## (?:Network access|通信先)$", text, flags=re.M)[1].split("\n## ")[0]
        rows = [ln for ln in section.splitlines() if ln.startswith("| `")]
        assert len(rows) == 6, readme
        for row in rows:
            hosts_cell, skills_cell = row.strip("|").split("|")[:2]
            hosts = [h for h in re.findall(r"`([a-z0-9.-]+)`", hosts_cell) if h != "graph.instagram.com"]
            want = set().union(*(by_host[h] for h in hosts))
            assert set(re.findall(r"(?<!\d)\d{2}(?!\d)", skills_cell)) == want, (readme, row)


def test_setup_says_what_works_and_what_each_other_thing_needs(product, monkeypatch):
    status = mc.setup_status(product, "mkt-04-ad-rotation")
    text = mc.setup_text(status, "demo")
    assert status["first_use"] and "First use" in text
    works, needs = text.split("Works after a setting:")
    assert "Find tired ads from CSV exports" in works and "Fetch Meta ads numbers" in needs
    # the missing setting, the credential with where to put it, the least permission and the domain
    assert "ad_accounts.meta" in needs and "network secret (graph.facebook.com, header Authorization, prefix Bearer)" in needs
    assert "ads_read (read-only)" in needs and "domains to allow: graph.facebook.com" in needs
    assert "Never ask for a key in chat" in text
    # once the setting and the credential are there, it moves to what works now; the value is never printed
    mc.set_config(product, "ad_accounts", {"meta": "123"})
    monkeypatch.setenv("META_ACCESS_TOKEN", "secret-value-123")
    text = mc.setup_text(mc.setup_status(product, "mkt-04-ad-rotation"), "demo")
    assert "Fetch Meta ads numbers" in text.split("Works after a setting:")[0] and "secret-value-123" not in text
    # domains of pages to read come from the product's own settings
    mc.set_config(product, "competitors", [{"name": "Acme", "urls": {"pricing": "https://acme.example/pricing"}}])
    text = mc.setup_text(mc.setup_status(product, "mkt-01-competitor-watch"), "demo")
    assert "acme.example" in text and "Paid, only when the user asks" in text
    # after a first run it says to tell only what the request needs
    mc.append_history(product, "mkt-01-competitor-watch", {"type": "analysis"})
    assert "Used before" in mc.setup_text(mc.setup_status(product, "mkt-01-competitor-watch"), "demo")
    with pytest.raises(mc.MktError, match="Unknown skill"):
        mc.setup_status(product, "mkt-99")
