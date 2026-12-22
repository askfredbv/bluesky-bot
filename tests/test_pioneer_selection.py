"""Tests for the pioneer dimension (v4.15) — selector + state pruning."""
import random
from datetime import datetime, timedelta, timezone

import pytest

from src import config
from src.agents import select_pioneer_topic
from src.state_store import prune_pioneer_recent


# ── Test fixtures ────────────────────────────────────────────────────────────

@pytest.fixture
def patched_pools(monkeypatch):
    """Replace the global pioneer pools with a small, deterministic set so
    tests don't depend on the real list shifting underneath them."""
    monkeypatch.setattr(config, "PIONEER_DIMENSION_ENABLED", True)
    monkeypatch.setattr(config, "PIONEER_FALLBACK_PROBABILITY", 0.20)
    monkeypatch.setattr(config, "PIONEER_COOLDOWN_DAYS", 30)

    dated = [
        {"id": "test-dated-jan-1", "category": "pioneer",
         "month": 1, "day": 1, "year": 2000,
         "title": "January 1 anniversary", "detail": "..."},
        {"id": "test-dated-jul-4", "category": "artifact",
         "month": 7, "day": 4, "year": 1990,
         "title": "July 4 anniversary", "detail": "..."},
    ]
    undated = [
        {"id": "test-undated-a", "category": "pioneer", "title": "A", "detail": "..."},
        {"id": "test-undated-b", "category": "hero", "title": "B", "detail": "..."},
        {"id": "test-undated-c", "category": "project", "title": "C", "detail": "..."},
    ]

    # Patch in agents (which imported them at module load)
    from src import agents
    monkeypatch.setattr(agents, "PIONEER_EVENTS_DATED", dated)
    monkeypatch.setattr(agents, "PIONEER_FACTS_UNDATED", undated)
    monkeypatch.setattr(agents, "PIONEER_DIMENSION_ENABLED", True)
    monkeypatch.setattr(agents, "PIONEER_FALLBACK_PROBABILITY", 0.20)
    return dated, undated


def _seen(pioneer_recent=None):
    return {
        "links": [],
        "recent_topics": [],
        "pioneer_recent": pioneer_recent or [],
    }


def _now(month, day, year=2026):
    return datetime(year, month, day, 12, 0, 0, tzinfo=timezone.utc)


# ── select_pioneer_topic ─────────────────────────────────────────────────────

def test_date_match_wins_over_probability(patched_pools):
    """A date-matched entry fires regardless of the probability roll."""
    # rng that always rolls high (probability gate would fail)
    rng = random.Random()
    rng.random = lambda: 0.99

    result = select_pioneer_topic(_seen(), now=_now(1, 1), rng=rng)
    assert result is not None
    assert result["pool"] == "dated"
    assert result["entry"]["id"] == "test-dated-jan-1"


def test_date_match_skipped_when_in_cooldown(patched_pools):
    """An anniversary still in cooldown does NOT fire — even if probability
    roll succeeds, we fall through to the undated pool."""
    rng = random.Random()
    rng.random = lambda: 0.0  # always within probability
    rng.choice = lambda items: items[0]

    seen = _seen([{
        "id": "test-dated-jan-1",
        "posted_at": datetime.now(timezone.utc).isoformat(),
    }])
    result = select_pioneer_topic(seen, now=_now(1, 1), rng=rng)

    # Date match was blocked → fell through to undated
    assert result is not None
    assert result["pool"] == "undated"


def test_undated_picked_when_no_date_match_and_probability_passes(patched_pools):
    rng = random.Random()
    rng.random = lambda: 0.05  # well under 0.20
    rng.choice = lambda items: items[1]  # deterministic pick

    result = select_pioneer_topic(_seen(), now=_now(3, 14), rng=rng)
    assert result is not None
    assert result["pool"] == "undated"
    assert result["entry"]["id"] == "test-undated-b"


def test_no_pick_when_probability_fails_and_no_date_match(patched_pools):
    rng = random.Random()
    rng.random = lambda: 0.99  # over the 0.20 threshold

    assert select_pioneer_topic(_seen(), now=_now(3, 14), rng=rng) is None


def test_returns_none_when_all_undated_in_cooldown(patched_pools):
    """Probability gate passes but every undated entry is blocked → None."""
    rng = random.Random()
    rng.random = lambda: 0.0
    rng.choice = lambda items: items[0]

    cooldown = [
        {"id": "test-undated-a", "posted_at": datetime.now(timezone.utc).isoformat()},
        {"id": "test-undated-b", "posted_at": datetime.now(timezone.utc).isoformat()},
        {"id": "test-undated-c", "posted_at": datetime.now(timezone.utc).isoformat()},
    ]
    assert select_pioneer_topic(_seen(cooldown), now=_now(3, 14), rng=rng) is None


