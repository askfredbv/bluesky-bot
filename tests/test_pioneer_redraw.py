"""One Pioneer card that produces no post gets one second card (#374).

2026-12-15 and 2026-12-17: the 19:00 run drew a card, every model failed on it
(too long, then too thin), and the slot went by with nothing posted. The draw
happens before generation, so there was no second look. These tests pin the
redraw: once, from the same pool, never in a loop, never for the Curator.
"""
import random

import pytest

import main
from src import agents
from src.metrics import BroadcastResult
from tests.test_broadcast_reservation import _creds, _settings

_CARDS = [
    {"id": f"card-{i}", "category": "lore", "title": f"T{i}", "detail": f"Detail {i}.", "link": "https://example.org/x"}
    for i in range(3)
]


def _prep(first_id="card-0", seen_data=None, mode=None):
    entry = next(c for c in _CARDS if c["id"] == first_id) if first_id else None
    return main.ContentPrepPayload(
        mode=mode or main.Mode.STRATEGIST,
        seen_data=seen_data if seen_data is not None else {"links": [], "recent_topics": [], "pioneer_recent": []},
        news_items=[],
        link_meta=None,
        bsky_client="client",
        recent_posts=[],
        pioneer_entry={"entry": entry, "pool": "undated"} if entry else None,
    )


@pytest.fixture
def stage(monkeypatch):
    """broadcasting_stage with a scripted generate_content; returns the call log."""
    monkeypatch.setattr(agents, "PIONEER_FACTS_UNDATED", _CARDS)
    calls = []
    script = {"results": []}

    async def fake_generate(*args, **kwargs):
        calls.append(kwargs.get("pioneer_entry"))
        return script["results"][len(calls) - 1]

    async def fake_bsky(client, content_list, link_meta, **kwargs):
        return BroadcastResult(client=client, sent_uris=["at://x"])

    async def fake_mastodon(*args, **kwargs):
        return BroadcastResult(client=None, sent_uris=["1"])

    async def no_delay(*args, **kwargs):
        return None

    async def no_tags(*args, **kwargs):
        return []

    monkeypatch.setattr(main, "generate_content", fake_generate)
    monkeypatch.setattr(main, "post_to_bluesky", fake_bsky)
    monkeypatch.setattr(main, "post_to_mastodon", fake_mastodon)
    monkeypatch.setattr(main, "apply_humanized_post_delay", no_delay)
    monkeypatch.setattr(main, "generate_mastodon_tags", no_tags)
    events = []
    monkeypatch.setattr(
        main.SafeLogger, "warn", lambda event, *a, **k: events.append((event, k))
    )
    return calls, script, events


_EMPTY = ([], "topic", None)
_POST = (["a post"], "topic", None)


@pytest.mark.asyncio
async def test_an_empty_first_card_is_redrawn_once_and_the_second_is_recorded(stage):
    calls, script, events = stage
    script["results"] = [_EMPTY, _POST]

    payload = await main.broadcasting_stage(_prep("card-0"), _settings(), _creds())

    assert len(calls) == 2
    assert calls[0]["entry"]["id"] == "card-0"
    assert calls[1]["entry"]["id"] != "card-0"
    assert payload.content_list == ["a post"]
    # Persistence reads the card from the payload, so it must hold the second one.
    assert payload.pioneer_entry["entry"]["id"] == calls[1]["entry"]["id"]
    redraw = [k for e, k in events if e == "pioneer_redraw"]
    assert redraw == [{"failed_id": "card-0", "new_id": calls[1]["entry"]["id"]}]


@pytest.mark.asyncio
async def test_two_empty_cards_skip_the_run_as_before(stage):
    calls, script, _ = stage
    script["results"] = [_EMPTY, _EMPTY]

    payload = await main.broadcasting_stage(_prep("card-0"), _settings(), _creds())

    assert len(calls) == 2  # one redraw, never a loop
    assert payload.content_list == []
    assert payload.skipped_reason


@pytest.mark.asyncio
async def test_a_card_that_posts_is_not_redrawn(stage):
    calls, script, events = stage
    script["results"] = [_POST]

    payload = await main.broadcasting_stage(_prep("card-0"), _settings(), _creds())

    assert len(calls) == 1
    assert payload.pioneer_entry["entry"]["id"] == "card-0"
    assert not [e for e, _ in events if e == "pioneer_redraw"]


@pytest.mark.asyncio
async def test_a_run_with_no_pioneer_card_never_redraws(stage):
    calls, script, _ = stage
    script["results"] = [_EMPTY]

    payload = await main.broadcasting_stage(_prep(None), _settings(), _creds())

    assert len(calls) == 1
    assert payload.content_list == []


@pytest.mark.asyncio
async def test_a_pool_with_nothing_else_left_skips_without_a_second_call(stage, monkeypatch):
    calls, script, _ = stage
    monkeypatch.setattr(agents, "PIONEER_FACTS_UNDATED", [_CARDS[0]])
    script["results"] = [_EMPTY]

    payload = await main.broadcasting_stage(_prep("card-0"), _settings(), _creds())

    assert len(calls) == 1
    assert payload.content_list == []


# --- the helper on its own ---------------------------------------------------

def test_redraw_never_returns_the_failed_card(monkeypatch):
    monkeypatch.setattr(agents, "PIONEER_FACTS_UNDATED", _CARDS)
    for seed in range(20):
        pick = agents.redraw_pioneer_topic({}, "card-0", rng=random.Random(seed))
        assert pick["entry"]["id"] in {"card-1", "card-2"}
        assert pick["pool"] == "undated"


def test_redraw_never_returns_a_card_that_was_ever_posted(monkeypatch):
    monkeypatch.setattr(agents, "PIONEER_FACTS_UNDATED", _CARDS)
    seen = {"pioneer_recent": [{"id": "card-1", "posted_at": "2020-01-01T00:00:00+00:00"}]}
    for seed in range(20):
        assert agents.redraw_pioneer_topic(seen, "card-0", rng=random.Random(seed))["entry"]["id"] == "card-2"


@pytest.mark.parametrize("junk", [None, "x", 5, {"a": 1}])
def test_redraw_survives_a_corrupt_history(monkeypatch, junk):
    monkeypatch.setattr(agents, "PIONEER_FACTS_UNDATED", _CARDS)
    assert agents.redraw_pioneer_topic({"pioneer_recent": junk}, "card-0") is not None


def test_redraw_returns_none_when_the_pool_is_used_up(monkeypatch):
    monkeypatch.setattr(agents, "PIONEER_FACTS_UNDATED", _CARDS[:1])
    assert agents.redraw_pioneer_topic({}, "card-0") is None
