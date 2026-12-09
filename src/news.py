"""News domain logic: fetch and normalise RSS feeds, score items for
relevance (source tier, product/groundbreaking keywords, recency, topic
diversity, cross-publisher consensus), and cluster the same story across
publishers.

Extracted from src/utils.py. Depends on src.net_safety (safe fetch + URL
canonicalisation) and on src.metrics (FeedFetchResult + feed-health);
imports nothing from src.utils.
"""
import asyncio
import calendar
import heapq
import html
import re
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import feedparser
import httpx

from src.config import (
    CONSENSUS_SYNERGY_BONUS,
    FEED_CONTENT_MIN_GAIN_CHARS,
    FEED_CONTENT_SUMMARY_LEAD_CHARS,
    FEED_FETCH_CONCURRENCY,
    FEED_MAX_ACCEPTED_ENTRIES_PER_FEED,
    FEED_MAX_CONNECTIONS,
    FEED_MAX_KEEPALIVE_CONNECTIONS,
    FEED_REQUEST_CONNECT_TIMEOUT_SECONDS,
    FEED_REQUEST_POOL_TIMEOUT_SECONDS,
    FEED_REQUEST_READ_TIMEOUT_SECONDS,
    FEED_REQUEST_WRITE_TIMEOUT_SECONDS,
    FEED_SUMMARY_MAX_CHARS,
    FEED_SUMMARY_SCORING_CHARS,
    GROUNDBREAKING_KEYWORDS,
    HIDDEN_GEM_SOURCES,
    MOMENTUM_PRODUCTS,
    MOMENTUM_PRODUCT_BONUS,
    MAX_GEM_CANDIDATES,
    MIN_GEM_CANDIDATES,
    MIN_TIER1_CANDIDATES,
    PRODUCT_KEYWORDS,
    RECENT_TOPICS_WINDOW,
    RSS_FEEDS,
    SOURCE_TIERS,
    TIER1_SOURCE_SCORE,
    TIME_DECAY_MAX,
    TIME_DECAY_MIN_AGE_HOURS,
    TIME_DECAY_PER_HOUR,
    TOPIC_MAP,
    TOPIC_REPEAT_DECAY,
    TOPIC_REPEAT_PENALTY,
)
from src.logger import SafeLogger
from src.metrics import (
    FeedFetchResult,
    check_feed_health_alerts,
    feeds_in_backoff,
    load_feed_health,
    load_feed_health_strict,
    record_feed_attempt,
    save_feed_health,
)
from src.net_safety import canonical_url, get_with_safe_redirects, normalise_url


# ── Cross-publisher story clustering (fuzzy consensus) ───────────────────────
# Exact-URL dedup (canonical_url) only catches the same link across feeds. When
# OpenAI, The Verge and TechCrunch all cover "gpt-5 launched" under three
# different URLs, that is a stronger consensus signal than one URL in two feeds,
# yet exact matching misses it. We cluster items by title-token overlap across
# distinct publisher domains and feed the cluster size into the consensus bonus
# — additively, without merging or dropping any item (the Curator still picks
# the single best; near-duplicates competing is fine). Idea from
# strike007-3000/BluBot; here it is a scoring signal, not a merge.
_TITLE_STOPWORDS = frozenset({
    "the", "and", "for", "with", "from", "this", "that", "its", "are", "was",
    "were", "new", "how", "why", "what", "you", "your", "our", "will", "can",
    "has", "have", "into", "over", "out", "about", "just", "now", "not", "but",
})
_CROSS_PUBLISHER_MULTIPLIER_CAP = 4  # widely-covered is strong, not infinite
def _publisher_domain(url: str) -> str:
    """Bare registrable-ish host for a link (lowercased, no leading www.)."""
    try:
        netloc = urlparse(url).netloc.lower()
    except Exception:
        return ""
    return netloc[4:] if netloc.startswith("www.") else netloc
def _title_tokens(title: str) -> frozenset:
    """Significant lowercased tokens of a headline: words >= 3 chars, plus any
    token containing a digit (version numbers like "5" in GPT-5, "4o", "3.7") so
    distinct model versions do not collapse to the same token set and cluster."""
    words = re.findall(r"[a-z0-9]+", (title or "").lower())
    return frozenset(
        w for w in words
        if w not in _TITLE_STOPWORDS and (len(w) >= 3 or any(c.isdigit() for c in w))
    )
