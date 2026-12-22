"""A bad OpenGraph thumbnail must not cost the card its headline.

get_link_metadata wrapped the whole scrape -- parse AND image fetch -- in one
try/except that returns the generic "Source Link" fallback. The thumbnail is an
enrichment; the title and description are the payload. Any failure downloading or
re-encoding the picture used to discard both, so an article whose OpenGraph tags
parsed perfectly well shipped a link card titled "Source Link".
"""

import io
import random

import pytest
from PIL import Image

from src import utils


class _Resp:
    def __init__(self, text: str = "", content: bytes = b"", status_code: int = 200):
        self.text = text
        self.content = content
        self.status_code = status_code

    def raise_for_status(self):
        return None


class _FakeClient:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


def _article_html() -> str:
    return (
        '<html><head>'
        '<meta property="og:title" content="The Real Headline"/>'
        '<meta property="og:description" content="The real description."/>'
        '<meta property="og:image" content="https://cdn.example.com/hero/story-123.jpg"/>'
        '</head></html>'
    )


def _truncated_png() -> bytes:
    """A PNG whose header parses but whose pixel data is cut short.

    Pillow decodes lazily: Image.open reads the header and succeeds, and the
    failure surfaces later at convert()/save(). That asymmetry is exactly what
    compress_image's original guard missed.
    """
    buf = io.BytesIO()
    Image.new("RGBA", (64, 64), (200, 30, 30, 255)).save(buf, format="PNG")
    raw = buf.getvalue()
    return raw[: len(raw) // 2]


def _patch_url_guards(monkeypatch):
    monkeypatch.setattr(utils, "is_safe_public_url", lambda _: True)
    monkeypatch.setattr(utils, "is_allowed_metadata_fetch_url", lambda _: True)
    monkeypatch.setattr(utils.httpx, "AsyncClient", lambda *a, **kw: _FakeClient())


def test_compress_image_returns_original_bytes_on_a_truncated_file(monkeypatch):
    """compress_image must never raise -- is_usable_image's docstring, and every
    caller, rely on 'returns the ORIGINAL bytes when Pillow cannot open or shrink
    them'. The guard used to cover only Image.open, so a lazy-decode failure at
    convert()/save() escaped instead."""
    broken = _truncated_png()

    events = []
    monkeypatch.setattr(utils.SafeLogger, "warn", lambda event, *a, **k: events.append(event))

    # max_size_kb=0: this input is tiny, and an image already under budget now
    # passes straight through undecoded, which would let the test pass without
    # ever reaching the lazy-decode failure it exists to guard.
    result = utils.compress_image(broken, max_size_kb=0)

    assert result == broken  # original bytes back, no exception
    assert "image_compress_failed" in events, "the decode path was never exercised"


def test_a_small_image_passes_through_untouched():
    """Deliberate change (freeze audit C3): an image already under budget comes
    back as-is. The old compress_image re-encoded it anyway, losing quality for
    nothing; this replaced a test that pinned that behaviour."""
    buf = io.BytesIO()
    Image.new("RGB", (400, 400), (10, 120, 200)).save(buf, format="PNG")
    original = buf.getvalue()

    assert utils.compress_image(original) is original


def test_an_la_image_is_converted_and_shrunk():
    """The old compress_image converted only RGBA and P, so an LA (greyscale plus
    alpha) image could not be encoded as JPEG at all and came back as the
    original, over-budget bytes."""
    side = 300
    img = Image.frombytes("LA", (side, side), random.Random(7).randbytes(side * side * 2))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    original = buf.getvalue()
    assert len(original) > 60 * 1024

    result = utils.compress_image(original, max_size_kb=60)

    assert len(result) <= 60 * 1024
    assert utils.is_usable_image(result)


@pytest.mark.asyncio
async def test_metadata_survives_a_failed_thumbnail_fetch(monkeypatch):
    """A dropped connection on the image costs the picture, not the headline."""
    _patch_url_guards(monkeypatch)

    async def fake_safe_redirects(client, url, **kwargs):
        if "article" in url:
            return _Resp(text=_article_html())
        raise ConnectionError("connection reset by peer")

    monkeypatch.setattr(utils, "get_with_safe_redirects", fake_safe_redirects)

    meta = await utils.get_link_metadata("https://example.com/article")

    assert meta["title"] == "The Real Headline"
    assert meta["description"] == "The real description."
    assert meta["image_data"] is None
    assert meta["url"] == "https://example.com/article"


@pytest.mark.asyncio
async def test_metadata_survives_a_failed_compression(monkeypatch):
    """Defence in depth: compress_image no longer raises, but get_link_metadata
    must not depend on that to keep the article's own metadata."""
    _patch_url_guards(monkeypatch)

    async def fake_safe_redirects(client, url, **kwargs):
        if "article" in url:
            return _Resp(text=_article_html())
        return _Resp(content=b"x" * (901 * 1024))  # over the compression threshold

    def boom(*_a, **_k):
        raise OSError("image file is truncated")

    monkeypatch.setattr(utils, "get_with_safe_redirects", fake_safe_redirects)
    monkeypatch.setattr(utils, "compress_image", boom)

    meta = await utils.get_link_metadata("https://example.com/article")

    assert meta["title"] == "The Real Headline"
    assert meta["description"] == "The real description."
    assert meta["image_data"] is None


@pytest.mark.asyncio
async def test_a_genuinely_unreachable_article_still_falls_back(monkeypatch):
    """The fallback is still correct when the ARTICLE itself fails -- this change
    narrows what counts as a metadata failure, it does not remove the handler."""
    _patch_url_guards(monkeypatch)

    async def fake_safe_redirects(client, url, **kwargs):
        raise ConnectionError("host unreachable")

    monkeypatch.setattr(utils, "get_with_safe_redirects", fake_safe_redirects)

    meta = await utils.get_link_metadata("https://example.com/article")

    assert meta["title"] == "Source Link"
    assert meta["image_data"] is None


# ---------------------------------------------------------------------------
# C6 (2026-09-10): the publisher thumbnail is validated before it can reach
# upload_blob. It used to go through unchecked; an undecodable or oversized
# thumbnail failed at upload time, and, being non-empty, it also stopped the
# Curator's generated fallback image from firing.
# ---------------------------------------------------------------------------


def _noise_png(side: int) -> bytes:
    img = Image.frombytes("RGB", (side, side), random.Random(11).randbytes(side * side * 3))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.mark.asyncio
async def test_an_undecodable_thumbnail_is_dropped_but_the_article_is_kept(monkeypatch):
    _patch_url_guards(monkeypatch)

    async def fake_safe_redirects(client, url, **kwargs):
        if "article" in url:
            return _Resp(text=_article_html())
        return _Resp(content=b"<html>an error page, not an image</html>")

    monkeypatch.setattr(utils, "get_with_safe_redirects", fake_safe_redirects)

    meta = await utils.get_link_metadata("https://example.com/article")

    assert meta["title"] == "The Real Headline"
    assert meta["description"] == "The real description."
    assert meta["image_data"] is None


@pytest.mark.asyncio
async def test_an_oversized_thumbnail_that_cannot_be_shrunk_is_dropped(monkeypatch):
    """The size half of the check: still over Bluesky's ~976 KB blob limit after
    compression means the upload would be rejected anyway."""
    _patch_url_guards(monkeypatch)
    big = _noise_png(700)
    assert len(big) > 976 * 1024

    async def fake_safe_redirects(client, url, **kwargs):
        if "article" in url:
            return _Resp(text=_article_html())
        return _Resp(content=big)

    monkeypatch.setattr(utils, "get_with_safe_redirects", fake_safe_redirects)
    monkeypatch.setattr(utils, "compress_image", lambda data, **kwargs: data)  # "could not shrink it"

    meta = await utils.get_link_metadata("https://example.com/article")

    assert meta["image_data"] is None


@pytest.mark.asyncio
async def test_a_dropped_thumbnail_lets_the_curator_fallback_run(monkeypatch):
    """The consequence that matters. An unusable publisher thumbnail used to count
    as 'has a thumbnail', so main.py never ran the generated fallback and the
    card shipped with no picture at all."""
    import main

    _patch_url_guards(monkeypatch)

    async def fake_safe_redirects(client, url, **kwargs):
        if "article" in url:
            return _Resp(text=_article_html())
        return _Resp(content=b"not an image")

    async def fake_generate_post_image(*args, **kwargs):
        return b"generated-image"

    monkeypatch.setattr(utils, "get_with_safe_redirects", fake_safe_redirects)
    monkeypatch.setattr(main, "generate_post_image", fake_generate_post_image)
    monkeypatch.setattr(main, "compress_image", lambda data, **kwargs: data)
    monkeypatch.setattr(main, "is_usable_image", lambda *a, **k: True)

    link_meta = await utils.get_link_metadata("https://example.com/article")
    generated = await main._apply_curator_fallback_image(link_meta, "key", "The Real Headline")

    assert generated == b"generated-image"
    assert link_meta["image_data"] == b"generated-image"


@pytest.mark.asyncio
@pytest.mark.parametrize("head,expected", [
    ('<meta property="og:title" content="' + "A" * 500 + '">', "A" * 300),
    ("<title></title>", "Technical Insight"),
    ('<meta property="og:title">', "Technical Insight"),
    ('<meta property="og:title"><title>Real title</title>', "Real title"),
])
async def test_card_title_is_bounded_and_never_empty(monkeypatch, head, expected):
    _patch_url_guards(monkeypatch)

    async def fake_safe_redirects(client, url, **kwargs):
        return _Resp(text=head)

    monkeypatch.setattr(utils, "get_with_safe_redirects", fake_safe_redirects)
    meta = await utils.get_link_metadata("https://example.com/a")
    assert meta["title"] == expected
