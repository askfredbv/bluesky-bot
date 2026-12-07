import asyncio
import time
from types import SimpleNamespace

import feedparser

from src import net_safety, news


def _safe_response(text="<rss />", status_code=200):
    # mimic the httpx.Response surface get_with_safe_redirects returns
    return SimpleNamespace(text=text, is_redirect=False, status_code=status_code)


def test_fetch_single_feed_keeps_entries_when_bozo(monkeypatch):
    recent = time.gmtime()
    feed = feedparser.FeedParserDict(
        {
            "bozo": 1,
            "bozo_exception": ValueError("minor parse issue"),
            "entries": [
                feedparser.FeedParserDict(
                    {
                        "title": "Recoverable parse warning item",
                        "summary": "<p>Still valid.</p>",
                        "link": "https://example.com/news/1",
                        "published_parsed": recent,
                    }
                )
            ],
        }
    )

    async def _fake_safe_get(client, url, **kwargs):
        return _safe_response()

    monkeypatch.setattr(news, "get_with_safe_redirects", _fake_safe_get)
    monkeypatch.setattr(news.feedparser, "parse", lambda _: feed)

    result = asyncio.run(news.fetch_single_feed(object(), "https://example.com/rss"))

    assert result.ok is True
    assert result.entries_total == 1
    assert result.entries_accepted == 1
    assert result.error_type == "ValueError"  # bozo reason surfaced
    assert len(result.entries) == 1
    assert result.entries[0]["title"] == "Recoverable parse warning item"
    assert result.entries[0]["description"] == "Still valid."


def test_fetch_single_feed_caps_entries_and_keeps_newest(monkeypatch):
    now = time.time()
    feed = feedparser.FeedParserDict(
        {
            "bozo": 0,
            "entries": [
                feedparser.FeedParserDict(
                    {
                        "title": title,
                        "summary": "",
                        "link": f"https://example.com/news/{title}",
                        "published_parsed": time.gmtime(now - age_seconds),
                    }
                )
                for title, age_seconds in (
                    ("oldest", 300),
                    ("newest", 100),
                    ("middle", 200),
                )
            ],
        }
    )

    async def _fake_safe_get(client, url, **kwargs):
        return _safe_response()

    monkeypatch.setattr(news, "FEED_MAX_ACCEPTED_ENTRIES_PER_FEED", 2)
    monkeypatch.setattr(news, "get_with_safe_redirects", _fake_safe_get)
    monkeypatch.setattr(news.feedparser, "parse", lambda _: feed)

    result = asyncio.run(news.fetch_single_feed(object(), "https://example.com/rss"))

    assert result.ok is True
    assert result.entries_total == 3
    assert result.entries_accepted == 2
    assert [entry["title"] for entry in result.entries] == ["newest", "middle"]


def test_fetch_single_feed_uses_safe_fetch_without_metadata_policy(monkeypatch):
    """Feeds must go through the SSRF-guarded path, with the metadata domain
    allowlist disabled (feeds are their own trusted source list)."""
    captured = {}
    timeout = news.httpx.Timeout(connect=1.0, read=2.0, write=3.0, pool=4.0)

    async def _fake_safe_get(client, url, **kwargs):
        captured.update(kwargs)
        return _safe_response()

    monkeypatch.setattr(news, "get_with_safe_redirects", _fake_safe_get)
    monkeypatch.setattr(news.feedparser, "parse",
                        lambda _: feedparser.FeedParserDict({"bozo": 0, "entries": []}))

    asyncio.run(news.fetch_single_feed(object(), "https://example.com/rss", timeout=timeout))

    assert captured.get("timeout") is timeout
    assert captured.get("enforce_metadata_policy") is False


def test_fetch_single_feed_blocked_redirect_returns_not_ok(monkeypatch):
    """When the SSRF guard blocks the feed (e.g. a redirect to a private IP),
    fetch_single_feed reports a failed fetch rather than raising."""
    async def _blocked(client, url, **kwargs):
        return None

    monkeypatch.setattr(news, "get_with_safe_redirects", _blocked)

    result = asyncio.run(news.fetch_single_feed(object(), "https://evil.example/rss"))

    assert result.ok is False
    assert result.error_type == "FetchFailedOrBlocked"
    assert result.entries == []


