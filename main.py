import sys
import os
import asyncio
import random
import uuid
import re
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Tuple
from dotenv import load_dotenv

# Internal Imports
from src.config import (
    THREAD_PAUSE_PROFILES, DEFAULT_THREAD_PAUSE_PROFILE,
    IMAGE_GENERATION_PROBABILITY, GEMINI_MODEL_PRIORITY, Mode,
    ANTHROPIC_MODELS, ANTHROPIC_CHAIN_POSITION,
    RECENT_TOPICS_WINDOW, SEEN_LINKS_WINDOW, OWN_POST_HISTORY_DAYS,
)
from src.utils import get_link_metadata, compress_image, is_usable_image
from src.state_store import (
    load_seen_articles, update_seen_articles, prune_mode_topic_history,
    reserve_broadcast, reserved_links, settle_broadcast,
)
from src.news import fetch_news
from src.net_safety import canonical_url
from src.llm import compose_model_chain
from src.agents import (
    generate_content, generate_post_image,
    filter_available_models, select_pioneer_topic, redraw_pioneer_topic, pioneer_card_post, generate_mastodon_tags,
)
from src.broadcasters import post_to_bluesky, post_to_mastodon
from src.logger import SafeLogger
from src.settings import Settings, SettingsValidationError
from src.bluesky_session import load_or_login

load_dotenv()


# Curator fallback images may reflect the code-owned category, never the feed
# headline or generated post.  A publisher can influence which finite category
# wins, but cannot turn its title into a second prompt for the image model.
_CURATOR_FALLBACK_VISUAL_TOPICS = {
    "LLMs": "abstract language-model systems and connected computing modules",
    "Vision/Robot": "abstract robotics and computer-vision systems",
    "Compute/HW": "abstract computer hardware, chips and data-center systems",
    "Policy/Society": "abstract technology governance with balanced geometric structures",
    "Science/Health": "abstract scientific computing and research systems",
    "Security": "abstract cybersecurity defenses and network systems",
    "Infrastructure": "abstract cloud infrastructure and distributed systems",
    "Open Source": "abstract open-source software components fitting together",
    "Markets": "abstract technology industry ecosystems and connected organizations",
    "General": "abstract modern computing systems and connected components",
}
_CURATOR_FALLBACK_VISUAL_DEFAULT = _CURATOR_FALLBACK_VISUAL_TOPICS["General"]


@dataclass(frozen=True)
class ModeSelectionPayload:
    mode: Mode
    current_hour_utc: int


@dataclass(frozen=True)
class ContentPrepPayload:
    mode: Mode
    seen_data: Dict[str, Any]
    news_items: List[Dict[str, Any]]
    link_meta: Optional[Dict[str, Any]]
    bsky_client: Any
    recent_posts: List[str]
    pioneer_entry: Optional[Dict[str, Any]] = None
    source_domain: Optional[str] = None  # derived from news_items[0]['link']


@dataclass(frozen=True)
class BroadcastPayload:
    mode: Mode
    seen_data: Dict[str, Any]
    news_items: List[Dict[str, Any]]
    content_list: List[str]
    chosen_topic: str
    thread_pause_profile: str
    bsky_broadcast_client: Any
    pioneer_entry: Optional[Dict[str, Any]] = None
    # Why a run that posted nothing posted nothing (#362). Empty when it posted.
    skipped_reason: str = ""
    bsky_sent_uris: List[str] = field(default_factory=list)
    mastodon_sent_ids: List[str] = field(default_factory=list)
    # What each platform actually put on the wire, index-aligned with the
    # sent-id lists above. Mastodon appends discovery tags to the root post
    # (v4.26), so content_list is no longer a faithful record of the Mastodon
    # copy — the metrics rows read these instead.
    bsky_delivered_texts: List[str] = field(default_factory=list)
    mastodon_delivered_texts: List[str] = field(default_factory=list)
    metrics_context: Dict[str, Any] = field(default_factory=dict)
    # The topic category of the item the Curator actually wrote about, resolved
    # here rather than re-derived downstream. persistence_stage used to read
    # news_items[0]'s category, which is wrong whenever the model picks a
    # non-top item — the same drift that #51 fixed for the link card but not
    # for the topic memory. Resolve once, pass the answer.
    posted_topic_category: Optional[str] = None
    # The link of the item the Curator actually wrote about, resolved in the same
    # place as the category above so the two can never disagree. persistence_stage
    # marks only this one seen: the other candidates were fetched, not published,
    # and suppressing them throws away stories that never ran.
    posted_link: Optional[str] = None


@dataclass(frozen=True)
class AutomationPayload:
    mode: Mode
    seen_data: Dict[str, Any]
    news_items: List[Dict[str, Any]]
    pioneer_entry: Optional[Dict[str, Any]] = None
    chosen_topic: Optional[str] = None
    # Did anything actually reach a platform this run? persistence_stage gates
    # every post-dependent cooldown on this: without it, a run that exhausted
    # the model chain or failed both broadcasts still recorded topics and burned
    # Pioneer cooldowns for a post that never existed.
    delivered: bool = False
    posted_topic_category: Optional[str] = None
    posted_link: Optional[str] = None


async def get_recent_posts(client, handle: str) -> List[str]:
    """The bot's own top-level posts from the last OWN_POST_HISTORY_DAYS, newest first.

    Was the last 10 feed items, about five days, so a subject that came round
    again could not see its own previous take and came out near-verbatim
    (#270). Reposts and thread continuations are left out: what the model must
    not repeat is the subject a post opens with.
    """
    try:
        response = await client.app.bsky.feed.get_author_feed(
            {"actor": handle, "limit": 100, "filter": "posts_no_replies"}
        )
        cutoff = datetime.now(timezone.utc) - timedelta(days=OWN_POST_HISTORY_DAYS)
        posts = []
        for p in response.feed:
            record = p.post.record
            if getattr(p, "reason", None) or getattr(record, "reply", None) or not hasattr(record, "text"):
                continue
            try:
                created = datetime.fromisoformat(str(record.created_at).replace("Z", "+00:00"))
            except (ValueError, AttributeError):
                continue
            if created >= cutoff:
                posts.append(record.text)
        return posts
    except Exception as e:
        SafeLogger.error("recent_posts_fetch_failed", "Failed to fetch recent posts", exception=e, platform="bluesky")
        return []

