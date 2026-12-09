"""Telemetry persistence for feed health and (later) post metrics.

Phase 1 Step 2: `feed_health.json` — tracks per-feed fetch outcomes so we
can spot dead or drifting feeds at a glance. Same Gist-first, local-file-
fallback pattern as `seen_articles.json` / `replied_to.json`.

`post_metrics.json` is a Step 4 addition; kept out of this module until
then to keep the Step 2 diff tight.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Collection, Dict, List, Optional, Tuple

from src.config import (
    FEED_BACKOFF_AFTER_FAILURES,
    FEED_BACKOFF_BASE_DAYS,
    FEED_BACKOFF_MAX_DAYS,
    FEED_BACKOFF_MIN_SPAN_DAYS,
    FEED_BACKOFF_SLACK_HOURS,
    FEED_HEALTH_BROKEN_AFTER_DAYS,
    FEED_HEALTH_STALE_AFTER_DAYS,
    FEED_HEALTH_STALE_EXEMPT,
    FEED_HEALTH_FILE,
    FEED_HEALTH_RECENT_ATTEMPTS_LIMIT,
    GROWTH_FILE,
    POST_METRICS_BLUESKY_BATCH_SIZE,
    POST_METRICS_CONTENT_PREVIEW_MAX_CHARS,
    POST_METRICS_FILE,
    POST_METRICS_MAX_AGE_DAYS,
    POST_METRICS_REFRESH_FLOOR_HOURS,
    POST_METRICS_REFRESH_STALE_HOURS,
)
from src.logger import SafeLogger


@dataclass
class BroadcastResult:
    """Structured outcome of a single platform broadcast.

    `sent_uris` is populated whether delivery completed or stopped early —
    Step 3b uses it to avoid re-sending posts that already made the wire.
    For Bluesky this holds `at://…` URIs; for Mastodon, string status IDs.
    `client` is the authenticated Bluesky AsyncClient (None for Mastodon) so
    downstream stages (post metrics) can reuse the session.
    """
    client: Any = None
    sent_uris: List[str] = field(default_factory=list)
    error: Optional[Exception] = None
    # The text actually put on the wire, index-aligned with ``sent_uris``.
    # Mastodon may append discovery tags to the root post (v4.26), so the
    # generated ``content_list`` is no longer a faithful record of what
    # shipped — the metrics row must read this, not the pre-broadcast text,
    # or ``hashtag_count`` reports 0 for every tagged Mastodon post.
    delivered_texts: List[str] = field(default_factory=list)
    # Did this platform get as far as its first send? False only on the paths
    # that bail BEFORE the wire — no access token, or the length invariant
    # refusing the content — which otherwise return exactly what a send that
    # failed returns: an empty ``sent_uris`` and no ``error``. The pre-broadcast
    # reservation has to tell those apart: a story nothing even tried to post was
    # definitely not posted, so holding its claim suppresses it for nothing
    # (Codex review, 2026-10-19). True by default, which is the safe reading.
    attempted: bool = True


@dataclass
class FeedFetchResult:
    """Structured outcome of a single feed fetch — replaces the bare list.

    `entries` is the accepted-and-normalised items that `fetch_news`
    aggregates; the other fields drive `feed_health.json`.
    """
    url: str
    ok: bool
    entries_total: int
    entries_accepted: int
    error_type: Optional[str] = None
    entries: list = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.entries is None:
            self.entries = []


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _demote_malformed_gist(prefix: str, gist_data: Any, gist_trusted: bool) -> bool:
    """Lower the Gist tier's trust when it returned something unusable.

    Called once a loader has established that ``gist_data`` is not the shape it
    needs. ``None`` means the file is simply not there -- on a reachable Gist
    that is a legitimate first run, and genuinely empty. Anything else means the
    read SUCCEEDED and returned content nobody can interpret: corrupt remote
    state, not absent state. Persisting an empty default over it would destroy
    whatever is really stored.

    load_pending_replies has drawn that distinction since 2026-06-12; the three
    telemetry loaders did not, and Codex caught the gap after it had already
    been fixed one file away. One helper rather than three copies, because the
    copies are what diverged.
    """
    if gist_data is None or not gist_trusted:
        return gist_trusted
    SafeLogger.error(
        f"{prefix}_gist_malformed",
        "Gist payload has an unexpected shape; treating remote state as untrusted",
        payload_type=type(gist_data).__name__,
    )
    return False


def load_feed_health_strict() -> Tuple[Dict[str, Any], bool]:
    """Load feed_health.json, and say whether the result is safe to write back.

    The same trusted/untrusted distinction ``load_seen_articles_strict`` draws,
    for the same reason, and it was missing here: this loader used the flag-
    dropping ``_load_gist_state`` wrapper, so a transient Gist read failure fell
    through to the repo's committed copy of feed_health.json and presented that
    stale snapshot as current. Saving it back then overwrote real history in the
    Gist. An external scan flagged the pattern on 2026-10-13.

    ``trusted=False`` means no tier supplied real state AND the Gist read itself
    failed, so the empty default is a guess, not an observation. Callers must
    not persist on False.

    Imports are local to avoid a circular dependency with `src.utils`
    (utils imports from this module for `FeedFetchResult`).
    """
    from src.state_store import (
        _atomic_write_json,
        _load_gist_state_strict,
        _load_json_with_repair_strict,
    )

    default: Dict[str, Any] = {"feeds": {}}

    gist_data, gist_trusted = _load_gist_state_strict("feed_health.json")
    if isinstance(gist_data, dict) and "feeds" in gist_data:
        return gist_data, True
    gist_trusted = _demote_malformed_gist("feed_health", gist_data, gist_trusted)

    data, from_file = _load_json_with_repair_strict(FEED_HEALTH_FILE, lambda: default)
    if isinstance(data, dict) and "feeds" in data:
        # Real local state stands on its own; the synthesised default is only
        # trustworthy if the Gist read ahead of it actually succeeded.
        return data, (from_file or gist_trusted)

    if not gist_trusted:
        SafeLogger.error(
            "feed_health_read_untrusted",
            "Feed-health read failed and no fallback tier had state; treating empty as UNKNOWN",
        )
        return default, False

    # Unexpected shape — repair to default. This write is safe because the
    # file was either missing or corrupt, and the Gist read succeeded;
    # atomic_write replaces atomically.
    try:
        _atomic_write_json(FEED_HEALTH_FILE, default)
    except Exception as e:
        SafeLogger.warn(
            "feed_health_repair_failed",
            "Failed to rewrite feed_health.json with default shape",
            error_type=type(e).__name__,
            error_msg=str(e)[:200],
        )
    return default, True


def load_feed_health() -> Dict[str, Any]:
    """``load_feed_health_strict`` without the trust flag.

    For read-only callers. Anything that WRITES the result back must use the
    strict variant and honour ``trusted``.
    """
    return load_feed_health_strict()[0]


def save_feed_health(data: Dict[str, Any]) -> None:
    """Persist feed_health.json; Gist first, local file as fallback."""
    from src.state_store import _atomic_write_json, _save_gist_state

    if _save_gist_state("feed_health.json", data):
        return
    try:
        _atomic_write_json(FEED_HEALTH_FILE, data)
    except Exception as e:
        SafeLogger.error(
            "feed_health_save_failed",
            "Failed to save feed health",
            exception=e,
        )


def record_feed_attempt(feed_health: Dict[str, Any], result: "FeedFetchResult") -> None:
    """Append a fetch attempt to `feed_health` (mutated in place).

    Rolls `recent_attempts` to FEED_HEALTH_RECENT_ATTEMPTS_LIMIT entries.
    Bumps `last_fetch_at` always, `last_ok_at` on any successful request,
    `last_accepted_at` only when at least one entry survived lookback and
    normalisation (the strongest signal a feed is actually producing value).

    `first_seen_at` is stamped once and never updated. It is the reference point
    the health alert needs for a feed that has NEVER succeeded or never yielded a
    usable entry: without it those stay `None` forever, so a feed that was broken
    from its very first request could never be aged out and alerted on. Backfilled
    via setdefault for rows written before this field existed — they get a fresh
    grace period, which errs toward silence rather than a false alarm.
    """
    feeds = feed_health.setdefault("feeds", {})
    entry = feeds.setdefault(result.url, {
        "last_fetch_at": None,
        "last_ok_at": None,
        "last_accepted_at": None,
        "recent_attempts": [],
    })

    now = _now_iso()
    entry.setdefault("first_seen_at", now)
    entry["last_fetch_at"] = now
    if result.ok:
        entry["last_ok_at"] = now
    if result.entries_accepted > 0:
        entry["last_accepted_at"] = now

    attempts = entry.setdefault("recent_attempts", [])
    attempts.append({
        "at": now,
        "ok": result.ok,
        "accepted": result.entries_accepted,
        "total": result.entries_total,
        "error": result.error_type,
    })
    # Trim from the left so the most recent survive.
    if len(attempts) > FEED_HEALTH_RECENT_ATTEMPTS_LIMIT:
        del attempts[:-FEED_HEALTH_RECENT_ATTEMPTS_LIMIT]


def _iso_age_days(stamp: Optional[str], now: datetime) -> Optional[float]:
    """Age in days of an ISO timestamp, or None if absent/unparseable."""
    if not stamp:
        return None
    try:
        parsed = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return (now - parsed).total_seconds() / 86400.0


def feeds_in_backoff(
    feed_health: Dict[str, Any],
    configured_feeds: Optional[Collection[str]] = None,
    *,
    now: Optional[datetime] = None,
) -> Dict[str, int]:
    """Feeds to skip this run: url -> consecutive failures.

    Derived from `recent_attempts` and `last_fetch_at`, so there is no extra state
    to keep in step. Skipped feeds are not recorded, which leaves `last_fetch_at`
    at the last real attempt; once the wait is over the feed is fetched again, and
    a success ends the streak because the newest attempt is then ok.

    `configured_feeds`, when given, limits this to feeds still in RSS_FEEDS:
    feed_health.json keeps rows for removed feeds, which would otherwise log a
    skip for a URL nobody fetches (export.arxiv.org/rss/cs.RO, 2026-12-09).

    Pure. Unknown or unreadable history means no backoff, never a skip.
    """
    now = now or datetime.now(timezone.utc)
    skipped: Dict[str, int] = {}
    for url, entry in (feed_health.get("feeds") or {}).items():
        if not isinstance(entry, dict):
            continue
        if configured_feeds is not None and url not in configured_feeds:
            continue
        failures = 0
        streak_start: Optional[str] = None
        for attempt in reversed(entry.get("recent_attempts") or []):
            if not isinstance(attempt, dict):
                continue
            if attempt.get("ok", True):
                break
            failures += 1
            streak_start = attempt.get("at")
        if failures < FEED_BACKOFF_AFTER_FAILURES:
            continue
        # Failures must span real time, not just pile up: see config.
        streak_age = _iso_age_days(streak_start, now)
        last_age = _iso_age_days(entry.get("last_fetch_at"), now)
        if streak_age is None or last_age is None:
            continue
        slack = FEED_BACKOFF_SLACK_HOURS / 24
        if streak_age - last_age < FEED_BACKOFF_MIN_SPAN_DAYS - slack:
            continue
        wait = min(
            FEED_BACKOFF_BASE_DAYS * 2 ** (failures - FEED_BACKOFF_AFTER_FAILURES),
            FEED_BACKOFF_MAX_DAYS,
        )
        if last_age < wait - slack:
            skipped[url] = failures
    return skipped


def feed_health_alerts(
    feed_health: Dict[str, Any],
    configured_feeds: Optional[Collection[str]] = None,
    *,
    now: Optional[datetime] = None,
    stale_exempt: Collection[str] = FEED_HEALTH_STALE_EXEMPT,
) -> List[Dict[str, Any]]:
    """Configured feeds that have quietly died. Two distinct signals.

      - **broken**: no successful fetch in FEED_HEALTH_BROKEN_AFTER_DAYS days
        (timeout / TLS / DNS / SSRF block / non-200). The feed is unreachable.
      - **stale**: fetches fine, but no usable entry in
        FEED_HEALTH_STALE_AFTER_DAYS days. Catches a 404-served-as-HTML page, a
        moved feed, or a format change, while the generous threshold tolerates a
        genuinely quiet publisher.

    These are deliberately NOT merged into one metric. A single-metric version
    oscillated between false-positiving on quiet feeds and missing feeds whose
    entries never parse; they are different failure modes with different
    thresholds. Time-based rather than counted over recent attempts, so the
    thresholds do not depend on how many runs happen per day.

    A feed that has NEVER succeeded (or never yielded a usable entry) is aged from
    `first_seen_at` instead. Both directions matter: skipping such feeds entirely
    would mean a URL that was wrong from the day it was added could never alert,
    while treating "never" as instantly overdue would alert on every freshly added
    feed on its first run. Ageing from first sight gives a new feed the same grace
    period as an established one, and still catches a feed that was born broken.

    `configured_feeds`, when given, restricts alerting to feeds still in RSS_FEEDS
    — feed_health.json retains rows for removed feeds, which would otherwise alert
    forever.

    ``stale_exempt`` feeds skip the stale signal only. A publisher that is quiet
    by nature, and kept on purpose, would otherwise alert forever; it still
    alerts as broken if it stops answering.

    Pure: returns one dict per alerting feed and logs nothing.
    ``check_feed_health_alerts`` logs them during the run, and
    ``scripts/report_feed_health.py`` turns them into a GitHub issue.
    """
    now = now or datetime.now(timezone.utc)
    alerts: List[Dict[str, Any]] = []
    for url, entry in (feed_health.get("feeds") or {}).items():
        if configured_feeds is not None and url not in configured_feeds:
            continue
        first_seen_age = _iso_age_days(entry.get("first_seen_at"), now)
        ok_age = _iso_age_days(entry.get("last_ok_at"), now)
        accepted_age = _iso_age_days(entry.get("last_accepted_at"), now)
        # "Never" is measured from when we first saw the feed, not treated as
        # infinitely old (false alarm) or infinitely young (never alerts).
        since_ok = ok_age if ok_age is not None else first_seen_age
        since_accepted = accepted_age if accepted_age is not None else first_seen_age
        if since_ok is None or since_accepted is None:
            continue  # no reference point at all — nothing to judge

        if since_ok > FEED_HEALTH_BROKEN_AFTER_DAYS:
            detail = (
                f"no successful fetch in {since_ok:.1f} days"
                if ok_age is not None
                else f"never fetched successfully in {since_ok:.1f} days since first seen"
            )
            reason = "broken"
        elif url not in stale_exempt and since_accepted > FEED_HEALTH_STALE_AFTER_DAYS:
            detail = (
                f"no usable entry in {since_accepted:.1f} days"
                if accepted_age is not None
                else f"never produced a usable entry in {since_accepted:.1f} days since first seen"
            )
            reason = "stale"
        else:
            continue

        alerts.append({
            "url": url,
            "reason": reason,
            "detail": detail,
            "last_ok_at": entry.get("last_ok_at"),
            "last_accepted_at": entry.get("last_accepted_at"),
        })
    return alerts


def check_feed_health_alerts(
    feed_health: Dict[str, Any],
    configured_feeds: Optional[Collection[str]] = None,
    *,
    now: Optional[datetime] = None,
) -> List[str]:
    """Warn in the run log on every feed ``feed_health_alerts`` flags; return their URLs."""
    alerts = feed_health_alerts(feed_health, configured_feeds, now=now)
    for alert in alerts:
        SafeLogger.warn(
            "feed_persistently_unhealthy",
            f"Feed looks dead ({alert['reason']}); check the URL is still live",
            url=alert["url"],
            reason=alert["reason"],
            detail=alert["detail"],
            last_ok_at=alert["last_ok_at"],
            last_accepted_at=alert["last_accepted_at"],
        )
    return [alert["url"] for alert in alerts]


# ---------------------------------------------------------------------------
# Post metrics — Phase 1 Step 4 (record-on-broadcast). Step 5 will add the
# refresh + prune passes; this module already has the schema slots they
# need (metrics sub-object, posted_at) populated as zeros / None.
# ---------------------------------------------------------------------------

def load_post_metrics_strict() -> Tuple[Dict[str, Any], bool]:
    """Same Gist-first, local-fallback pattern as load_feed_health_strict.

    Same reason for the trust flag too: without it a transient Gist read
    failure presented the repo's committed post_metrics.json as current, and
    the save at the end of the run wrote that stale snapshot over the real
    history. Callers must not persist on ``trusted=False``.
    """
    from src.state_store import (
        _atomic_write_json,
        _load_gist_state_strict,
        _load_json_with_repair_strict,
    )

    default: Dict[str, Any] = {"posts": []}

    gist_data, gist_trusted = _load_gist_state_strict("post_metrics.json")
    if isinstance(gist_data, dict) and "posts" in gist_data:
        return gist_data, True
    gist_trusted = _demote_malformed_gist("post_metrics", gist_data, gist_trusted)

    data, from_file = _load_json_with_repair_strict(POST_METRICS_FILE, lambda: default)
    if isinstance(data, dict) and "posts" in data:
        return data, (from_file or gist_trusted)

    if not gist_trusted:
        SafeLogger.error(
            "post_metrics_read_untrusted",
            "Post-metrics read failed and no fallback tier had state; treating empty as UNKNOWN",
        )
        return default, False

    try:
        _atomic_write_json(POST_METRICS_FILE, default)
    except Exception as e:
        SafeLogger.warn(
            "post_metrics_repair_failed",
            "Failed to rewrite post_metrics.json with default shape",
            error_type=type(e).__name__,
            error_msg=str(e)[:200],
        )
    return default, True


def load_post_metrics() -> Dict[str, Any]:
    """``load_post_metrics_strict`` without the trust flag, for read-only callers."""
    return load_post_metrics_strict()[0]


def save_post_metrics(data: Dict[str, Any]) -> None:
    """Persist post_metrics.json; Gist first, local file as fallback."""
    from src.state_store import _atomic_write_json, _save_gist_state

    if _save_gist_state("post_metrics.json", data):
        return
    try:
        _atomic_write_json(POST_METRICS_FILE, data)
    except Exception as e:
        SafeLogger.error(
            "post_metrics_save_failed",
            "Failed to save post metrics",
            exception=e,
        )


# Track A formatting-feature helpers — pure, no I/O. Used by record_post_metric
# to enrich each row with the breakdowns Phase 2's digest will want without
# having to backfill the schema later.
_HASHTAG_RE = re.compile(r"#\w+")


def _count_emojis(text: str) -> int:
    """Count Unicode pictographs / emoji-range glyphs in ``text``.

    Heuristic: we count code points >= 0x1F000, which covers the Misc-Symbols-
    and-Pictographs / Emoticons / Transport-and-Map / Supplemental-Symbols
    blocks where post-style emojis live. Skin-tone modifiers and ZWJ glue
    code points get counted as part of the pictograph cluster they belong
    to, so a complex emoji like family-of-four reads as ~4 instead of 1.
    For relative-rate measurement (the digest's actual question) that
    over-count is acceptable — alternative would be a third-party `emoji`
    package, which is overhead we don't need yet.
    """
    return sum(1 for c in text if ord(c) >= 0x1F000)


def _bucket_time_of_day(posted_at: Optional[str]) -> Optional[str]:
    """Return ``"morning"`` for UTC hour < 12, ``"afternoon"`` otherwise.

    The morning run lands before noon UTC and the afternoon run after it in
    both summer and winter (times: daily_post.yml), so the noon-UTC split
    separates them. Returns None if posted_at is unparseable.
    """
    parsed = _parse_iso(posted_at)
    if parsed is None:
        return None
    return "morning" if parsed.hour < 12 else "afternoon"


def record_post_metric(
    post_metrics: Dict[str, Any],
    *,
    post_id: str,
    platform: str,
    mode: str,
    posted_at: str,
    content_preview: str,
    thread_position: int,
    thread_length: int = 1,
    topic: Optional[str] = None,
    source_domain: Optional[str] = None,
    pioneer_id: Optional[str] = None,
    had_image: bool = False,
    had_link_card: bool = False,
    language: Optional[str] = None,
) -> None:
    """Append a post-broadcast row to ``post_metrics`` (mutated in place).

    The ``metrics`` sub-object holds zeros until Step 5's refresh pass fills
    in live like/repost/reply counts. ``language`` is a placeholder slot —
    not currently captured at broadcast time; Phase 2 can backfill if the
    digest design needs per-language breakdown.

    Track A (Phase 1 post-pipeline enrichment) adds derived formatting
    features computed at record time: ``length_chars``, ``thread_length``,
    ``emoji_count``, ``hashtag_count``, ``question_count``, and
    ``time_of_day_bucket``. These let Phase 2's digest answer "do hashtags
    correlate with engagement?" without backfilling the schema.
    """
    posts = post_metrics.setdefault("posts", [])
    full_text = (content_preview or "").strip().replace("\n", " ")
    length_chars = len(full_text)
    preview = full_text
    if len(preview) > POST_METRICS_CONTENT_PREVIEW_MAX_CHARS:
        preview = preview[: POST_METRICS_CONTENT_PREVIEW_MAX_CHARS - 1] + "…"
    posts.append({
        "post_id": post_id,
        "platform": platform,
        "mode": mode,
        "language": language,
        "posted_at": posted_at,
        "content_preview": preview,
        "topic": topic,
        "source_domain": source_domain,
        "pioneer_id": pioneer_id,
        "had_image": bool(had_image),
        "had_link_card": bool(had_link_card),
        "thread_position": thread_position,
        "thread_length": int(thread_length) if thread_length else 1,
        "length_chars": length_chars,
        "emoji_count": _count_emojis(full_text),
        "hashtag_count": len(_HASHTAG_RE.findall(full_text)),
        "question_count": full_text.count("?"),
        "time_of_day_bucket": _bucket_time_of_day(posted_at),
        "metrics": {
            "likes": 0,
            "reposts": 0,
            "replies": 0,
            "quotes": 0,       # v4.19: Bluesky exposes quoteCount; Mastodon has no analogue (left at 0)
            "bookmarks": 0,    # v4.19: Bluesky exposes bookmarkCount; Mastodon has no analogue
            "fetched_at": None,
        },
    })


# ---------------------------------------------------------------------------
# Phase 1 Step 5 — refresh stale rows + prune old ones.
#
# Refresh policy: hit a row only when posted_at is at least
# POST_METRICS_REFRESH_FLOOR_HOURS old (skip 0–2h dead zone with no signal),
# fetched_at is None or older than POST_METRICS_REFRESH_STALE_HOURS (so each
# row gets refreshed at least once per 24h with 2 runs/day), and posted_at
# is within POST_METRICS_MAX_AGE_DAYS (don't burn API on rows about to be
# pruned). Steady-state expectation: ~10–20 API calls per run.
# ---------------------------------------------------------------------------

def _parse_iso(value: Optional[str]) -> Optional[datetime]:
    """Tolerant ISO-8601 parser; returns None on bad input.

    Handles the trailing-Z form some serialisers produce as well as
    timezone-aware ISO strings the bot writes natively.
    """
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def should_refresh(post_row: Dict[str, Any], now: datetime) -> bool:
    """Pure decision: does this row need a metrics refresh on this run?

    v4.19 (2026-05-13): rows marked ``orphaned=True`` are skipped — the
    platform has confirmed the underlying post is gone (HTTP 404 on a
    previous refresh). Re-fetching would just rack up API errors every
    run. The row stays in post_metrics.json for analysis (the at-broadcast
    metadata is still useful); it just stops being polled.
    """
    if post_row.get("orphaned"):
        return False
    posted_at = _parse_iso(post_row.get("posted_at"))
    if posted_at is None:
        return False
    age = now - posted_at
    if age < timedelta(hours=POST_METRICS_REFRESH_FLOOR_HOURS):
        return False
    if age >= timedelta(days=POST_METRICS_MAX_AGE_DAYS):
        return False
    fetched_at = _parse_iso(post_row.get("metrics", {}).get("fetched_at"))
    if fetched_at is None:
        return True
    return (now - fetched_at) >= timedelta(hours=POST_METRICS_REFRESH_STALE_HOURS)


def prune_old_metrics(post_metrics: Dict[str, Any], now: datetime) -> int:
    """Drop rows whose posted_at is older than POST_METRICS_MAX_AGE_DAYS.

    Returns the count of pruned rows. Mutates ``post_metrics`` in place.
    Rows with unparseable posted_at are kept (we'd rather hold a stale
    row than drop a real one due to a serialiser change).
    """
    posts = post_metrics.get("posts", [])
    cutoff = now - timedelta(days=POST_METRICS_MAX_AGE_DAYS)
    keep: List[Dict[str, Any]] = []
    pruned = 0
    for row in posts:
        posted_at = _parse_iso(row.get("posted_at"))
        if posted_at is not None and posted_at < cutoff:
            pruned += 1
            continue
        keep.append(row)
    post_metrics["posts"] = keep
    return pruned


def _chunked(seq: List[Any], size: int):
    for i in range(0, len(seq), size):
        yield seq[i : i + size]


async def refresh_stale_metrics(
    post_metrics: Dict[str, Any],
    bsky_client: Any,
    mastodon_client: Any,
    now: datetime,
) -> Dict[str, int]:
    """Update ``metrics`` sub-objects for rows that are due a refresh.

    Returns a small counts dict suitable for logging: ``{bluesky, mastodon,
    skipped, errors}``. Errors are caught per-platform so a Bluesky outage
    cannot block the Mastodon refresh and vice versa.
    """
    posts = post_metrics.get("posts", [])
    counts = {"bluesky": 0, "mastodon": 0, "skipped": 0, "errors": 0, "orphaned": 0}

    bsky_due: List[Dict[str, Any]] = []
    mastodon_due: List[Dict[str, Any]] = []
    for row in posts:
        if not should_refresh(row, now):
            counts["skipped"] += 1
            continue
        if row.get("platform") == "bluesky":
            bsky_due.append(row)
        elif row.get("platform") == "mastodon":
            mastodon_due.append(row)

    fetched_iso = now.isoformat()

    # ---- Bluesky: batched ≤25 URIs per call ----
    if bsky_due and bsky_client is not None:
        by_uri = {row["post_id"]: row for row in bsky_due if row.get("post_id")}
        try:
            for chunk in _chunked(list(by_uri.keys()), POST_METRICS_BLUESKY_BATCH_SIZE):
                response = await bsky_client.app.bsky.feed.get_posts({"uris": chunk})
                for entry in getattr(response, "posts", []) or []:
                    uri = getattr(entry, "uri", None)
                    row = by_uri.get(uri)
                    if row is None:
                        continue
                    # v4.19: capture quoteCount + bookmarkCount (Bluesky exposes
                    # both; we'd been throwing them away). atproto SDK snake_cases
                    # the camelCase fields → quote_count / bookmark_count.
                    row["metrics"] = {
                        "likes": int(getattr(entry, "like_count", 0) or 0),
                        "reposts": int(getattr(entry, "repost_count", 0) or 0),
                        "replies": int(getattr(entry, "reply_count", 0) or 0),
                        "quotes": int(getattr(entry, "quote_count", 0) or 0),
                        "bookmarks": int(getattr(entry, "bookmark_count", 0) or 0),
                        "fetched_at": fetched_iso,
                    }
                    counts["bluesky"] += 1
        except Exception as e:
            counts["errors"] += 1
            SafeLogger.warn(
                "post_metrics_bluesky_refresh_failed",
                "Bluesky metrics refresh raised",
                error_type=type(e).__name__,
                error_msg=str(e)[:200],
            )

    # ---- Mastodon: one call per row, in a thread to avoid blocking the loop ----
    if mastodon_due and mastodon_client is not None:
        import asyncio
        for row in mastodon_due:
            status_id = row.get("post_id")
            if not status_id:
                continue
            try:
                status = await asyncio.to_thread(mastodon_client.status, status_id)
                # v4.19: Mastodon has no quoteCount/bookmarkCount in the
                # status API surface — leave those at the row's existing
                # values (initialised to 0 by record_post_metric) so the
                # schema shape is consistent across platforms.
                existing = row.get("metrics", {})
                row["metrics"] = {
                    "likes": int(status.get("favourites_count", 0) or 0),
                    "reposts": int(status.get("reblogs_count", 0) or 0),
                    "replies": int(status.get("replies_count", 0) or 0),
                    "quotes": int(existing.get("quotes", 0) or 0),
                    "bookmarks": int(existing.get("bookmarks", 0) or 0),
                    "fetched_at": fetched_iso,
                }
                counts["mastodon"] += 1
            except Exception as e:
                # v4.19 (2026-05-13): detect 404 specifically and mark the
                # row orphaned so should_refresh skips it on future runs.
                # MastodonNotFoundError is the typed exception; we also
                # fall through to a stringly-typed check in case the SDK
                # changes the error type. Logging level stays warn here
                # because the row is still queryable; the per-row failure
                # isn't itself a workflow-failing event.
                msg = str(e)
                is_404 = (
                    type(e).__name__ == "MastodonNotFoundError"
                    or "404" in msg
                    or "Not Found" in msg
                )
                if is_404:
                    row["orphaned"] = True
                    counts["orphaned"] += 1
                    SafeLogger.info(
                        "post_metrics_row_orphaned",
                        "Mastodon status not found; marking row orphaned (will skip future refreshes)",
                        status_id=status_id,
                        platform="mastodon",
                    )
                else:
                    counts["errors"] += 1
                    SafeLogger.warn(
                        "post_metrics_mastodon_refresh_failed",
                        "Mastodon metrics refresh raised",
                        error_type=type(e).__name__,
                        error_msg=msg[:200],
                        status_id=status_id,
                    )

    return counts


# ---------------------------------------------------------------------------
# Growth telemetry (2026-05-08) — per-run follower-count snapshots.
#
# Until 2026-05-08 the bot measured per-post engagement (likes/reposts/replies)
# but had no telemetry on the actual Option 1 success metric: follower count.
# Each run appends one snapshot per platform to growth.json so the weekly
# delta becomes visible without reading the platforms' UIs.
#
# Schema is intentionally append-only and uncapped; at 2 runs/day × 2 platforms
# the file grows ~4 rows/day, which is fine indefinitely. Trim/prune logic can
# be added if it ever matters.
# ---------------------------------------------------------------------------

def load_growth_strict() -> Tuple[Dict[str, Any], bool]:
    """Load growth.json, with the same trust flag as load_feed_health_strict.

    The external scan named the feed-health and post-metrics loaders; this one
    had the identical shape and the identical consequence (a transient Gist
    read failure presenting the repo's committed copy as current, then saved
    back over the real series), so it gets the identical fix.
    """
    from src.state_store import (
        _atomic_write_json,
        _load_gist_state_strict,
        _load_json_with_repair_strict,
    )

    default: Dict[str, Any] = {"snapshots": []}

    gist_data, gist_trusted = _load_gist_state_strict("growth.json")
    if isinstance(gist_data, dict) and "snapshots" in gist_data:
        return gist_data, True
    gist_trusted = _demote_malformed_gist("growth", gist_data, gist_trusted)

    data, from_file = _load_json_with_repair_strict(GROWTH_FILE, lambda: default)
    if isinstance(data, dict) and "snapshots" in data:
        return data, (from_file or gist_trusted)

    if not gist_trusted:
        SafeLogger.error(
            "growth_read_untrusted",
            "Growth read failed and no fallback tier had state; treating empty as UNKNOWN",
        )
        return default, False

    try:
        _atomic_write_json(GROWTH_FILE, default)
    except Exception as e:
        SafeLogger.warn(
            "growth_repair_failed",
            "Failed to rewrite growth.json with default shape",
            error_type=type(e).__name__,
            error_msg=str(e)[:200],
        )
    return default, True


def load_growth() -> Dict[str, Any]:
    """``load_growth_strict`` without the trust flag, for read-only callers."""
    return load_growth_strict()[0]


def save_growth(data: Dict[str, Any]) -> None:
    """Persist growth.json; Gist first, local file as fallback."""
    from src.state_store import _atomic_write_json, _save_gist_state

    if _save_gist_state("growth.json", data):
        return
    try:
        _atomic_write_json(GROWTH_FILE, data)
    except Exception as e:
        SafeLogger.error(
            "growth_save_failed",
            "Failed to save growth snapshot",
            exception=e,
        )


def record_follower_snapshot(
    growth: Dict[str, Any],
    *,
    platform: str,
    followers_count: int,
    follows_count: Optional[int] = None,
    posts_count: Optional[int] = None,
    snapshot_at: Optional[str] = None,
) -> None:
    """Append a follower-count snapshot. Mutates ``growth`` in place.

    ``follows_count`` and ``posts_count`` are captured when the platform's
    API exposes them in the same call — purely informational, not required.
    The weekly delta in ``followers_count`` is the Option 1 success metric.
    """
    snapshots = growth.setdefault("snapshots", [])
    snapshots.append({
        "at": snapshot_at or _now_iso(),
        "platform": platform,
        "followers": int(followers_count),
        "follows": int(follows_count) if follows_count is not None else None,
        "posts": int(posts_count) if posts_count is not None else None,
    })