def _titles_cluster(a: frozenset, b: frozenset,
                    min_shared: int = 3, min_jaccard: float = 0.5) -> bool:
    """True if two token sets plausibly describe the same story. Conservative on
    purpose: a false cluster wrongly boosts an item, so require both a real
    shared-token count and a high Jaccard ratio."""
    if len(a) < min_shared or len(b) < min_shared:
        return False
    # Distinct version numbers => distinct story (GPT-4 vs GPT-5, Claude 3 vs 4).
    # Restrict the veto to single-digit integer tokens: model/product versions
    # are low integers, whereas funding amounts or years ("$40bn", "40 billion",
    # "2024") must NOT veto an otherwise-strong match. Only blocks when BOTH
    # titles carry a version digit and they don't overlap.
    vers_a = {w for w in a if len(w) == 1 and w.isdigit()}
    vers_b = {w for w in b if len(w) == 1 and w.isdigit()}
    if vers_a and vers_b and vers_a.isdisjoint(vers_b):
        return False
    shared = len(a & b)
    if shared < min_shared:
        return False
    union = len(a | b)
    return union > 0 and (shared / union) >= min_jaccard
def annotate_cross_publisher_consensus(items: List[Dict[str, Any]]) -> None:
    """Set item['cross_publisher_domains']: how many DISTINCT publisher domains
    (including the item's own) carry a title-similar story. Mutates in place.
    Same-domain near-duplicates never inflate the count — only independent
    publishers do."""
    profiles = [(_title_tokens(it.get("title", "")), _publisher_domain(it.get("link", "")))
                for it in items]
    for i, item in enumerate(items):
        tokens_i, domain_i = profiles[i]
        domains = {domain_i} if domain_i else set()
        if len(tokens_i) >= 3:
            for j, (tokens_j, domain_j) in enumerate(profiles):
                if j == i or not domain_j or domain_j == domain_i:
                    continue
                if _titles_cluster(tokens_i, tokens_j):
                    domains.add(domain_j)
        item["cross_publisher_domains"] = max(1, len(domains))
DEFAULT_SOURCE_TIER = 3.0

# ── Keyword matching: word-anchored, not substring ──────────────────────────
# PRODUCT_KEYWORDS and GROUNDBREAKING_KEYWORDS were matched with `kw in text`,
# which awards points for words that merely CONTAIN a keyword. The worst
# offender is the three-letter "app" (worth +5.0), which fired on:
#
#   application · mapping · approach · approximation · apparently
#
# "mapping" earned five points. Roughly 9 of the 79 arXiv candidates logged
# between 2026-09-13 and 10-04 took the product bonus from that one token.
#
# Each keyword is now anchored with \b on both sides, plus an optional
# inflection suffix so the useful variants still count. The suffix set includes
# a bare "d" on purpose: "released" is "release" + "d", not "release" + "ed",
# and a launch announcement says "released" far more often than "release".
#
#   launch     -> launch, launches, launching, launched
#   release    -> release, releases, released
#   benchmark  -> benchmark, benchmarks, benchmarking, benchmarked
#   app        -> app, apps  ... and NOT application / approach / mapping
#
# Known and accepted losses: "featuring" (not "feature"+ing), "toolkit" (not
# "tool"+suffix), "efficiencies". Each is either rare or arguably not the
# signal the list is reaching for.
_KEYWORD_INFLECTIONS = r"(?:s|es|d|ed|ing)?"


def _compile_keywords(keywords: List[str]) -> "re.Pattern[str]":
    """One alternation of word-anchored, inflection-tolerant keyword patterns."""
    body = "|".join(re.escape(kw) + _KEYWORD_INFLECTIONS for kw in keywords)
    return re.compile(rf"\b(?:{body})\b", re.IGNORECASE)


_PRODUCT_KEYWORD_RE = _compile_keywords(PRODUCT_KEYWORDS)
_GROUNDBREAKING_KEYWORD_RE = _compile_keywords(GROUNDBREAKING_KEYWORDS)


def _keyword_hit(text: str, pattern: "re.Pattern[str]") -> bool:
    """True if any keyword appears as a whole word (or inflected form)."""
    return pattern.search(text) is not None


def _substring_only_hits(text: str) -> List[str]:
    """Keywords the OLD substring rule would have matched but the new one does not.

    Pure measurement, no effect on the score. Lets the week after this lands
    answer how often the loose rule was paying out on a false match, instead of
    relying on the single sample ("app") that motivated the change.
    """
    hits = []
    for kw in (*PRODUCT_KEYWORDS, *GROUNDBREAKING_KEYWORDS):
        if kw in text and not re.search(
                rf"\b{re.escape(kw)}{_KEYWORD_INFLECTIONS}\b", text, re.IGNORECASE):
            hits.append(kw)
    return hits


def _host_of(link: str) -> str:
    """The lowercased hostname of a link, or "" if it has none.

    .hostname rather than .netloc on purpose: it drops userinfo and port, so
    `https://openai.com@attacker.example/x` reports `attacker.example` instead
    of a string that merely contains a trusted domain.
    """
    try:
        return (urlparse(link).hostname or "").lower().rstrip(".")
    except Exception:
        return ""