async def apply_humanized_post_delay(settings: Settings):
    """Inject pre-post timing jitter so runs are less clock-perfect."""
    if settings.platform.post_jitter_max_seconds <= 0:
        return
    lower = max(0, settings.platform.post_jitter_min_seconds)
    upper = max(lower, settings.platform.post_jitter_max_seconds)
    wait_seconds = random.randint(lower, upper)
    if wait_seconds == 0:
        return
    SafeLogger.info("post_delay_applied", "Humanized delay before posting", attempt=1, platform="system", wait_seconds=wait_seconds)
    await asyncio.sleep(wait_seconds)

def load_settings_or_exit() -> Settings:
    try:
        return Settings.from_env()
    except SettingsValidationError as exc:
        SafeLogger.error("settings_validation_failed", "Configuration error", exception=exc, platform="system")
        invalid_variables = sorted(set(re.findall(r"\b[A-Z][A-Z0-9_]+\b", str(exc))))
        if invalid_variables:
            print(f"Configuration error: {exc} (invalid: {', '.join(invalid_variables)})")
        else:
            print(f"Configuration error: {exc}")
        sys.exit(1)


async def mode_selection_stage() -> ModeSelectionPayload:
    now = datetime.now(timezone.utc)
    current_hour = now.hour
    if current_hour < 11:
        mode = Mode.CURATOR
    else:
        # The afternoon alternates Mentor and Strategist (2026-10-20).
        #
        # It was hardwired to Mentor, which made STRATEGIST unreachable on a
        # schedule: it fired only as a morning degradation when the news volume
        # was too low (see content_prep_stage). So SECONDARY_TOPICS sat unused
        # in production and every afternoon drew from MENTOR_TOPICS alone.
        # Over 2026-09-01..10-20 that produced 37 posts from 12 topics —
        # migrations and documentation five times each, code-review dynamics
        # three — which is the recurrence a reader notices.
        #
        # Day parity rather than stored state: it alternates exactly, needs no
        # new field in the Gist, and a missed or re-run day cannot desynchronise
        # it. The two modes share SYSTEM_INSTRUCTIONS_MENTOR and the same
        # persona variants, so this widens the topic pool without touching the
        # voice — only the closing task line differs (Strategist asks for the
        # longer-horizon take).
        mode = Mode.MENTOR if now.toordinal() % 2 == 0 else Mode.STRATEGIST
    # FORCE_MODE (workflow_dispatch input) pins the mode: the morning cron job
    # passes curator (#265), and manual runs use it for validation. Blank or
    # invalid keeps the hour-based selection, which the afternoon job relies on.
    forced = os.environ.get("FORCE_MODE", "").strip().lower()
    if forced in (Mode.CURATOR, Mode.MENTOR, Mode.STRATEGIST):
        mode = Mode(forced)
        SafeLogger.info("mode_forced", "Mode overridden by FORCE_MODE", mode=mode)
    SafeLogger.configure(mode=mode)
    SafeLogger.info("mode_selected", "Execution mode selected", mode=mode)
    return ModeSelectionPayload(mode=mode, current_hour_utc=current_hour)


async def content_prep_stage(mode_payload: ModeSelectionPayload, creds: Any) -> ContentPrepPayload:
    mode = mode_payload.mode
    seen_data = load_seen_articles()

    news_items: List[Dict[str, Any]] = []
    link_meta = None
    source_domain: Optional[str] = None
    if mode == Mode.CURATOR:
        # A live reservation counts as already-seen. Without this the whole
        # pre-broadcast claim is inert: the next run would re-select the story a
        # crashed run had already claimed, which is the repost the reservation
        # exists to prevent.
        news_items = await fetch_news(
            seen_data["links"] + reserved_links(seen_data), seen_data["recent_topics"]
        )
        if len(news_items) < 3:
            SafeLogger.warn("news_volume_low", "Low high-signal news volume, shifting mode", mode=mode, selected_items=len(news_items))
            mode = Mode.STRATEGIST
            SafeLogger.configure(mode=mode)

    # The afternoon starts from the day's material, not from a list (plan 2027,
    # move 1, #270). In order: a Pioneer entry (its anniversary, or the
    # probability roll), then the news the morning did not use, and only when
    # both come up empty a fallback list topic. Mentor or Strategist chooses
    # the angle; the material is the subject.
    pioneer_entry = None
    if mode != Mode.CURATOR:
        pioneer_entry = select_pioneer_topic(seen_data)
        if pioneer_entry:
            news_items = []
        elif not news_items and mode_payload.mode != Mode.CURATOR:
            # Not on a morning that already fell back for lack of news: the
            # same feeds would only come back empty again.
            news_items = await fetch_news(
                seen_data["links"] + reserved_links(seen_data), seen_data["recent_topics"]
            )
        SafeLogger.info(
            "afternoon_source",
            "Afternoon subject source chosen",
            source="pioneer" if pioneer_entry else ("news" if news_items else "topic_list"),
            news_items=len(news_items),
        )

    if news_items:
        # Sage 4.5: Scrape metadata for the top item for 'Rich Link Previews'
        link_meta = await get_link_metadata(news_items[0]['link'])
        # (The no-thumbnail fallback image is applied later, in
        # broadcasting_stage, once the model's chosen link is known — see
        # _apply_curator_fallback_image.)
        # Derive the publisher domain for post-metrics attribution.
        try:
            from urllib.parse import urlparse
            source_domain = (urlparse(news_items[0]['link']).netloc or None)
        except Exception:
            source_domain = None

    from atproto import AsyncClient
    bsky_client = None
    recent_posts = []
    try:
        bsky_client = AsyncClient()
        await load_or_login(bsky_client, creds.bluesky_username, creds.bluesky_password)
        recent_posts = await get_recent_posts(bsky_client, creds.bluesky_username)
    except Exception as exc:
        bsky_client = None
        SafeLogger.error(
            "bluesky_preflight_failed",
            "Bluesky preflight failed; continuing with fallback context",
            platform="bluesky",
            error_type=type(exc).__name__,
            fallback_recent_posts_count=0,
        )

    return ContentPrepPayload(
        mode=mode,
        seen_data=seen_data,
        news_items=news_items,
        link_meta=link_meta,
        bsky_client=bsky_client,
        recent_posts=recent_posts,
        pioneer_entry=pioneer_entry,
        source_domain=source_domain,
    )