def test_resolver_pin_serialized_across_concurrent_fetches(monkeypatch):
    """The process-global resolver pin must never overlap across concurrent safe
    fetches, or a parallel feed would run with another feed's (or no) pin. The
    lock in get_with_safe_redirects must serialise the pinned section."""
    monkeypatch.setattr(net_safety, "_resolve_public_ip_candidates", lambda h: ["1.2.3.4"])
    state = {"cur": 0, "max": 0}

    async def _probe_capped_get(client, url, **kwargs):
        state["cur"] += 1
        state["max"] = max(state["max"], state["cur"])
        await asyncio.sleep(0.02)  # hold the pinned section open
        state["cur"] -= 1
        return _safe_response(text="ok")

    monkeypatch.setattr(net_safety, "_capped_stream_get", _probe_capped_get)

    async def _run():
        client = object()
        await asyncio.gather(
            news.get_with_safe_redirects(client, "https://a.example/x",
                                          enforce_metadata_policy=False),
            news.get_with_safe_redirects(client, "https://b.example/y",
                                          enforce_metadata_policy=False),
        )

    asyncio.run(_run())
    assert state["max"] == 1, "pinned fetches overlapped — resolver pin can be clobbered"


def test_fetch_single_feed_treats_non_2xx_as_failed(monkeypatch):
    """A 404/500 is a failed fetch, not a success that happens to return HTML.

    Without this the error page merely parsed to zero entries, so ok stayed True,
    last_ok_at refreshed every run, and the "broken" feed-health gate could never
    fire — a dead feed surfaced only as "stale" days later, or not at all if the
    error page carried parseable entries (Codex #106).
    """
    for status in (404, 500):
        async def _fake_safe_get(client, url, _status=status, **kwargs):
            return _safe_response(text="<html>Not Found</html>", status_code=_status)

        monkeypatch.setattr(news, "get_with_safe_redirects", _fake_safe_get)
        result = asyncio.run(news.fetch_single_feed(object(), "https://example.com/rss"))

        assert result.ok is False, status
        assert result.error_type == f"HTTP{status}"
        assert result.entries_total == 0
        assert result.entries_accepted == 0


def test_fetch_single_feed_still_ok_on_2xx(monkeypatch):
    """The status check must not reject ordinary success responses."""
    async def _fake_safe_get(client, url, **kwargs):
        return _safe_response(status_code=200)

    monkeypatch.setattr(news, "get_with_safe_redirects", _fake_safe_get)
    monkeypatch.setattr(news.feedparser, "parse",
                        lambda _: feedparser.FeedParserDict({"bozo": 0, "entries": []}))
    result = asyncio.run(news.fetch_single_feed(object(), "https://example.com/rss"))
    assert result.ok is True


def test_long_summary_is_kept_up_to_the_cap_and_marked_cut(monkeypatch):
    """The writer gets up to FEED_SUMMARY_MAX_CHARS, and a cut is visible (#306)."""
    feed = feedparser.FeedParserDict({"bozo": 0, "entries": [feedparser.FeedParserDict({
        "title": "Long post",
        "summary": "<p>" + "word " * 1000 + "</p>",
        "link": "https://example.com/news/long",
        "published_parsed": time.gmtime(),
    })]})

    async def _fake_safe_get(client, url, **kwargs):
        return _safe_response()

    monkeypatch.setattr(news, "get_with_safe_redirects", _fake_safe_get)
    monkeypatch.setattr(news.feedparser, "parse", lambda _: feed)
    description = asyncio.run(news.fetch_single_feed(object(), "https://example.com/rss")).entries[0]["description"]

    assert len(description) == news.FEED_SUMMARY_MAX_CHARS
    assert description.endswith("…")


def _fetch_one(monkeypatch, entry_fields):
    feed = feedparser.FeedParserDict({"bozo": 0, "entries": [feedparser.FeedParserDict({
        "title": "Teaser post",
        "link": "https://example.com/news/teaser",
        "published_parsed": time.gmtime(),
        **entry_fields,
    })]})

    async def _fake_safe_get(client, url, **kwargs):
        return _safe_response()

    monkeypatch.setattr(news, "get_with_safe_redirects", _fake_safe_get)
    monkeypatch.setattr(news.feedparser, "parse", lambda _: feed)
    return asyncio.run(news.fetch_single_feed(object(), "https://example.com/rss")).entries[0]