def _host_matches(host: str, domain: str) -> bool:
    """True if `host` IS `domain` or is a subdomain of it.

    The single place that decides whether a link belongs to a configured
    domain, so the tier table and the research-source list cannot drift apart.
    Anchored at a label boundary, which is what separates `developers.openai.com`
    (a real subdomain, must match) from `notopenai.com` and
    `openai.com.evil.example` (must not).
    """
    return bool(host) and (host == domain or host.endswith("." + domain))


def source_tier(link: str) -> float:
    """The SOURCE_TIERS score for a link's host, or DEFAULT_SOURCE_TIER.

    Extracted so scoring and candidate selection cannot disagree about what a
    link's tier is — selection has to recognise a primary source by exactly the
    rule that scored it.

    Matching is on the parsed HOSTNAME, requiring either an exact match or a
    "<something>.<configured domain>" suffix. It used to be a substring test
    against the netloc, which handed OpenAI's tier-10 to `notopenai.com`,
    `openai.com.evil.example` and `openai.com@attacker.example` alike. That was
    always wrong but merely inflated a score; once _is_tier1 began guaranteeing
    shortlist seats it became a way to force a spoofed host into the Curator's
    candidates as an AI lab's own announcement — and items DO arrive from
    arbitrary third-party domains via the Hacker News and Lobsters feeds.
    Using .hostname rather than .netloc also drops userinfo and port, which is
    what defeats the `@attacker.example` form. (Found in review of #169.)

    The suffix rule preserves the documented intent that "openai.com" also
    covers "developers.openai.com". Where several entries match, the most
    specific (longest) wins, so the result no longer depends on dict order.
    """
    host = _host_of(link)
    if not host:
        return DEFAULT_SOURCE_TIER
    matches = [(len(domain), val) for domain, val in SOURCE_TIERS.items()
               if _host_matches(host, domain)]
    if not matches:
        return DEFAULT_SOURCE_TIER
    return float(max(matches)[1])


def _is_gem(link: str) -> bool:
    """True for the research/academic sources that get a reserved slot.

    Host-anchored for the same reason source_tier is: `gem in link` was a
    substring test over the whole URL, so `https://arxiv.org.evil.example/x`
    counted as a research paper and could claim the reserved gem slot — and the
    Hacker News and Lobsters feeds carry arbitrary submitted URLs. Worse than
    the tier case in one way: a substring test over the URL matches anywhere,
    including the path, so `https://evil.example/?u=arxiv.org` qualified too.
    (CodeQL py/incomplete-url-substring-sanitization, on PR #173.)
    """
    host = _host_of(link)
    return any(_host_matches(host, gem) for gem in HIDDEN_GEM_SOURCES)


def _is_tier1(link: str) -> bool:
    """True for a primary source: an AI lab's own blog (see TIER1_SOURCE_SCORE)."""
    return source_tier(link) >= TIER1_SOURCE_SCORE