async def _apply_curator_fallback_image(
    link_meta: Optional[Dict[str, Any]], api_key: str, topic_category: Optional[str]
) -> Optional[bytes]:
    """Give a Curator link card a picture when the article has no OG thumbnail:
    generate an image from a code-owned topic taxonomy and set it as the card image
    (compressed to fit Bluesky's blob limit). Mutates ``link_meta`` in place and
    returns the generated bytes so the caller can attach the same image to
    Mastodon, which unfurls the URL itself and does not use the Bluesky card
    thumb. Returns None — a thumbnail-free card, never a crash — if the card
    already has a thumbnail, generation returns nothing, or compression fails.

    The feed headline is deliberately not accepted as a prompt.  It is
    publisher-controlled and would otherwise cross a second model boundary
    after influencing the post writer.
    """
    if not link_meta or link_meta.get("image_data"):
        return None
    visual_topic = _CURATOR_FALLBACK_VISUAL_TOPICS.get(
        topic_category or "", _CURATOR_FALLBACK_VISUAL_DEFAULT,
    )
    generated = await generate_post_image(api_key, visual_topic)
    if not generated:
        SafeLogger.warn("curator_fallback_image_absent",
                        "Article had no thumbnail and fallback generation returned nothing",
                        topic_category=topic_category or "General")
        return None
    try:
        compressed = compress_image(generated)
    except Exception as exc:
        SafeLogger.warn("curator_fallback_image_compress_failed",
                        "Fallback image could not be compressed; shipping a thumbnail-free card",
                        topic_category=topic_category or "General", error_type=type(exc).__name__,
                        error_msg=str(exc)[:200])
        return None
    # compress_image returns the ORIGINAL bytes when Pillow cannot open/shrink
    # them, so validate before shipping — otherwise both platform uploads reject
    # invalid media while we'd log success and record had_image=true.
    if not is_usable_image(compressed):
        SafeLogger.warn("curator_fallback_image_unusable",
                        "Generated fallback image did not validate; shipping a thumbnail-free card",
                        topic_category=topic_category or "General")
        return None
    link_meta["image_data"] = compressed
    SafeLogger.info("curator_fallback_image",
                    "Article had no thumbnail; generated a fallback link-card image",
                    topic_category=topic_category or "General", image_bytes=len(compressed))
    return compressed


def _should_attempt_image(from_news: bool, force_image: bool) -> bool:
    """Whether to generate a post image. Never for a post written from a news
    item (it uses a link card, and on Bluesky an image would replace the card);
    always when FORCE_IMAGE is set (deterministic validation); otherwise at the
    configured probability."""
    if from_news:
        return False
    return force_image or random.random() < IMAGE_GENERATION_PROBABILITY


def _platform_attempted(scheduled: bool, result: Any) -> bool:
    """Did this platform get as far as its first send?

    Reads ``BroadcastResult.attempted``, with two cases the result cannot carry:
    a platform whose task was never scheduled at all (no Bluesky session) did not
    try, and a task that raised has no result to read — which is ambiguous, since
    it may have raised after something reached the wire, so it counts as tried.

    Only the reservation uses this, to tell "nothing tried" from "tried and no id
    came back". Everything else downstream reads the sent-id lists, where an
    empty list means the same thing either way.
    """
    if not scheduled:
        return False
    if result is None:
        return True
    return bool(getattr(result, "attempted", True))


def _should_attempt_curator_fallback_image(force_image: bool) -> bool:
    """Whether to generate a fallback card image for a thumbnail-less Curator post.

    A different visual from the Mentor/Strategist post image (this one becomes the
    link-card thumbnail), but governed by the same IMAGE_GENERATION_PROBABILITY so
    the cadence-variety setting covers the whole feed. Curator is the morning
    scheduled mode; gating only the afternoon post would halve the intended
    text-only rate."""
    return force_image or random.random() < IMAGE_GENERATION_PROBABILITY


