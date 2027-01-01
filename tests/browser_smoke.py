"""Optional real-browser regressions. Run explicitly, see CONTRIBUTING.md."""
import contextlib
import json
import socket
import threading
import time
from contextlib import closing

import pytest
import uvicorn
from playwright.sync_api import expect, sync_playwright

from app import db
from app.analyzer import summarizer
from app.api import routes
from app.config import AIConf, secrets, settings
from app.date_utils import local_now
from app.main import app


@contextlib.contextmanager
def serve():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", timeout_graceful_shutdown=2))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started and thread.is_alive() and time.monotonic() < deadline:
                time.sleep(0.02)
            assert server.started
            yield f"http://127.0.0.1:{sock.getsockname()[1]}"
        finally:
            server.should_exit = True
            thread.join(timeout=5)
            assert not thread.is_alive()


@pytest.fixture
def dashboard(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "db_path", lambda: tmp_path / "browser.db")
    monkeypatch.setattr(settings, "ai", AIConf())
    monkeypatch.setattr(settings.scheduler, "enabled", False)
    monkeypatch.setattr(secrets, "access_token", "")
    monkeypatch.setattr(secrets, "chatanywhere_api_key", "")
    monkeypatch.setattr(secrets, "openrouter_api_key", "")
    errors = []
    with serve() as url, sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1360, "height": 900})
        page.on("pageerror", lambda error: errors.append(str(error)))
        try:
            yield page, url
        finally:
            browser.close()
        assert not errors


def add_items(n=1):
    with closing(db.get_conn()) as conn:
        source = db.get_or_create_source(conn, "sample", "flash")
        for i in range(n):
            conn.execute(
                """INSERT INTO news_items(source_id,dedup_key,title,summary,published_at,market_tags)
                   VALUES (?,?,?,?,?,?)""",
                (source, str(i), f"示例公司 {i}", f"临时公告 {i}",
                 local_now().isoformat(), json.dumps(["HK" if i == 0 else "CN"])),
            )
        conn.commit()


def test_first_visit_filters_and_recovery(monkeypatch, dashboard):
    page, url = dashboard
    responses = iter(["success", "failed"])

    async def collect():
        status = next(responses)
        if status == "success":
            add_items(51)
        return {"collection_status": status, "inserted": 51 if status == "success" else 0}

    monkeypatch.setattr(routes, "_collect_for_refresh", collect)
    page.goto(url)
    expect(page.locator("#status-text")).to_have_text("实时")
    expect(page.locator("#fetch-state")).to_contain_text("自动采集未开启")
    expect(page.locator("#feed-empty")).to_contain_text("今天暂无新闻")
    page.get_by_role("button", name="抓取新闻").click()
    cards = page.locator("#feed .card")
    expect(cards).to_have_count(50)
    expect(page.locator("#fetch-state")).to_contain_text("未配置 AI")
    expect(page.locator(".ai-pending")).to_have_count(0)
    page.locator("#load-more").click()
    expect(cards).to_have_count(51)
    page.locator("#f-market").select_option("HK")
    expect(cards).to_have_count(1)
    page.locator("#f-q").fill("没有匹配的标题")
    expect(page.locator("#feed-empty")).to_contain_text("没有符合条件")
    page.locator("#f-q").fill("临时公告 0")
    expect(cards).to_have_count(1)
    page.locator("#f-impact").select_option("high")
    expect(cards).to_have_count(0)
    expect(page.locator("#feed-empty")).to_contain_text("没有符合条件")
    page.locator("#reset-filters").click()
    expect(page.locator(".sort-btn.active")).to_have_text("热门排序")
    expect(cards).to_have_count(50)
    page.locator("#btn-analyze").click()
    expect(page.locator("#fetch-state")).to_contain_text("抓取失败")
    page.locator("#summary-drawer-edge").click()
    expect(page.locator("#btn-summary")).to_be_disabled()
    expect(page.locator("#summary-note")).to_contain_text("CHATANYWHERE_API_KEY")
    page.keyboard.press("Escape")
    expect(page.locator("#summary-drawer-edge")).to_have_attribute("aria-expanded", "false")
    page.set_viewport_size({"width": 390, "height": 844})
    expect(page.locator("#calendar-grid")).not_to_be_visible()
    page.get_by_role("button", name="日历").click()
    expect(page.locator("#calendar-grid")).to_be_visible()
    page.get_by_role("button", name="日历").click()
    page.get_by_role("button", name="热点时间线").click()
    expect(page.locator(".hot-item")).to_have_count(24)
    page.locator(".hot-item").first.click()
    expect(page.locator(".hot-clear")).to_be_visible()
    page.locator("#f-market").select_option("HK")
    expect(page.locator(".hot-clear")).to_have_count(0)
    page.get_by_role("button", name="每日简报").click()
    expect(page.locator("#summary-tabs")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_only_selected_window_is_requested(monkeypatch, dashboard):
    page, url = dashboard
    monkeypatch.setattr(secrets, "chatanywhere_api_key", "fixture")
    calls = []

    async def empty_summary(start, end, kind, group_name):
        calls.append((kind, start.hour, end.hour))
        return None

    monkeypatch.setattr(summarizer, "generate_daily_summary", empty_summary)
    page.goto(url)
    page.locator("#summary-drawer-edge").click()
    page.get_by_role("tab", name="午间总结").click()
    page.get_by_role("button", name="生成午间总结").click()
    expect(page.locator(".summary-error")).to_contain_text("没有可用")
    assert calls == [("intraday", 0, 13)]
    page.get_by_role("tab", name="昨日总结").click()
    expect(page.locator(".summary-empty-state")).to_be_visible()
    expect(page.locator("#btn-summary")).to_have_text("生成昨日总结")
    page.get_by_role("tab", name="午间总结").click()
    page.get_by_role("button", name="重试").click()
    expect(page.locator(".summary-retry")).to_be_enabled()
    assert calls == [("intraday", 0, 13)] * 2