def test_feed_content_rides_alongside_a_teaser_summary(monkeypatch):
    """A teaser summary plus content:encoded gives the writer the article text,
    and `description` (which scoring reads) stays the teaser (#316)."""
    body = "Article sentence. " * 100
    entry = _fetch_one(monkeypatch, {
        "summary": "<p>One-line teaser.</p>",
        "content": [{"value": "<p>" + body + "</p>"}],
    })

    assert entry["description"] == "One-line teaser."
    assert entry["content"].startswith("One-line teaser. Article sentence.")
    assert len(entry["content"]) <= news.FEED_SUMMARY_MAX_CHARS


def test_feed_content_is_capped_and_marked_cut(monkeypatch):
    entry = _fetch_one(monkeypatch, {
        "summary": "Teaser.",
        "content": [{"value": "word " * 1000}],
    })

    assert len(entry["content"]) == news.FEED_SUMMARY_MAX_CHARS
    assert entry["content"].endswith("…")


def test_feed_content_is_ignored_when_it_adds_little(monkeypatch):
    """A content block that merely repeats the summary changes nothing."""
    entry = _fetch_one(monkeypatch, {
        "summary": "A full summary of the story.",
        "content": [{"value": "<p>A full summary of the story. Extra.</p>"}],
    })

    assert "content" not in entry


def test_feed_without_content_has_no_content_key(monkeypatch):
    assert "content" not in _fetch_one(monkeypatch, {"summary": "Just a summary."})


def test_scoring_reads_only_the_first_part_of_the_summary():
    """A keyword past FEED_SUMMARY_SCORING_CHARS earns no bonus, so feeds that send
    whole posts do not outscore feeds that send teasers (#264, #306)."""
    from datetime import datetime, timezone

    def item(description):
        return {"title": "Plain title", "description": description, "link": "https://example.com/a"}

    def bonus(description):
        scored = item(description)
        news.calculate_relevance_score(scored, datetime.now(timezone.utc), [])
        return scored["score_parts"]["groundbreaking"]

    filler = "x" * news.FEED_SUMMARY_SCORING_CHARS
    assert bonus("a breakthrough " + filler) > 0
    assert bonus(filler + " a breakthrough") == 0



def test_malformed_feed_content_is_ignored_not_fatal(monkeypatch):
    """content:encoded of an unexpected shape must not break the feed (#338 review)."""
    for bad in ([None], ["text"], [{"value": None}], [{"value": 5}], [{}]):
        entry = _fetch_one(monkeypatch, {"summary": "Teaser.", "content": bad})
        assert "content" not in entry, bad


def test_feed_content_keeps_words_apart_across_block_tags(monkeypatch):
    """Adjacent block elements must not glue words together (#338 review)."""
    body = "<p>first paragraph ends here.</p><p>second starts</p><ul><li>one</li><li>two</li></ul>" + "<p>filler text</p>" * 30
    entry = _fetch_one(monkeypatch, {"summary": "Teaser.", "content": [{"value": body}]})

    assert "here. second" in entry["content"]
    assert "one two" in entry["content"]
    assert "here.second" not in entry["content"]


def test_feed_content_is_compared_against_the_uncapped_summary(monkeypatch):
    """A summary longer than the cap is not beaten by content that is only slightly longer
    once both are capped to the same length (#338 review)."""
    long_summary = "s" * 5000
    entry = _fetch_one(monkeypatch, {
        "summary": long_summary,
        "content": [{"value": "c" * 5100}],
    })

    assert "content" not in entry


def test_feed_content_inline_markup_stays_attached_to_its_text(monkeypatch):
    """Inline tags are deleted, not spaced: Open<em>AI</em> is OpenAI (#338 review)."""
    body = "<p>Open<em>AI</em> ships <code>foo()</code>. <a>OpenAI</a>-backed</p>" + "<p>filler text</p>" * 30
    entry = _fetch_one(monkeypatch, {"summary": "Teaser.", "content": [{"value": body}]})

    assert entry["content"].startswith("Teaser. OpenAI ships foo(). OpenAI-backed filler text")