async def broadcasting_stage(content_prep: ContentPrepPayload, settings: Settings, creds: Any, active_models: Optional[List[str]] = None) -> BroadcastPayload:
    mode = content_prep.mode
    news_items = content_prep.news_items
    link_meta = content_prep.link_meta
    source_domain = content_prep.source_domain

    async def _generate(prep: ContentPrepPayload) -> Tuple[List[str], str, Optional[str]]:
        return await generate_content(
            creds.gemini_api_key,
            prep.recent_posts,
            mode=mode,
            news_items=news_items,
            model_priority=active_models,
            pioneer_entry=prep.pioneer_entry,
            # Only this mode's topics from the last 30 days are on cooldown.
            recent_mode_topics=[
                h["topic"]
                for h in prune_mode_topic_history(prep.seen_data.get("mode_topic_history"))
                if h["mode"] == mode
            ],
            anthropic_api_key=creds.anthropic_api_key,
        )

    content_list, chosen_topic, chosen_link = await _generate(content_prep)

    # #374: one unlucky Pioneer card should not cost the whole slot. Nothing has
    # been broadcast or reserved yet, so a second card is safe; one redraw, never a
    # loop. Rebinding content_prep makes every later read see the second card.
    if not content_list and content_prep.pioneer_entry:
        failed_id = content_prep.pioneer_entry["entry"]["id"]
        redraw = redraw_pioneer_topic(content_prep.seen_data, failed_id)
        if redraw:
            SafeLogger.warn(
                "pioneer_redraw",
                "First Pioneer card produced no post; trying one other",
                failed_id=failed_id,
                new_id=redraw["entry"]["id"],
            )
            content_prep = replace(content_prep, pioneer_entry=redraw)
            content_list, chosen_topic, chosen_link = await _generate(content_prep)

    # #374: still nothing, so the card itself is the post. Writers can rarely
    # restate a short card without copying it or adding to it.
    if not content_list and content_prep.pioneer_entry:
        content_list = pioneer_card_post(content_prep.pioneer_entry)
        if content_list:
            SafeLogger.warn(
                "pioneer_card_posted",
                "No draft passed; posting the Pioneer card as written",
                entry_id=content_prep.pioneer_entry["entry"]["id"],
            )

    # v4.18: if generate_content returned no content (all models exhausted),
    # skip the broadcast entirely. Same philosophy as v4.15.3's
    # broadcast_invariant_violated: missing one run beats posting garbage.
    # The capture / automation / persistence stages downstream all handle
    # empty sent_uris cleanly.
    if not content_list:
        SafeLogger.warn(
            "broadcast_skipped_no_content",
            "Skipping broadcast — no content was generated for this run",
            platform="multi",
            mode=mode,
            topic=chosen_topic,
        )
        return BroadcastPayload(
            mode=mode,
            seen_data=content_prep.seen_data,
            news_items=news_items,
            content_list=[],
            chosen_topic=chosen_topic,
            thread_pause_profile=DEFAULT_THREAD_PAUSE_PROFILE,
            bsky_broadcast_client=content_prep.bsky_client,
            pioneer_entry=content_prep.pioneer_entry,
            skipped_reason="no draft passed the checks, or no model answered",
        )

    # v4.21: align the link card + attribution with the item the model
    # actually wrote about. The Curator task invites picking the most
    # interesting item, not the top-scored one; content_prep pre-fetched
    # link_meta from news_items[0], so a non-top pick would otherwise ship a
    # card pointing at a different article. generate_content returns the
    # chosen URL; only refetch when it differs from the pre-fetched top item.
    posted_topic_category: Optional[str] = None
    posted_link: Optional[str] = None
    # A post written from a news item (the Curator, or an afternoon that took
    # the day's unused news) carries that item's link card and claims its URL.
    if news_items:
        chosen_item = next(
            (i for i in news_items if chosen_link and i.get("link") == chosen_link), None,
        )
        if chosen_item is None:
            # generate_content enforces this too. Keep the broadcaster boundary
            # fail-closed so a future caller or refactor cannot pair arbitrary
            # prose with the top candidate's trusted card.
            SafeLogger.warn(
                "broadcast_skipped_source_mismatch",
                "Skipping broadcast — generated source does not match an offered item",
                platform="multi",
                mode=mode,
                chosen_link=str(chosen_link)[:200],
            )
            return BroadcastPayload(
                mode=mode,
                seen_data=content_prep.seen_data,
                news_items=news_items,
                content_list=[],
                chosen_topic=chosen_topic,
                thread_pause_profile=DEFAULT_THREAD_PAUSE_PROFILE,
                bsky_broadcast_client=content_prep.bsky_client,
                pioneer_entry=content_prep.pioneer_entry,
                skipped_reason="the post's source is not an item that was offered",
            )

        assert chosen_link is not None
        if chosen_link != news_items[0]["link"]:
            link_meta = await get_link_metadata(chosen_link)
            SafeLogger.info(
                "curator_link_realigned",
                "Link card aligned to the item the model wrote about",
                chosen_link=chosen_link,
            )
        from urllib.parse import urlparse
        try:
            source_domain = urlparse(chosen_link).netloc or None
        except Exception:
            source_domain = None

        # Resolve the category and seen-link from the same selected item as the
        # card, so downstream metrics and persistence cannot drift from it.
        posted_topic_category = chosen_item.get("detected_topic")
        posted_link = chosen_item.get("link")

    # FORCE_IMAGE=1 (workflow_dispatch input) always attempts an image, for
    # deterministic end-to-end validation of the image path; otherwise the
    # configured probability applies. Read before the Curator branch below because
    # both image paths are gated by it.
    force_image = os.environ.get("FORCE_IMAGE", "").strip() == "1"

    # Fallback visual on the FINAL Curator card (after any link realignment):
    # generate an image when the chosen article has no OG thumbnail. Gated by the
    # same IMAGE_GENERATION_PROBABILITY as the Mentor/Strategist post image —
    # Curator is one of the two scheduled daily modes, so leaving it ungated meant
    # the 0.85 cadence-variety setting only reached half the feed.
    curator_fallback_image = None
    if news_items and _should_attempt_curator_fallback_image(force_image):
        curator_fallback_image = await _apply_curator_fallback_image(
            link_meta, creds.gemini_api_key, posted_topic_category)

    # Generate image for non-Curator modes at configured probability.
    # Pass the finished thread so _craft_visual_prompt can tailor the Imagen prompt.
    image_bytes = None
    if _should_attempt_image(bool(news_items), force_image):
        SafeLogger.info("image_requested", "Attempting post image",
                        mode=mode, forced=force_image, topic=chosen_topic)
        image_bytes = await generate_post_image(
            creds.gemini_api_key, chosen_topic, thread_posts=content_list
        )
        # Previously invisible: an image that failed or came back empty left no
        # trace, so a silent regression could run for days (it did — 2026-08).
        if image_bytes:
            SafeLogger.info("image_generated", "Post image ready",
                            mode=mode, image_bytes=len(image_bytes))
        else:
            SafeLogger.warn("image_absent",
                            "Image branch entered but no image was produced",
                            mode=mode, topic=chosen_topic)

    thread_pause_profile = random.choice(list(THREAD_PAUSE_PROFILES.keys())) if THREAD_PAUSE_PROFILES else DEFAULT_THREAD_PAUSE_PROFILE
    await apply_humanized_post_delay(settings)

    # Reuse the preflight client; only create a new session if preflight failed
    bsky_client = content_prep.bsky_client
    if bsky_client is None:
        from atproto import AsyncClient
        try:
            bsky_client = AsyncClient()
            await load_or_login(bsky_client, creds.bluesky_username, creds.bluesky_password)
        except Exception as exc:
            SafeLogger.error(
                "bluesky_broadcast_login_failed",
                "Bluesky login for broadcast failed",
                exception=exc,
                platform="bluesky",
            )
            bsky_client = None

    # Claim the story before anything goes on the wire. persistence_stage writes
    # the dedup entry only after delivery, so a run that posted and then died
    # left the post live and unrecorded, and the next run could select and post
    # it again. Reserved here rather than earlier in the stage so a crash during
    # image generation does not leave a claim on a story that never reached the
    # broadcast at all.
    #
    # Only a post written from a news item has a URL to claim; the other
    # afternoon posts dedup on mode_topic_history, a topic memory.
    if posted_link and not reserve_broadcast(posted_link):
        SafeLogger.error(
            "broadcast_aborted_unreserved",
            "Story could not be reserved; skipping the broadcast rather than posting unrecorded",
            platform="multi",
            mode=mode,
            topic=chosen_topic,
            reserved_link=posted_link,
        )
        return BroadcastPayload(
            mode=mode,
            seen_data=content_prep.seen_data,
            news_items=news_items,
            content_list=[],
            chosen_topic=chosen_topic,
            thread_pause_profile=thread_pause_profile,
            bsky_broadcast_client=bsky_client,
            pioneer_entry=content_prep.pioneer_entry,
            skipped_reason="the story could not be reserved",
        )

    SafeLogger.info("broadcast_started", "Initiating concurrent delivery", platform="multi")

    broadcast_tasks = []
    if bsky_client is not None:
        broadcast_tasks.append(post_to_bluesky(
            bsky_client, content_list, link_meta,
            image_bytes=image_bytes,
            thread_pause_profile=thread_pause_profile
        ))
    else:
        SafeLogger.error(
            "bluesky_broadcast_skipped",
            "Bluesky broadcast skipped — no authenticated client available",
            platform="bluesky",
        )
    # Mastodon-only discovery tags (v4.26): named per-post by a small model
    # call that reads the finished text, so they describe THIS post rather
    # than its category. Best-effort — [] on any failure, and the post
    # ships untagged. The Bluesky copy never gets tags.
    #
    # Tagging is awaited INSIDE the Mastodon coroutine, not before the
    # gather below. Awaiting it here delayed both platforms — Bluesky sat
    # waiting on a decoration it never receives, for up to the tag budget
    # (Codex review, 2026-09-09). Now the two broadcasts start together and
    # only the Mastodon side pays for its own tags.
    async def _tag_and_post_mastodon():
        # No Mastodon token means post_to_mastodon returns immediately
        # without posting, so tagging first would spend two Gemini calls
        # and up to the full budget for a platform that is switched off.
        # The guard was lost when tagging moved inside this coroutine
        # (Codex review, 2026-09-09); production sets the token, but a
        # Bluesky-only run should not pay for Mastodon.
        tags: List[str] = []
        if creds.mastodon_access_token:
            tags = await generate_mastodon_tags(
                creds.gemini_api_key, content_list,
                model_priority=active_models,
                # The tag pass is handed the ACTIVE chain, so once that chain
                # can start with a claude-* model it needs that key too. Without
                # this the dispatch called generate_anthropic(None, ...), which
                # raises, and every Mastodon post shipped untagged (#187).
                anthropic_api_key=creds.anthropic_api_key,
            )
        return await post_to_mastodon(
            creds.mastodon_access_token, creds.mastodon_api_base_url,
            content_list,
            # Curator has no post image, but if we generated a fallback for
            # the (Bluesky) card, attach it to Mastodon too so both
            # platforms show it.
            image_bytes=image_bytes or curator_fallback_image,
            thread_pause_profile=thread_pause_profile,
            tags=tags,
            # The same link the Bluesky card carries. Bluesky shows it as a card;
            # Mastodon only gets it if it is in the text, and the model usually
            # leaves it out (4 of the last 5 Curator posts, measured 2026-09-10).
            source_url=link_meta.get("url") if link_meta else None,
        )

    broadcast_tasks.append(_tag_and_post_mastodon())

    results = await asyncio.gather(*broadcast_tasks, return_exceptions=True)
    for r in results:
        if isinstance(r, Exception):
            SafeLogger.error("broadcast_task_failed", "Broadcast task failed", exception=r, platform="multi")

    # Unpack BroadcastResult per platform. The results list order mirrors the
    # order we appended tasks above: Bluesky first (if client available), then
    # Mastodon. Missing Bluesky task shifts Mastodon to index 0.
    bsky_result = None
    mastodon_result = None
    # gather(return_exceptions=True) yields BaseException instances (e.g. a
    # CancelledError, which is not an Exception subclass), so guard on
    # BaseException — a bare Exception check would let one through to the
    # .client/.sent_uris access below.
    if bsky_client is not None:
        bsky_raw = results[0]
        if not isinstance(bsky_raw, BaseException):
            bsky_result = bsky_raw
        mastodon_raw = results[1] if len(results) > 1 else None
    else:
        mastodon_raw = results[0] if results else None
    if mastodon_raw is not None and not isinstance(mastodon_raw, BaseException):
        mastodon_result = mastodon_raw

    bsky_broadcast_client = (
        bsky_result.client if bsky_result is not None else content_prep.bsky_client
    )
    bsky_sent_uris = list(bsky_result.sent_uris) if bsky_result is not None else []
    mastodon_sent_ids = list(mastodon_result.sent_uris) if mastodon_result is not None else []
    bsky_delivered_texts = (
        list(bsky_result.delivered_texts) if bsky_result is not None else []
    )
    mastodon_delivered_texts = (
        list(mastodon_result.delivered_texts) if mastodon_result is not None else []
    )

    # Settle the claim as soon as the platforms have answered, before the metrics
    # and automation stages get a chance to hang. Either platform returning an id
    # means the post is public — a partially delivered thread included — so the
    # claim becomes an ordinary seen-link. A run where a platform TRIED and
    # nothing came back keeps its claim as "uncertain" rather than clearing it: a
    # send that landed and lost its response is indistinguishable from one that
    # never landed, and of the two readings only the suppressing one is safe.
    #
    # A run where nothing tried is the third case and releases the claim. Holding
    # it would suppress a story that definitively never reached a platform, for
    # nothing, indefinitely (see src/state_store.py).
    if posted_link:
        settle_broadcast(
            posted_link,
            delivered=bool(bsky_sent_uris or mastodon_sent_ids),
            attempted=(
                _platform_attempted(bsky_client is not None, bsky_result)
                or _platform_attempted(True, mastodon_result)
            ),
        )

    # Step 4: assemble the per-post metadata that capture_post_metrics_stage
    # writes alongside each sent URI. Built once here because the values are
    # stable across all posts in the thread.
    pioneer_id = None
    if content_prep.pioneer_entry:
        pioneer_id = content_prep.pioneer_entry.get("entry", {}).get("id")
    metrics_context: Dict[str, Any] = {
        "mode": mode,
        "topic": chosen_topic,
        "source_domain": source_domain,
        "pioneer_id": pioneer_id,
        # Count the Curator fallback image too — it ships on both platforms
        # (Bluesky card thumb + Mastodon media), so had_image must reflect it or
        # visual-engagement analysis under-counts Curator posts.
        "had_image": (image_bytes is not None) or (curator_fallback_image is not None),
        "had_link_card": link_meta is not None,
    }

    return BroadcastPayload(
        mode=mode,
        seen_data=content_prep.seen_data,
        news_items=news_items,
        content_list=content_list,
        chosen_topic=chosen_topic,
        thread_pause_profile=thread_pause_profile,
        bsky_broadcast_client=bsky_broadcast_client,
        pioneer_entry=content_prep.pioneer_entry,
        bsky_sent_uris=bsky_sent_uris,
        mastodon_sent_ids=mastodon_sent_ids,
        bsky_delivered_texts=bsky_delivered_texts,
        mastodon_delivered_texts=mastodon_delivered_texts,
        metrics_context=metrics_context,
        posted_topic_category=posted_topic_category,
        posted_link=posted_link,
    )