def test_disabled_flag_short_circuits(monkeypatch, patched_pools):
    """Feature flag off → always None even on a date match."""
    from src import agents
    monkeypatch.setattr(agents, "PIONEER_DIMENSION_ENABLED", False)
    rng = random.Random(); rng.random = lambda: 0.0
    assert select_pioneer_topic(_seen(), now=_now(1, 1), rng=rng) is None


def test_handles_missing_seen_data_gracefully(patched_pools):
    """seen_data=None should not crash; treated as empty cooldown."""
    rng = random.Random(); rng.random = lambda: 0.99
    result = select_pioneer_topic(None, now=_now(7, 4), rng=rng)
    assert result is not None and result["pool"] == "dated"


def test_handles_missing_pioneer_recent_key(patched_pools):
    """Pre-v4.15 state without pioneer_recent key still works."""
    rng = random.Random(); rng.random = lambda: 0.99
    seen = {"links": [], "recent_topics": []}  # no pioneer_recent
    result = select_pioneer_topic(seen, now=_now(7, 4), rng=rng)
    assert result is not None


def test_undated_never_repeats_however_old(patched_pools):
    """#320: an undated entry posted long ago stays out; b and c are free."""
    rng = random.Random(); rng.random = lambda: 0.0; rng.choice = lambda items: items[0]
    old = (datetime.now(timezone.utc) - timedelta(days=400)).isoformat()
    seen = _seen([{"id": "test-undated-a", "posted_at": old}])
    result = select_pioneer_topic(seen, now=_now(3, 14), rng=rng)
    assert result["entry"]["id"] == "test-undated-b"


@pytest.mark.parametrize("junk", [7, {"id": "x"}, "text"])
def test_corrupt_non_list_history_does_not_crash(patched_pools, junk):
    rng = random.Random(); rng.random = lambda: 0.0; rng.choice = lambda items: items[0]
    seen = {"links": [], "recent_topics": [], "pioneer_recent": junk}
    result = select_pioneer_topic(seen, now=_now(3, 14), rng=rng)
    assert result["entry"]["id"] == "test-undated-a"


def test_dated_entry_returns_after_its_cooldown(patched_pools):
    """The anniversary comes back a year later: only undated entries are one-shot."""
    rng = random.Random(); rng.random = lambda: 0.99
    old = (datetime.now(timezone.utc) - timedelta(days=365)).isoformat()
    seen = _seen([{"id": "test-dated-jan-1", "posted_at": old}])
    result = select_pioneer_topic(seen, now=_now(1, 1), rng=rng)
    assert result["entry"]["id"] == "test-dated-jan-1"


# ── prune_pioneer_recent ─────────────────────────────────────────────────────

def test_prune_drops_entries_older_than_cooldown(monkeypatch):
    monkeypatch.setattr("src.state_store.PIONEER_COOLDOWN_DAYS", 30)
    now = datetime.now(timezone.utc)
    entries = [
        {"id": "fresh", "posted_at": (now - timedelta(days=5)).isoformat()},
        {"id": "stale", "posted_at": (now - timedelta(days=60)).isoformat()},
        {"id": "edge", "posted_at": (now - timedelta(days=29)).isoformat()},
    ]
    kept = prune_pioneer_recent(entries)
    ids = {e["id"] for e in kept}
    assert ids == {"fresh", "edge"}


def test_prune_tolerates_malformed_entries():
    entries = [
        "not-a-dict",
        {"id": "missing-posted-at"},
        {"posted_at": "missing-id"},
        {"id": "bad-date", "posted_at": "definitely-not-iso"},
        {"id": "good", "posted_at": datetime.now(timezone.utc).isoformat()},
    ]
    kept = prune_pioneer_recent(entries)
    assert kept == [{"id": "good", "posted_at": entries[-1]["posted_at"]}]


def test_prune_empty_list_is_empty():
    assert prune_pioneer_recent([]) == []
    assert prune_pioneer_recent(None) == []  # type: ignore[arg-type]


def test_a_corrupted_non_list_history_is_treated_as_empty():
    """A Gist field that is not a list must not crash the run (Gemini, #276)."""
    from src.state_store import prune_mode_topic_history
    assert prune_pioneer_recent(7) == []  # type: ignore[arg-type]
    assert prune_mode_topic_history({"mode": "mentor"}) == []


@pytest.mark.parametrize("prompt", [config.PIONEER_PROMPT_DATED, config.PIONEER_PROMPT_UNDATED])
def test_pioneer_prompts_do_not_tell_the_writer_the_detail_is_the_post(prompt):
    """'The detail IS the post' contradicted 'in your own words' and 'NOT A COPY'
    and likely drove the near-copies the share guard (#337) catches."""
    assert "detail IS the post" not in prompt
    assert "in your own" in prompt


@pytest.mark.parametrize("bad_id", [[], {}, 7, None])
def test_malformed_history_id_does_not_crash(patched_pools, bad_id):
    now = datetime.now(timezone.utc).isoformat()
    seen = {"pioneer_recent": [{"id": bad_id, "posted_at": now}]}
    select_pioneer_topic(seen)