def select_candidates(ranked: List[Dict[str, Any]], limit: int) -> List[Dict[str, Any]]:
    """Pick the shortlist handed to the Curator: best-first, but source-mixed.

    Three rules, applied to an already-ranked list:

    * at most MAX_GEM_CANDIDATES research items (arXiv et al), so a nightly
      preprint batch cannot take every slot;
    * at least MIN_GEM_CANDIDATES research items (0 since 2026-11-05: the
      original Hidden Gem floor is gone, a paper scores its way in or not);
    * at least MIN_TIER1_CANDIDATES primary sources when the pool holds them.

    Floors are best-effort and never fabricate: if the pool has no primary
    source, the shortlist simply has none. Promotions evict the lowest-scoring
    item that is not itself needed to satisfy a floor, so the two floors cannot
    starve each other. A promoted item must still out-score nothing-at-all —
    negative scores stay out, since a floor is a diversity guarantee, not a
    licence to ship a bad candidate.
    """
    # The cap may only ever displace a gem in favour of a candidate that is
    # itself worth offering. Applying it across the whole ranked list let a
    # NEGATIVE-scoring non-gem take a slot from a positive gem: gems at
    # 10/9/8/7 plus non-gems at -1/-2/-3 produced [10, 9, -1, -2, -3], which
    # contradicts this function's own contract that a negative score is a bad
    # candidate. So the cap is applied among the positives only.
    # (Found in review of #169.)
    positives = [i for i in ranked if i.get('score', 0.0) > 0]
    remainder = [i for i in ranked if i.get('score', 0.0) <= 0]

    # Pass 1: best-first among the positives, holding the gem cap.
    selected: List[Dict[str, Any]] = []
    gems = 0
    for item in positives:
        if len(selected) >= limit:
            break
        if _is_gem(item['link']):
            if gems >= MAX_GEM_CANDIDATES:
                continue
            gems += 1
        selected.append(item)

    # Pass 2: the cap limits gem REPRESENTATION, it does not shrink the
    # shortlist. If the pool is all research (an arXiv-only morning is the
    # normal case, not the edge case) pass 1 stops at MAX_GEM_CANDIDATES and
    # would hand the model two candidates instead of five. Release the cap and
    # fill from the remaining positives before considering anything weaker.
    chosen = {id(i) for i in selected}
    for item in positives:
        if len(selected) >= limit:
            break
        if id(item) not in chosen:
            selected.append(item)
            chosen.add(id(item))

    # Pass 3: only now, if the pool simply has nothing better, top up from the
    # non-positive remainder. Returning a short list would change what callers
    # downstream can assume, so this preserves "up to `limit`" — but a weak
    # candidate can no longer outrank a good one.
    for item in remainder:
        if len(selected) >= limit:
            break
        if id(item) not in chosen:
            selected.append(item)
            chosen.add(id(item))

    def _promote(predicate, floor: int, event: str) -> None:
        """Top the shortlist up to `floor` items matching `predicate`."""
        chosen_links = {i['link'] for i in selected}
        while sum(1 for i in selected if predicate(i['link'])) < floor:
            candidate = next(
                (i for i in ranked
                 if predicate(i['link'])
                 and i['link'] not in chosen_links
                 and i.get('score', 0.0) > 0),
                None)
            if candidate is None:
                return
            # Evict the weakest item that is not itself holding up a floor.
            evictable = [
                i for i in selected
                if not predicate(i['link'])
                and not (_is_gem(i['link'])
                         and sum(1 for s in selected if _is_gem(s['link'])) <= MIN_GEM_CANDIDATES)
                and not (_is_tier1(i['link'])
                         and sum(1 for s in selected if _is_tier1(s['link'])) <= MIN_TIER1_CANDIDATES)
            ]
            if not evictable:
                return
            victim = min(evictable, key=lambda i: i.get('score', 0.0))
            selected[selected.index(victim)] = candidate
            chosen_links.discard(victim['link'])
            chosen_links.add(candidate['link'])
            SafeLogger.info(event, "Promoted a candidate to balance the shortlist",
                            title_preview=candidate['title'][:40],
                            dropped_preview=victim['title'][:40])

    # Gem floor first: it is the older contract and the narrower pool.
    _promote(_is_gem, MIN_GEM_CANDIDATES, "hidden_gem_injected")
    _promote(_is_tier1, MIN_TIER1_CANDIDATES, "tier1_source_promoted")

    selected.sort(key=lambda i: i.get('score', 0.0), reverse=True)
    return selected