async def capture_post_metrics_stage(broadcast: BroadcastPayload, creds: Any) -> None:
    """Phase 1 Step 4 + Step 5: record-on-broadcast, refresh stale rows, prune.

    Single I/O cycle: load → record new rows from this run → refresh stale
    rows from prior runs → prune rows older than POST_METRICS_MAX_AGE_DAYS
    → save. Each phase is independently swallowed so a refresh API hiccup
    cannot break the recording, etc.

    The Mastodon client is instantiated lazily here (no broadcast token
    needed) so the stage can hit either platform's read API without
    depending on broadcast credentials being threaded further upstream.
    """
    try:
        from src.metrics import (
            load_post_metrics_strict,
            prune_old_metrics,
            record_post_metric,
            refresh_stale_metrics,
            save_post_metrics,
        )
        post_metrics, post_metrics_trusted = load_post_metrics_strict()
        ctx = broadcast.metrics_context or {}
        now = datetime.now(timezone.utc)
        posted_at = now.isoformat()

        # ---- Capture: new rows from this run ----
        # thread_length is recorded per-platform: a Bluesky thread of 3 and a
        # Mastodon thread of 3 are independent threads even if the content
        # is identical, and each row's thread_length describes its own
        # platform thread.
        for platform, ids, texts in (
            ("bluesky", broadcast.bsky_sent_uris or [], broadcast.bsky_delivered_texts),
            ("mastodon", broadcast.mastodon_sent_ids or [], broadcast.mastodon_delivered_texts),
        ):
            for idx, post_id in enumerate(ids):
                # Prefer what the broadcaster actually sent; fall back to the
                # generated text so a broadcaster that returned no delivered_texts
                # still records a preview rather than an empty row.
                preview = (
                    texts[idx]
                    if idx < len(texts)
                    else (
                        broadcast.content_list[idx]
                        if idx < len(broadcast.content_list)
                        else ""
                    )
                )
                record_post_metric(
                    post_metrics,
                    post_id=post_id,
                    platform=platform,
                    mode=ctx.get("mode", broadcast.mode),
                    posted_at=posted_at,
                    content_preview=preview,
                    thread_position=idx,
                    thread_length=len(ids),
                    topic=ctx.get("topic"),
                    source_domain=ctx.get("source_domain"),
                    pioneer_id=ctx.get("pioneer_id"),
                    had_image=bool(ctx.get("had_image")),
                    had_link_card=bool(ctx.get("had_link_card")),
                )

        # ---- Refresh: pull live counts for rows due an update ----
        bsky_client = broadcast.bsky_broadcast_client
        mastodon_client = None
        if creds.mastodon_access_token:
            try:
                from mastodon import Mastodon
                mastodon_client = Mastodon(
                    access_token=creds.mastodon_access_token,
                    api_base_url=creds.mastodon_api_base_url,
                )
            except Exception as e:
                SafeLogger.warn(
                    "post_metrics_mastodon_client_failed",
                    "Could not instantiate Mastodon client for metrics refresh",
                    error_type=type(e).__name__,
                )

        try:
            refresh_counts = await refresh_stale_metrics(
                post_metrics, bsky_client, mastodon_client, now
            )
            SafeLogger.info(
                "post_metrics_refreshed",
                "Post metrics refresh pass complete",
                **refresh_counts,
            )
        except Exception as e:
            SafeLogger.warn(
                "post_metrics_refresh_failed",
                "Post metrics refresh raised",
                error_type=type(e).__name__,
                error_msg=str(e)[:200],
            )

        # ---- Prune: drop rows older than the cap ----
        try:
            pruned = prune_old_metrics(post_metrics, now)
            if pruned:
                SafeLogger.info(
                    "post_metrics_pruned",
                    "Pruned aged-out post metric rows",
                    pruned_count=pruned,
                )
        except Exception as e:
            SafeLogger.warn(
                "post_metrics_prune_failed",
                "Post metrics prune raised",
                error_type=type(e).__name__,
                error_msg=str(e)[:200],
            )

        if post_metrics_trusted:
            save_post_metrics(post_metrics)
        else:
            # The read failed and no tier had real state, so this run's rows sit
            # on top of a guess. Persisting would write that guess over the
            # stored history; one run of missing telemetry is the cheaper loss.
            SafeLogger.error(
                "post_metrics_save_skipped",
                "Post-metrics state was untrusted; skipping the save to protect stored history",
            )
    except Exception as e:
        SafeLogger.warn(
            "post_metrics_record_failed",
            "Post metrics capture skipped",
            error_type=type(e).__name__,
            error_msg=str(e)[:200],
        )