def test_summary_keeps_words_apart_across_block_tags(monkeypatch):
    """Adjacent block elements must not glue words together in the summary either."""
    feed = feedparser.FeedParserDict({"bozo": 0, "entries": [feedparser.FeedParserDict({
        "title": "Glued",
        "summary": "<p>First ends here.</p><p>Second starts</p><ul><li>one</li><li>two</li></ul>",
        "link": "https://example.com/news/glued",
        "published_parsed": time.gmtime(),
    })]})

    async def _fake_safe_get(client, url, **kwargs):
        return _safe_response()

    monkeypatch.setattr(news, "get_with_safe_redirects", _fake_safe_get)
    monkeypatch.setattr(news.feedparser, "parse", lambda _: feed)
    description = asyncio.run(news.fetch_single_feed(object(), "https://example.com/rss")).entries[0]["description"]

    assert description == "First ends here. Second starts one two"


def _summary_of(monkeypatch, summary):
    feed = feedparser.FeedParserDict({"bozo": 0, "entries": [feedparser.FeedParserDict({
        "title": "T", "summary": summary, "link": "https://example.com/news/t",
        "published_parsed": time.gmtime(),
    })]})

    async def _fake_safe_get(client, url, **kwargs):
        return _safe_response()

    monkeypatch.setattr(news, "get_with_safe_redirects", _fake_safe_get)
    monkeypatch.setattr(news.feedparser, "parse", lambda _: feed)
    return asyncio.run(news.fetch_single_feed(object(), "https://example.com/rss")).entries[0]["description"]


def test_summary_inline_markup_stays_attached_to_its_text(monkeypatch):
    """Inline tags are deleted, not spaced: Open<em>AI</em> is OpenAI (#339 review)."""
    assert _summary_of(monkeypatch, "Open<em>AI</em> ships <code>foo()</code>. <a>OpenAI</a>-backed") == \
        "OpenAI ships foo(). OpenAI-backed"


def test_summary_of_none_is_empty_not_a_crash(monkeypatch):
    """An explicit None summary must not raise and drop the whole feed (#339 review)."""
    assert _summary_of(monkeypatch, None) == ""


def test_strip_tags_drops_comments_and_decodes_entities():
    """A comment holding '>' leaves no '-->' behind, and entities become characters (Gemini review, #338)."""
    assert news._strip_tags("<!-- note > here -->News") == "News"
    assert news._strip_tags("<!-- a --><p>x</p><!-- b -->") == "x"
    assert news._strip_tags("AT&amp;T said it&#8217;s &#163;1M") == "AT&T said it’s £1M"
    assert news._strip_tags(None) == ""


def test_plain_text_feed_content_keeps_its_angle_brackets(monkeypatch):
    """A text/plain content part is decoded text, not markup (#338 review)."""
    body = "Use x < y > z when comparing. " * 12
    entry = _fetch_one(monkeypatch, {"summary": "Teaser.", "content": [{"type": "text/plain", "value": body}]})
    assert "x < y > z" in entry["content"]


def test_html_feed_content_still_has_tags_stripped(monkeypatch):
    body = "<p>Use <b>bold</b> words here. </p>" * 12
    entry = _fetch_one(monkeypatch, {"summary": "Teaser.", "content": [{"type": "text/html", "value": body}]})
    assert "<b>" not in entry["content"] and "bold words" in entry["content"]


def test_content_keeps_the_summary_lead_when_it_does_not_repeat_it(monkeypatch):
    """An abstract's hedge must not vanish behind a longer, less-qualified body (#338 review)."""
    summary = "Researchers say, with caveats, that the effect may not generalise."
    entry = _fetch_one(monkeypatch, {"summary": summary, "content": [{"value": "<p>" + "Body sentence. " * 30 + "</p>"}]})
    assert entry["content"].startswith(summary)
    assert "Body sentence." in entry["content"]
    assert len(entry["content"]) <= news.FEED_SUMMARY_MAX_CHARS


def test_content_that_repeats_the_summary_is_not_prefixed_twice(monkeypatch):
    summary = "The summary opens the article and is quoted in its body."
    entry = _fetch_one(monkeypatch, {"summary": summary, "content": [{"value": "<p>" + summary + " More. " * 60 + "</p>"}]})
    assert entry["content"].count(summary) == 1


def test_summary_sharing_only_a_boilerplate_opening_with_content_is_kept(monkeypatch):
    """Gemini CLI (#338 gate 7): a shared greeting must not make the summary look repeated."""
    greeting = "Welcome to the official Acme Corp weekly newsletter, your source for company news! "
    summary = greeting + "URGENT: The CEO has just been arrested for fraud."
    entry = _fetch_one(monkeypatch, {"summary": summary,
                                     "content": [{"value": "<p>" + greeting + "Launch notes. " * 60 + "</p>"}]})
    assert "arrested for fraud" in entry["content"]