def calculate_relevance_score(item: Dict[str, Any], pub_date: datetime, recent_topics: List[str]) -> float:
    """Calculates a weighted 6-factor score (source tier, product signals, groundbreaking keywords, time decay, topic diversity, consensus synergy)."""
    # Each factor is kept apart and logged with the shortlist, so the size of a
    # keyword bonus against the tier can be read from runs, not guessed (#264).
    # Summed in this order, so the total is the same float as before.
    parts: Dict[str, float] = {}
    text = f"{item['title']} {item['description'][:FEED_SUMMARY_SCORING_CHARS]}".lower()
    
    # 1. Source Tier — guard against relative or malformed links
    parts['tier'] = source_tier(item['link'])
    
    # 2. Product Boost
    parts['product'] = 5.0 if _keyword_hit(text, _PRODUCT_KEYWORD_RE) else 0.0

    # 2b. Momentum Product Boost — flagship 2026 models score higher than generic
    # product news. Still a plain substring test, deliberately: a momentum entry
    # is a version-qualified name ("gemini 4", "gpt-6") where matching inside a
    # longer string is the intent, and a separate test forbids bare words there.
    parts['momentum'] = MOMENTUM_PRODUCT_BONUS if any(p in text for p in MOMENTUM_PRODUCTS) else 0.0

    # 3. Groundbreaking Tech Boost — not for research sources: abstracts are
    # written in these words, so the best of ~150 daily papers always carried
    # the +7 and topped the menu (arXiv won 2026-11-19 and 11-20 at 14.2 vs <=11.7).
    parts['groundbreaking'] = (
        7.0 if not _is_gem(item['link']) and _keyword_hit(text, _GROUNDBREAKING_KEYWORD_RE) else 0.0
    )

    # Measurement for the week after this lands: which keywords WOULD have
    # fired under the old substring rule but no longer do. Recorded on the item
    # (like detected_topic) rather than logged here, because scoring runs over
    # ~130 items per run and a log line each would drown the run. fetch_news
    # logs one aggregate.
    item['keyword_substring_only'] = _substring_only_hits(text)
    
    # 4. Time Decay — bounded, and never a bonus.
    # max(..., 0.0) is load-bearing: a feed carrying a future publication date
    # (timezone bug, scheduled post leaking early) produced a NEGATIVE age, and
    # subtracting a negative number awarded the item points. An entry dated 72h
    # ahead scored 42.0 against a legitimate ceiling near 15 and would have won
    # every run until its timestamp caught up. The lookback filter in
    # fetch_single_feed does not catch it — that only drops items too old.
    age_hours = (datetime.now(timezone.utc) - pub_date).total_seconds() / 3600
    age_hours = max(age_hours, TIME_DECAY_MIN_AGE_HOURS)
    parts['decay'] = -min(age_hours * TIME_DECAY_PER_HOUR, TIME_DECAY_MAX)
    
    # 5. Topic Repetition Cooldown
    item_topic = "General"
    for topic, kws in TOPIC_MAP.items():
        if any(kw in text for kw in kws):
            item_topic = topic
            break

    # `recent_topics` is ordered oldest -> newest (main.py appends and slices
    # the tail), so the distance of the MOST RECENT occurrence is measured from
    # the end. Distance 0 = posted on the previous run, which costs the full
    # penalty; each run further back costs TOPIC_REPEAT_DECAY as much. Only the
    # most recent occurrence counts: a topic posted three times should go on
    # cooldown once, not accumulate an unpayable debt (the flat -12.0 this
    # replaced effectively did the latter, because the topic never left the
    # list). See TOPIC_REPEAT_PENALTY in config.py for the full history.
    window = recent_topics[-RECENT_TOPICS_WINDOW:] if recent_topics else []
    parts['cooldown'] = 0.0
    for distance, topic in enumerate(reversed(window)):
        if topic == item_topic:
            parts['cooldown'] = -TOPIC_REPEAT_PENALTY * (TOPIC_REPEAT_DECAY ** distance)
            break

    # 6. Consensus Synergy: reward stories covered by multiple independent
    # sources. feed_count = the same URL across feeds; cross_publisher_domains =
    # the same story across distinct publisher domains (fuzzy title match, set by
    # annotate_cross_publisher_consensus). Take the stronger of the two signals,
    # capped so a very widely-covered story does not dominate the ranking.
    #
    # feed_count counts distinct feed HOSTS, not raw feed URLs: one publisher can
    # emit the same article on several of its own category feeds (blog.google
    # ships it on both technology/ai and products/gemini), which is not
    # independent corroboration and was quietly awarding a consensus bonus.
    feed_count = len({_publisher_domain(f) for f in item.get('source_feeds', []) if f})
    publisher_count = item.get('cross_publisher_domains', 1)
    consensus_sources = min(max(feed_count, publisher_count),
                            _CROSS_PUBLISHER_MULTIPLIER_CAP + 1)
    parts['consensus'] = (
        CONSENSUS_SYNERGY_BONUS * (consensus_sources - 1) if consensus_sources > 1 else 0.0
    )

    item['detected_topic'] = item_topic
    item['score_parts'] = {k: round(v, 1) for k, v in parts.items()}
    # A running total, not sum(): since Python 3.12 sum() compensates float
    # rounding, which would move scores by ~1e-15 and could reorder a tie.
    score = 0.0
    for value in parts.values():
        score += value
    return score
_BLOCK_TAG_RE = re.compile(
    r"</?(?:p|br|hr|li|ul|ol|dl|dt|dd|div|h[1-6]|tr|td|th|table|blockquote|section|article|pre|figure|figcaption"
    r"|aside|header|footer|main|nav|details|summary|address|form|fieldset|legend|caption|thead|tbody|tfoot|hgroup|menu)"
    # [^<>]*, not [^>]*: a tag with no closing '>' stops at the next '<', so unterminated
    # tags cannot rescan the rest of the input from every start (quadratic, #339 review).
    r"\b[^<>]*>",
    re.IGNORECASE,
)


def _is_sponsored(link: str) -> bool:
    """A paid placement, by its URL: The Register files them under a `sponsored-`
    slug. A vendor's pitch is not news to pass on (2026-12-07, Fsas on inference)."""
    segments = urlparse(link).path.lower().split("/")
    return any(s == "sponsored" or s.startswith("sponsored-") for s in segments)