async def capture_follower_snapshot_stage(broadcast: BroadcastPayload, creds: Any) -> None:
    """2026-05-08: per-run follower-count snapshot to growth.json.

    Under Option 1 (build a following), the weekly delta in followers IS the
    success metric — per-post engagement counts measure something else.
    This stage runs once per run, hits each platform's profile API, appends
    a row. Failures on either platform are isolated and logged, never raise.

    Bluesky:  app.bsky.actor.getProfile(actor=username) → followersCount
    Mastodon: account_verify_credentials() → followers_count
    """
    try:
        from src.metrics import load_growth_strict, record_follower_snapshot, save_growth
        growth, growth_trusted = load_growth_strict()
        snapshot_at = datetime.now(timezone.utc).isoformat()
        wrote_any = False

        # ---- Bluesky ----
        bsky_client = broadcast.bsky_broadcast_client
        if bsky_client is not None:
            try:
                profile = await bsky_client.app.bsky.actor.get_profile(
                    {"actor": creds.bluesky_username}
                )
                record_follower_snapshot(
                    growth,
                    platform="bluesky",
                    followers_count=int(getattr(profile, "followers_count", 0) or 0),
                    follows_count=int(getattr(profile, "follows_count", 0) or 0),
                    posts_count=int(getattr(profile, "posts_count", 0) or 0),
                    snapshot_at=snapshot_at,
                )
                wrote_any = True
            except Exception as e:
                SafeLogger.warn(
                    "follower_snapshot_bluesky_failed",
                    "Could not fetch Bluesky follower snapshot",
                    error_type=type(e).__name__,
                    error_msg=str(e)[:200],
                )

        # ---- Mastodon ----
        if creds.mastodon_access_token:
            try:
                from mastodon import Mastodon
                masto = Mastodon(
                    access_token=creds.mastodon_access_token,
                    api_base_url=creds.mastodon_api_base_url,
                )
                account = await asyncio.to_thread(masto.account_verify_credentials)
                record_follower_snapshot(
                    growth,
                    platform="mastodon",
                    followers_count=int(account.get("followers_count", 0) or 0),
                    follows_count=int(account.get("following_count", 0) or 0),
                    posts_count=int(account.get("statuses_count", 0) or 0),
                    snapshot_at=snapshot_at,
                )
                wrote_any = True
            except Exception as e:
                SafeLogger.warn(
                    "follower_snapshot_mastodon_failed",
                    "Could not fetch Mastodon follower snapshot",
                    error_type=type(e).__name__,
                    error_msg=str(e)[:200],
                )

        if wrote_any:
            if growth_trusted:
                save_growth(growth)
            else:
                SafeLogger.error(
                    "growth_save_skipped",
                    "Growth state was untrusted; skipping the save to protect stored history",
                )
    except Exception as e:
        SafeLogger.warn(
            "follower_snapshot_failed",
            "Follower snapshot stage skipped",
            error_type=type(e).__name__,
            error_msg=str(e)[:200],
        )


