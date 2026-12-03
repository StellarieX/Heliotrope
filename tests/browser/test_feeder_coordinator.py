"""Coordinator browser regressions against a local production Next.js build.

Build with NEXT_PUBLIC_SUPABASE_URL=http://127.0.0.1:54321 and a test publishable
key. Start Next.js, then run python -m pytest tests/browser -q. Playwright uses
its Chromium by default or HELIOTROPE_BROWSER_EXECUTABLE if provided.
"""

import hashlib
import json
import os
import re
import time
from urllib.parse import parse_qs, urlsplit

import pytest

from app.services import feeder_replay
from backend.tests.test_feeder_replay import _publish_india_fixture, client


playwright = pytest.importorskip("playwright.sync_api")
REPLAY = "**/api/v1/coordination/replay?**"
COORDINATOR = "/dashboard/coordinator"
CAMPUS_QUERY = {"scenario": ["campus-microgrid"], "source": ["audited"], "objective": ["cost"], "fairness": ["MAX"]}


@pytest.fixture
def browser_page(client):
    base_url = os.getenv("HELIOTROPE_TEST_URL", "http://127.0.0.1:3000")
    assert urlsplit(base_url).hostname in {"127.0.0.1", "localhost"}, "The test auth fixture is for loopback only"
    feeder_replay.fetch_audited_snapshot(feeder_replay.AUDITED_CSV)
    session = {
        "access_token": "browser-test-session", "refresh_token": "browser-test-session",
        "expires_at": int(time.time()) + 3600, "token_type": "bearer",
        "user": {"id": "browser-test-user", "aud": "authenticated", "app_metadata": {}, "user_metadata": {}},
    }

    def serve_replay(route):
        target = urlsplit(route.request.url)
        response = client.get(f"{target.path}?{target.query}")
        route.fulfill(status=response.status_code, json=response.json())

    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("HELIOTROPE_BROWSER_EXECUTABLE"))
        try:
            context = browser.new_context(base_url=base_url)
            context.set_default_timeout(15000)
            context.add_init_script(f"localStorage.setItem('sb-127-auth-token', {json.dumps(json.dumps(session))})")
            context.route(REPLAY, serve_replay)
            yield context.new_page()
        finally:
            browser.close()


def _source(page, name):
    return page.get_by_role("button", name=name, exact=True)


def _query(url):
    return parse_qs(urlsplit(url).query)


def _assert_campus(page, response):
    assert response.ok, response.text()
    assert _query(response.request.url) == {**CAMPUS_QUERY, "disruption": ["false"], "guarantee": ["false"]}
    assert _query(page.url) == CAMPUS_QUERY
    playwright.expect(page.get_by_role("combobox", name="Scenario")).to_have_value("campus-microgrid")
    playwright.expect(_source(page, "Audited Dec 1 actuals")).to_have_attribute("aria-pressed", "true")
    playwright.expect(_source(page, "Minimize MPERC ₹")).to_have_attribute("aria-pressed", "true")
    playwright.expect(page.get_by_role("heading", name="Campus dispatch")).to_be_visible()
    playwright.expect(page.get_by_role("region", name="Campus dispatch").get_by_role("table")).to_be_visible()
    playwright.expect(page.get_by_role("heading", name="Readiness-Carbon Pareto Frontier")).to_have_count(0)


def test_back_forward_reload_and_direct_url_restore_campus_replay(browser_page):
    page = browser_page
    page.goto(COORDINATOR)
    _source(page, "Audited Dec 1 actuals").click()
    _source(page, "Minimize MPERC ₹").click()
    with page.expect_response(REPLAY) as result:
        page.get_by_role("combobox", name="Scenario").select_option("campus-microgrid")
    _assert_campus(page, result.value)
    campus_url = page.url

    page.get_by_role("link", name="Household dashboard").click()
    playwright.expect(page).to_have_url(re.compile(r"/dashboard$"))
    with page.expect_response(REPLAY) as result:
        page.go_back()
    _assert_campus(page, result.value)

    page.go_forward()
    playwright.expect(page).to_have_url(re.compile(r"/dashboard$"))
    with page.expect_response(REPLAY) as result:
        page.go_back()
    _assert_campus(page, result.value)

    with page.expect_response(REPLAY) as result:
        page.reload()
    _assert_campus(page, result.value)

    direct = page.context.new_page()
    with direct.expect_response(REPLAY) as result:
        direct.goto(campus_url)
    _assert_campus(direct, result.value)


def test_verified_india_snapshot_renders_provenance(browser_page, monkeypatch):
    page = browser_page
    _publish_india_fixture(monkeypatch)
    with page.expect_response(REPLAY) as result:
        page.goto(f"{COORDINATOR}?source=india")
    assert result.value.ok, result.value.text()
    carbon = result.value.json()["carbon"]
    assert carbon["zone"] == "IN-WE"
    assert carbon["sha256"] == hashlib.sha256(feeder_replay.INDIA_CSV.read_bytes()).hexdigest()
    playwright.expect(_source(page, "India Western Grid (IN-WE)")).to_have_attribute("aria-pressed", "true")
    playwright.expect(page.get_by_text("Includes Electricity Maps estimates")).to_be_visible()
    playwright.expect(page.get_by_role("heading", name="Readiness-Carbon Pareto Frontier")).to_be_visible()


def test_india_503_offers_retry_and_alternate_sources(browser_page):
    page = browser_page
    raw_error = "Set ELECTRICITY_MAPS_API_KEY and run fetch_feeder_grid.py --source india."

    def unavailable_india(route):
        if _query(route.request.url).get("source") == ["india"]:
            route.fulfill(status=503, json={"code": "provider_unavailable", "detail": raw_error})
        else:
            route.fallback()

    page.route(REPLAY, unavailable_india)
    page.goto(f"{COORDINATOR}?source=india&objective=cost")
    alert = page.get_by_role("alert", name="Grid data unavailable")
    playwright.expect(alert).to_contain_text("India Western Grid (IN-WE) data is currently unavailable.")
    playwright.expect(alert).not_to_contain_text(re.compile(r"ELECTRICITY_MAPS_API_KEY|fetch_feeder_grid\.py"))

    with page.expect_response(REPLAY) as result:
        _source(page, "Retry").click()
    assert result.value.status == 503
    assert _query(result.value.request.url)["source"] == ["india"]

    for source, label in (("live", "Live NESO"), ("audited", "Audited Dec 1")):
        with page.expect_response(REPLAY) as result:
            _source(page, f"Switch to {label}").click()
        assert result.value.ok, result.value.text()
        assert _query(result.value.request.url)["source"] == [source]
        assert _query(page.url)["source"] == [source]
        assert _query(page.url)["objective"] == ["cost"]
        playwright.expect(page.get_by_role("heading", name="Readiness-Carbon Pareto Frontier")).to_be_visible()
        playwright.expect(alert).to_have_count(0)
        if source == "live":
            _source(page, "India Western Grid (IN-WE)").click()
            playwright.expect(alert).to_be_visible()