def _strip_tags(markup: Optional[str]) -> str:
    """Feed HTML to plain text. A block or break tag becomes a space so <p>a</p><p>b</p>
    is not "ab"; an inline tag is deleted so Open<em>AI</em> stays OpenAI."""
    # An unterminated comment runs to the end (as a browser reads it), so one match
    # consumes the rest instead of every '<!--' rescanning it.
    text = re.sub(r'<!--.*?(?:-->|\Z)', '', markup or "", flags=re.DOTALL)
    # script/style bodies are code, not prose: drop them whole (an unclosed one runs to the end).
    text = re.sub(r'<(script|style)\b[^<>]*>.*?(?:</\1\s*>|\Z)', ' ', text, flags=re.DOTALL | re.IGNORECASE)
    # A tag starts '<', '</', '<!' or '<?' and a letter; '< 0 or >' is prose (bounds, comparisons).
    text = re.sub(r'<[/!?]?[A-Za-z][^<>]*>', '', _BLOCK_TAG_RE.sub(' ', text))
    return re.sub(r'\s+', ' ', html.unescape(text)).strip()


async def fetch_single_feed(
    client: httpx.AsyncClient,
    url: str,
    *,
    timeout: Optional[httpx.Timeout] = None
) -> FeedFetchResult:
    """Fetch and normalise one RSS feed; return a structured outcome.

    The `ok` flag reflects whether the HTTP request succeeded (i.e. no
    transport error). Bozo parse warnings retain `ok=True` and set
    `error_type`; a feed that responds but has zero entries is `ok=True` with both
    `entries_total` and `entries_accepted` at zero. Oversized feeds retain
    their raw `entries_total`, but return only the newest
    `FEED_MAX_ACCEPTED_ENTRIES_PER_FEED` eligible entries.
    """
    try:
        # SSRF guard: feeds go through the same public-IP validation, DNS
        # pinning, and per-hop redirect checks as the metadata scraper, but
        # skip the metadata domain allowlist (feeds are their own trusted list).
        # A compromised feed origin that 302s to an internal address is blocked.
        response = await get_with_safe_redirects(
            client, url, timeout=timeout, enforce_metadata_policy=False)
        if response is None:
            # get_with_safe_redirects returns None for BOTH a security block and
            # an ordinary transport failure (timeout/TLS/connection), logging the
            # real cause itself. Use a neutral label here so the weekly feed-
            # health view does not mislabel a plain timeout as a security block.
            SafeLogger.warn("feed_fetch_blocked",
                            "Feed fetch failed or was blocked (see prior log for cause)", url=url)
            return FeedFetchResult(url=url, ok=False, entries_total=0,
                                   entries_accepted=0, error_type="FetchFailedOrBlocked")
        # A non-2xx response is a failed fetch, not a successful one that happens
        # to contain an error page. Without this check a feed returning 404 or 500
        # still counted as ok=True (the HTML body just parses to zero entries), so
        # last_ok_at refreshed every run and the "broken" health gate could never
        # fire — a dead feed would surface only as "stale" days later, or not at
        # all if the error page carried parseable entries.
        if not (200 <= response.status_code < 300):
            SafeLogger.warn("feed_fetch_http_error",
                            "Feed returned a non-success HTTP status",
                            url=url, status_code=response.status_code)
            return FeedFetchResult(url=url, ok=False, entries_total=0,
                                   entries_accepted=0,
                                   error_type=f"HTTP{response.status_code}")
        feed = feedparser.parse(response.text)
        bozo_error_type: Optional[str] = None
        if feed.bozo:
            bozo_exception = getattr(feed, 'bozo_exception', None)
            bozo_error_type = type(bozo_exception).__name__ if bozo_exception else "UnknownParseError"
            SafeLogger.warn(
                "feed_parse_failure",
                "Feed parse failure",
                url=url,
                error_type=bozo_error_type,
            )

        raw_entries = getattr(feed, 'entries', []) or []
        entries_total = len(raw_entries)

        items: List[Dict[str, Any]] = []
        now = datetime.now(timezone.utc)
        lookback = now - timedelta(days=2)

        for entry in raw_entries:
            time_struct = entry.get('published_parsed') or entry.get('updated_parsed')
            if not time_struct:
                continue

            pub_date = datetime.fromtimestamp(calendar.timegm(time_struct), timezone.utc)
            if pub_date <= lookback:
                continue

            # Normalise the article link — some feeds serve relative URLs
            raw_link = entry.get('link', '').strip()
            normalised_link = normalise_url(raw_link, base_url=url)
            if not normalised_link:
                SafeLogger.warn("feed_entry_skipped_bad_link", "Skipping feed entry with unusable link", raw_link=raw_link)
                continue
            if _is_sponsored(normalised_link):
                SafeLogger.info("feed_entry_skipped_sponsored", "Skipping a sponsored feed entry", link=normalised_link)
                continue

            summary = entry.get('summary', entry.get('description', ""))
            clean_summary = _strip_tags(summary)
            summary_chars = len(clean_summary)  # before the cap: the content test compares against it
            if len(clean_summary) > FEED_SUMMARY_MAX_CHARS:
                # Mark the cut, so the writer sees the text stops here rather than ends.
                clean_summary = clean_summary[:FEED_SUMMARY_MAX_CHARS - 1] + "…"
            item = {
                "title": entry.title,
                "description": clean_summary,
                "link": normalised_link,
                "pub_date": pub_date,
                "source_feeds": [url],
            }
            # Some feeds send a one-line teaser as the summary and the article in
            # content:encoded (#316). The writer and the grounding checker read this
            # field when present; scoring and `description` stay on the summary.
            content_parts = entry.get('content') or []
            first_part = content_parts[0] if isinstance(content_parts, list) and content_parts else None
            raw_content = first_part.get('value') if isinstance(first_part, dict) else None
            if not isinstance(raw_content, str):
                raw_content = ""
            # A text/plain part is already decoded: stripping tags would eat `x < y > z`.
            # Drop MIME parameters: feedparser keeps "text/plain; charset=utf-8" verbatim.
            part_type = (str(first_part.get('type') or '').split(';')[0].strip().lower()
                         if isinstance(first_part, dict) else '')
            clean_content = (re.sub(r'\s+', ' ', raw_content).strip() if part_type == 'text/plain'
                             else _strip_tags(raw_content))
            if len(clean_content) >= summary_chars + FEED_CONTENT_MIN_GAIN_CHARS:
                lead = clean_summary
                if len(lead) > FEED_CONTENT_SUMMARY_LEAD_CHARS:
                    # Cut at a word and mark it, so the text after the lead is not read as its continuation.
                    lead = lead[:FEED_CONTENT_SUMMARY_LEAD_CHARS].rsplit(' ', 1)[0].rstrip() + "…"
                # Repeated only past the cap would be cut off with the rest: test the part that is kept.
                if lead.rstrip('…') and lead.rstrip('…') not in clean_content[:FEED_SUMMARY_MAX_CHARS - 1]:
                    clean_content = f"{lead} {clean_content}"
                if len(clean_content) > FEED_SUMMARY_MAX_CHARS:
                    clean_content = clean_content[:FEED_SUMMARY_MAX_CHARS - 1] + "…"
                item["content"] = clean_content
            items.append(item)
        if len(items) > FEED_MAX_ACCEPTED_ENTRIES_PER_FEED:
            eligible_entries = len(items)
            items = heapq.nlargest(
                FEED_MAX_ACCEPTED_ENTRIES_PER_FEED,
                items,
                key=lambda item: item["pub_date"],
            )
            SafeLogger.warn(
                "feed_entries_capped",
                "Feed returned more eligible entries than the processing limit",
                url=url,
                eligible_entries=eligible_entries,
                accepted_limit=FEED_MAX_ACCEPTED_ENTRIES_PER_FEED,
            )
        # Request succeeded; bozo-parse still counts as ok=True for feed
        # health because the fetch itself worked — bozo is a soft signal
        # and often transient (malformed <br> tags etc.).
        return FeedFetchResult(
            url=url,
            ok=True,
            entries_total=entries_total,
            entries_accepted=len(items),
            error_type=bozo_error_type,
            entries=items,
        )
    except httpx.TimeoutException as e:
        SafeLogger.warn("feed_timeout", "Feed request timed out", url=url,
                        error_type=type(e).__name__, error_msg=str(e)[:200])
        return FeedFetchResult(url=url, ok=False, entries_total=0, entries_accepted=0, error_type=type(e).__name__)
    except Exception as e:
        SafeLogger.warn("feed_fetch_failure", "Feed fetch failed", url=url,
                        error_type=type(e).__name__, error_msg=str(e)[:200])
        return FeedFetchResult(url=url, ok=False, entries_total=0, entries_accepted=0, error_type=type(e).__name__)