def build_automation_payload(broadcast: BroadcastPayload) -> AutomationPayload:
    """Derive what persistence needs from the broadcast result. Pure, no I/O.

    Kept separate so main() can persist immediately after the post lands,
    rather than behind the two metrics stages, which make network calls once
    the post is already public.
    """
    # Either platform landing counts as delivered: the post is publicly live, so
    # its topic should suppress repeats and its Pioneer entry should consume its
    # cooldown. Only a run that reached nobody leaves state untouched.
    delivered = bool(broadcast.bsky_sent_uris or broadcast.mastodon_sent_ids)

    return AutomationPayload(
        mode=broadcast.mode,
        seen_data=broadcast.seen_data,
        news_items=broadcast.news_items,
        pioneer_entry=broadcast.pioneer_entry,
        chosen_topic=broadcast.chosen_topic,
        delivered=delivered,
        posted_topic_category=broadcast.posted_topic_category,
        posted_link=broadcast.posted_link,
    )


async def persistence_stage(automation: AutomationPayload) -> None:
    mode = automation.mode
    news_items = automation.news_items
    pioneer_entry = automation.pioneer_entry
    chosen_topic = automation.chosen_topic
    delivered = automation.delivered

    # EVERY write below is post-dependent: each one exists to stop the bot
    # repeating something it just published. When nothing reached a platform
    # there is nothing to avoid repeating, and writing anyway suppresses content
    # that never ran — a false -12 topic penalty, a Mentor topic skipped, or a
    # Pioneer entry burning its multi-week cooldown unposted.
    if not delivered:
        SafeLogger.info(
            "persistence_skipped_no_delivery",
            "Nothing reached a platform; leaving post-dependent state untouched",
            mode=mode,
        )
        return

    dirty = bool(
        news_items
        or (mode in (Mode.MENTOR, Mode.STRATEGIST) and chosen_topic)
        or pioneer_entry
    )
    if not dirty:
        return

    # Every change below is applied to `current` — the state update_seen_articles
    # just re-read while holding the lock — and NOT to automation.seen_data, the
    # copy this run loaded back in content_prep.
    #
    # Writing that stale copy back is how a transient read failure erased
    # everything: seen_articles.json is gitignored, so a fresh Actions runner has
    # no local copy and STATE_STORE_URL is usually unset. One failed Gist GET
    # walked the whole fallback chain to the empty default, and persistence then
    # saved that empty default over the real Gist. It also defeated the lock —
    # taking it, re-reading, and then discarding the read is the same as not
    # locking at all.
    def _apply(current: Dict[str, Any]) -> Dict[str, Any]:
        current.setdefault("links", [])
        current.setdefault("recent_topics", [])

        if news_items:
            # Only the item that was actually published is marked seen. This used to
            # record every candidate fetch_news returned, which suppressed the four
            # stories the run did NOT write about — and because fetch_single_feed only
            # admits entries from the last two days, a suppressed candidate ages out of
            # the window before it can be reconsidered. They were lost, not deferred.
            # (The full-list write arrived incidentally in 7428cf7/v4.5.0, which widened
            # an earlier news_items[:5] slice; no commit records it as a decision.)
            posted_link = automation.posted_link or news_items[0].get("link")
            if posted_link:
                # Already present whenever settle_broadcast ran moments ago; the
                # membership check keeps this write idempotent so the same story
                # cannot spend two slots of the window. Kept rather than removed
                # because it also covers the fallback-to-top-item path, which has
                # no reservation behind it.
                canonical = canonical_url(posted_link)
                if canonical not in current["links"]:
                    current["links"] = (current["links"] + [canonical])[-SEEN_LINKS_WINDOW:]

            # Record the category of the item actually written about, resolved in
            # broadcasting_stage alongside the link card. Falls back to the top item
            # only if that resolution produced nothing.
            # "General" is recorded like any other topic. It used to be skipped,
            # which looked harmless but broke the cooldown: "General" is the
            # label for an item that matched no topic keyword, and it is by far
            # the most common one (101 of 105 candidates over three weeks), so
            # skipping it meant the window almost never advanced. Whatever
            # non-General topics happened to land in it stayed for months,
            # applying a standing penalty to exactly the on-brand AI categories
            # — the live list on 2026-10-06 suppressed four of the five. Writing
            # "General" both lets the window turn over and puts the repeated
            # arXiv flood on cooldown, which is the point of the signal.
            topic_cat = automation.posted_topic_category or news_items[0].get('detected_topic', 'General')
            current["recent_topics"] = (
                current["recent_topics"] + [topic_cat]
            )[-RECENT_TOPICS_WINDOW:]

        # Track the afternoon topic per mode and date, so a fallback list topic
        # does not return in the same mode within MODE_TOPIC_COOLDOWN_DAYS
        # (#270). Replaces recent_mode_topics, the last five picks shared by
        # both modes, which protected a topic for about five days.
        if mode in (Mode.MENTOR, Mode.STRATEGIST) and chosen_topic:
            history = prune_mode_topic_history(current.get("mode_topic_history"))
            history.append({
                "mode": str(mode),
                "topic": chosen_topic,
                "posted_at": datetime.now(timezone.utc).isoformat(),
            })
            current["mode_topic_history"] = history

        # Pioneer cooldown bookkeeping — only when a pioneer post actually fired
        if pioneer_entry:
            # Not pruned: an undated entry, once posted, never returns (#320).
            raw_pioneers = current.get("pioneer_recent")
            pioneers = list(raw_pioneers) if isinstance(raw_pioneers, list) else []
            pioneers.append({
                "id": pioneer_entry["entry"]["id"],
                "posted_at": datetime.now(timezone.utc).isoformat(),
            })
            current["pioneer_recent"] = pioneers

        return current

    update_seen_articles(_apply)