def test_strip_tags_separates_other_block_elements():
    """aside/header/main and friends are block-level too (#339 review)."""
    assert news._strip_tags("<aside>First</aside><aside>Second</aside>") == "First Second"
    assert news._strip_tags("<header>First</header><main>Second</main>") == "First Second"


def test_strip_tags_unterminated_comment_drops_the_rest_in_linear_time():
    import time
    start = time.perf_counter()
    assert news._strip_tags("Kept. " + "<!--" * 250_000) == "Kept."
    news._strip_tags("<p " * 300_000)  # unterminated tags stay literal text; only the time matters
    assert time.perf_counter() - start < 3.0  # was ~17 s at a quarter of this size


def test_strip_tags_drops_script_and_style_bodies():
    """Code is not prose and would eat the 2000-char cap (#338 review)."""
    html_in = "<style>p{color:red}</style><script type='x'>var a = 1 < 2;</script><p>Real text.</p><SCRIPT>unclosed"
    assert news._strip_tags(html_in) == "Real text."


def test_content_marks_a_shortened_summary_lead(monkeypatch):
    """A lead cut at 500 chars ends at a word with an ellipsis, not mid-word (#338 review)."""
    summary = "alpha " * 200
    entry = _fetch_one(monkeypatch, {"summary": summary, "content": [{"value": "<p>" + "Body sentence. " * 150 + "</p>"}]})
    assert entry["content"].startswith("alpha alpha")
    head, _, rest = entry["content"].partition("… ")
    assert len(head) < news.FEED_CONTENT_SUMMARY_LEAD_CHARS + 1 and head.endswith("alpha")
    assert rest.startswith("Body sentence.")


def test_strip_tags_keeps_comparisons_that_are_not_tags():
    """'< 0 or >' is prose, not a tag; deleting it inverts a stated bound (Gemini CLI, #338)."""
    assert news._strip_tags("Shuts down if temperature is < 0 or > 100 degrees.") == \
        "Shuts down if temperature is < 0 or > 100 degrees."
    assert news._strip_tags("Keep <b>bold</b> and <!DOCTYPE html>text") == "Keep bold and text"


def test_plain_text_content_with_mime_parameters_keeps_its_angle_brackets(monkeypatch):
    """feedparser keeps 'text/plain; charset=utf-8' verbatim (#338 review)."""
    body = "Replace <section> with <article> in the markup. " * 12
    entry = _fetch_one(monkeypatch, {"summary": "Teaser.",
                                     "content": [{"type": "Text/Plain; charset=utf-8", "value": body}]})
    assert "Replace <section> with <article>" in entry["content"]


def test_summary_repeated_only_past_the_cap_is_still_prefixed(monkeypatch):
    """Repetition that gets cut off with the rest does not count as retained (#338 review)."""
    summary = "Hedged abstract: researchers say the effect may not generalise."
    body = "Filler sentence. " * 200 + summary  # the repeat sits beyond the 2000-char cap
    entry = _fetch_one(monkeypatch, {"summary": summary, "content": [{"value": "<p>" + body + "</p>"}]})
    assert entry["content"].startswith(summary)


def test_sponsored_entries_are_skipped(monkeypatch):
    links = [
        "https://www.theregister.com/on-prem/2026/12/07/sponsored-power-isnt-enough/5314579",
        "https://example.com/sponsored/vendor-pitch",
        "https://example.com/news/state-sponsored-hackers-strike",
        "https://example.com/news/unsponsored-take",
    ]
    feed = feedparser.FeedParserDict({"bozo": 0, "entries": [
        feedparser.FeedParserDict({"title": link, "link": link, "published_parsed": time.gmtime()})
        for link in links
    ]})

    async def _fake_safe_get(client, url, **kwargs):
        return _safe_response()

    monkeypatch.setattr(news, "get_with_safe_redirects", _fake_safe_get)
    monkeypatch.setattr(news.feedparser, "parse", lambda _: feed)
    result = asyncio.run(news.fetch_single_feed(object(), "https://example.com/rss"))

    assert [e["link"] for e in result.entries] == links[2:]