async def fetch_news(seen_links: List[str], recent_topics: List[str], limit: int = 5) -> List[Dict[str, Any]]:
    """Weighted asynchronous fetch with Hidden Gem injection (v4.5 Sage)."""
    SafeLogger.info("news_fetch_started", "Fetching news from configured feeds", feed_count=len(RSS_FEEDS))

    timeout = httpx.Timeout(
        connect=FEED_REQUEST_CONNECT_TIMEOUT_SECONDS,
        read=FEED_REQUEST_READ_TIMEOUT_SECONDS,
        write=FEED_REQUEST_WRITE_TIMEOUT_SECONDS,
        pool=FEED_REQUEST_POOL_TIMEOUT_SECONDS
    )
    limits = httpx.Limits(
        max_connections=FEED_MAX_CONNECTIONS,
        max_keepalive_connections=FEED_MAX_KEEPALIVE_CONNECTIONS
    )
    semaphore = asyncio.Semaphore(FEED_FETCH_CONCURRENCY)

    # Leave a feed that keeps failing alone for a while (feeds_in_backoff). Any
    # trouble reading the history fetches everything: the cost of a skip we cannot
    # justify is a silent coverage gap, the cost of one extra fetch is nothing.
    try:
        in_backoff = feeds_in_backoff(load_feed_health(), RSS_FEEDS)
    except Exception as e:
        in_backoff = {}
        SafeLogger.warn(
            "feed_backoff_check_failed",
            "Could not read feed history for backoff; fetching every feed",
            error_type=type(e).__name__,
            error_msg=str(e)[:200],
        )
    for url, failures in in_backoff.items():
        SafeLogger.info(
            "feed_backoff_skipped",
            "Skipping a feed that keeps failing; it will be retried",
            feed=url,
            consecutive_failures=failures,
        )
    feeds_to_fetch = [url for url in RSS_FEEDS if url not in in_backoff]

    async def _fetch_with_semaphore(url: str):
        async with semaphore:
            return await fetch_single_feed(client, url, timeout=timeout)

    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=timeout,
        limits=limits
    ) as client:
        tasks = [_fetch_with_semaphore(url) for url in feeds_to_fetch]
        results = await asyncio.gather(*tasks)

    # Record per-feed outcomes for the weekly health view.
    try:
        feed_health, feed_health_trusted = load_feed_health_strict()
        for result in results:
            record_feed_attempt(feed_health, result)
        if feed_health_trusted:
            save_feed_health(feed_health)
        else:
            # Writing here would persist a synthesised-empty or stale-local
            # snapshot over real history in the Gist. One run of missing
            # telemetry is the cheaper loss.
            SafeLogger.error(
                "feed_health_save_skipped",
                "Feed-health state was untrusted; skipping the save to protect stored history",
            )
        # Surface any feed that has been silently failing across the window (see
        # check_feed_health_alerts) — a dead feed like the removed Anthropic
        # news.rss otherwise stays invisible until someone notices the gap in
        # coverage. Scoped to RSS_FEEDS so a just-removed feed's stale failure
        # window does not alert forever.
        check_feed_health_alerts(feed_health, RSS_FEEDS)
    except Exception as e:
        SafeLogger.warn(
            "feed_health_record_failed",
            "Feed health telemetry skipped",
            error_type=type(e).__name__,
            error_msg=str(e)[:200],
        )

    all_raw = [item for result in results for item in result.entries]
    seen: dict = {}
    for item in all_raw:
        key = canonical_url(item['link'])
        if key in seen:
            seen[key]['source_feeds'] = list(set(seen[key]['source_feeds'] + item['source_feeds']))
            # Feed order must not decide whether the writer gets the article or a teaser (#338 review).
            if len(item.get('content', '')) > len(seen[key].get('content', '')):
                seen[key]['content'] = item['content']
        else:
            seen[key] = item
    seen_canonical = {canonical_url(link) for link in seen_links}
    unique_unseen = [i for i in seen.values() if canonical_url(i['link']) not in seen_canonical]

    # Cross-publisher consensus: mark stories that multiple distinct publishers
    # cover under different URLs, before scoring reads the signal.
    annotate_cross_publisher_consensus(unique_unseen)

    # Apply Sage Scoring
    for item in unique_unseen:
        item['score'] = calculate_relevance_score(item, item['pub_date'], recent_topics)
    
    # One aggregate line for the loose-match measurement set by scoring. Tells
    # us, over the week after this lands, how much the old substring rule was
    # paying out on words that merely contained a keyword.
    substring_only: Dict[str, int] = {}
    for item in unique_unseen:
        for kw in item.get('keyword_substring_only') or []:
            substring_only[kw] = substring_only.get(kw, 0) + 1
    if substring_only:
        SafeLogger.info(
            "keyword_substring_only_matches",
            "Keywords the old substring rule would have scored",
            items_scored=len(unique_unseen),
            affected_items=sum(1 for i in unique_unseen if i.get('keyword_substring_only')),
            by_keyword=dict(sorted(substring_only.items(), key=lambda kv: -kv[1])),
        )

    ranked = sorted(unique_unseen, key=lambda x: x['score'], reverse=True)

    # Source-mixed shortlist: gem floor AND cap, plus a primary-source floor.
    # See select_candidates — this replaced a bare ranked[:limit] whose only
    # correction was to guarantee arXiv a seat, with nothing guaranteeing one to
    # a primary source.
    return select_candidates(ranked, limit)