# The title schedule-health.yml looks for on the run's job (#362).
NO_POST_TITLE = "No post this run"


def no_post_annotation(broadcast: BroadcastPayload) -> Optional[str]:
    """A GitHub warning annotation for a run that posted nothing, else None.

    A deliberate skip stays a green run (guardrail 3), so the run's colour cannot
    say it happened. The annotation can: it sits on the job, where the schedule
    health check reads it. The text is fixed: a topic or a model's words never
    go into a workflow command.
    """
    if broadcast.content_list:
        return None
    reason = broadcast.skipped_reason or "nothing was posted"
    return f"::warning title={NO_POST_TITLE}::{broadcast.mode}: {reason}"


def incomplete_platforms(broadcast: BroadcastPayload, mastodon_enabled: bool) -> List[str]:
    """The platforms that received fewer posts than the thread has.

    Empty for a skipped run (no content), which stays green by design
    (guardrail 3). Mastodon counts only when a token is configured.
    """
    wanted = len(broadcast.content_list)
    if not wanted:
        return []
    sent = {"bluesky": len(broadcast.bsky_sent_uris)}
    if mastodon_enabled:
        sent["mastodon"] = len(broadcast.mastodon_sent_ids)
    return [platform for platform, count in sent.items() if count < wanted]


async def main():
    run_id = f"run-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}"
    SafeLogger.configure(run_id=run_id, platform="system")
    SafeLogger.info("run_started", "--- AskFred Engine v4.37.0 ---")

    settings = load_settings_or_exit()
    creds = settings.credentials

    # Prune the model priority list to what the Gemini API actually offers.
    # Non-fatal: if discovery fails the configured list is used unchanged.
    active_models = await filter_available_models(creds.gemini_api_key, GEMINI_MODEL_PRIORITY)

    # Splice the Anthropic rung in, above or below the Gemini chain depending
    # on ANTHROPIC_CHAIN_POSITION, and only when a key is configured.
    #
    # Deliberately after filter_available_models: that call asks Gemini which
    # models it serves, so a claude-* entry passed into it would be absent from
    # the answer and silently pruned — the rung would vanish at startup and
    # nobody would notice until the day it was needed. Without a key the list
    # is unchanged, byte for byte, and the bot behaves exactly as it did before
    # any of this existed.
    if creds.anthropic_api_key:
        active_models = compose_model_chain(
            active_models,
            ANTHROPIC_MODELS,
            ANTHROPIC_CHAIN_POSITION,
            has_anthropic_key=True,
        )
        SafeLogger.info(
            "fallback_provider_armed",
            "Anthropic rung spliced into the model chain",
            anthropic_models=ANTHROPIC_MODELS,
            position=ANTHROPIC_CHAIN_POSITION,
            writes_by_default=active_models[0] if active_models else None,
            chain_length=len(active_models),
        )

    mode_payload = await mode_selection_stage()
    content_prep = await content_prep_stage(mode_payload, creds)
    broadcast = await broadcasting_stage(content_prep, settings, creds, active_models=active_models)

    # Persist FIRST. Once a post is public, the record of having published it is
    # the only thing standing between this run and the next one posting the same
    # story again. Everything below makes network calls after delivery — mention
    # handling sleeps between replies and generates a reply per mention, and both
    # metrics stages hit two platforms' read APIs — so a hang or a cancelled
    # workflow anywhere in there used to leave the post live and unrecorded.
    #
    # Nothing below feeds the state write: build_automation_payload is pure, and
    # both metrics stages return None and write their own files.
    await persistence_stage(build_automation_payload(broadcast))

    await capture_post_metrics_stage(broadcast, creds)
    await capture_follower_snapshot_stage(broadcast, creds)
    # No automatic mention replies since 2026-11-16: people who react hear from
    # Frederik, not from a model. handle_interactions is parked, not deleted.

    SafeLogger.info("run_completed", "Intelligence cycle complete", mode=broadcast.mode, platform="system")

    notice = no_post_annotation(broadcast)
    if notice:
        print(notice, flush=True)

    # A post that reached only part of its audience must not end green: on
    # 2026-11-18 Mastodon 404'd every attempt, the run was green, and nobody
    # knew until the feed was read (#293). Checked last, after the state write,
    # so the story is recorded either way. Do NOT re-run a red run: it would
    # generate and post a new post, on both platforms.
    missing = incomplete_platforms(broadcast, bool(creds.mastodon_access_token))
    if missing:
        SafeLogger.error(
            "run_delivery_incomplete",
            "A platform did not receive the whole post; failing the run so it is seen. Do not re-run.",
            platforms=missing,
            posts=len(broadcast.content_list),
        )
        sys.exit(1)

if __name__ == "__main__":
    asyncio.run(main())
