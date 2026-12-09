"""Feed backoff: a feed that keeps failing is left alone, then retried."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from src import news
from src.metrics import FeedFetchResult, feeds_in_backoff

NOW = datetime(2026, 12, 3, 8, 0, tzinfo=timezone.utc)
URL = "https://dead.example/feed"


def _health(oks, days_ago, step=1.0):
    """One feed whose attempts are `oks` (oldest first), `step` days apart, the
    newest `days_ago` days before NOW."""
    attempts = [
        {"at": (NOW - timedelta(days=days_ago + step * (len(oks) - 1 - i))).isoformat(), "ok": ok}
        for i, ok in enumerate(oks)
    ]
    return {"feeds": {URL: {
        "last_fetch_at": attempts[-1]["at"] if attempts else None,
        "recent_attempts": attempts,
    }}}


def test_a_removed_feed_is_not_reported_as_skipped():
    # feed_health.json keeps rows for feeds taken out of RSS_FEEDS.
    health = _health([False, False, False], 1.0)
    assert feeds_in_backoff(health, [URL], now=NOW) == {URL: 3}
    assert feeds_in_backoff(health, ["https://other.example/feed"], now=NOW) == {}


def test_two_failures_are_still_fetched():
    assert feeds_in_backoff(_health([True, False, False], 0.1), now=NOW) == {}


def test_three_failures_skip_for_two_days_then_retry():
    health = _health([False, False, False], 1.0)
    assert feeds_in_backoff(health, now=NOW) == {URL: 3}
    health = _health([False, False, False], 2.0)
    assert feeds_in_backoff(health, now=NOW) == {}


def test_same_slot_runs_land_on_whole_days_despite_seconds():
    # 2026-12-07: last fetch 08:00:46, next run checked at 08:00:24 two days on.
    seconds = timedelta(seconds=22) / timedelta(days=1)
    health = _health([False, False, False], 2.0 - seconds)
    assert feeds_in_backoff(health, now=NOW) == {}
    # Three mornings whose span falls short of 2 days by seconds still count.
    health = _health([False, False, False], 0.5, step=1.0 - seconds)
    assert feeds_in_backoff(health, now=NOW) == {URL: 3}


def test_three_failures_inside_a_day_are_not_enough():
    # Morning, afternoon and next morning: three fetches, one bad day.
    health = _health([False] * 3, 0.1, step=0.4)
    assert feeds_in_backoff(health, now=NOW) == {}


def test_wait_doubles_and_is_capped():
    assert feeds_in_backoff(_health([False] * 4, 3.9), now=NOW) == {URL: 4}
    assert feeds_in_backoff(_health([False] * 4, 4.0), now=NOW) == {}
    assert feeds_in_backoff(_health([False] * 9, 6.9), now=NOW) == {URL: 9}
    assert feeds_in_backoff(_health([False] * 9, 7.0), now=NOW) == {}


def test_one_success_ends_the_streak():
    assert feeds_in_backoff(_health([False] * 5 + [True], 0.1), now=NOW) == {}


def test_a_quiet_feed_that_answers_is_never_skipped():
    health = _health([True] * 5, 0.1)
    health["feeds"][URL]["last_accepted_at"] = None
    assert feeds_in_backoff(health, now=NOW) == {}


@pytest.mark.parametrize("health", [
    {}, {"feeds": None}, {"feeds": {URL: {}}},
    {"feeds": {URL: {"recent_attempts": [{"ok": False}] * 5, "last_fetch_at": None}}},
    {"feeds": {URL: {"recent_attempts": [{"ok": False}] * 5, "last_fetch_at": "garbage"}}},
])
def test_unreadable_history_never_skips(health):
    assert feeds_in_backoff(health, now=NOW) == {}


def _run_fetch_news(monkeypatch, health, feeds):
    fetched = []

    async def fake_single(client, url, timeout=None):
        fetched.append(url)
        return FeedFetchResult(url=url, ok=True, entries_total=0, entries_accepted=0)

    monkeypatch.setattr(news, "RSS_FEEDS", feeds)
    monkeypatch.setattr(news, "fetch_single_feed", fake_single)
    monkeypatch.setattr(news, "load_feed_health", lambda: health)
    # The history is dated around NOW; without this the real clock decides, and the
    # dead feed's wait runs out 2 days after its last fetch (it did, on 2026-12-05).
    monkeypatch.setattr(news, "feeds_in_backoff", lambda h, feeds=None: feeds_in_backoff(h, feeds, now=NOW))
    monkeypatch.setattr(news, "load_feed_health_strict", lambda: ({"feeds": {}}, False))
    monkeypatch.setattr(news, "save_feed_health", lambda data: None)
    asyncio.run(news.fetch_news([], []))
    return fetched


def test_fetch_news_skips_only_the_backed_off_feed(monkeypatch):
    health = _health([False] * 3, 0.1)
    fetched = _run_fetch_news(monkeypatch, health, [URL, "https://ok.example/feed"])
    assert fetched == ["https://ok.example/feed"]


def test_fetch_news_does_not_log_a_skip_for_a_removed_feed(monkeypatch):
    events = []
    monkeypatch.setattr(news.SafeLogger, "info", lambda event, *a, **k: events.append(event))
    fetched = _run_fetch_news(monkeypatch, _health([False] * 3, 0.1), ["https://ok.example/feed"])
    assert fetched == ["https://ok.example/feed"]
    assert "feed_backoff_skipped" not in events


def test_fetch_news_fetches_everything_when_history_cannot_be_read(monkeypatch):
    def boom():
        raise RuntimeError("gist down")

    fetched = []

    async def fake_single(client, url, timeout=None):
        fetched.append(url)
        return FeedFetchResult(url=url, ok=True, entries_total=0, entries_accepted=0)

    monkeypatch.setattr(news, "RSS_FEEDS", [URL])
    monkeypatch.setattr(news, "fetch_single_feed", fake_single)
    monkeypatch.setattr(news, "load_feed_health", boom)
    monkeypatch.setattr(news, "load_feed_health_strict", lambda: ({"feeds": {}}, False))
    monkeypatch.setattr(news, "save_feed_health", lambda data: None)
    asyncio.run(news.fetch_news([], []))
    assert fetched == [URL]
