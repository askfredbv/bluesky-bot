"""Refresh MOMENTUM_PRODUCTS from the live news cycle.

`MOMENTUM_PRODUCTS` in `config.py` is the list of flagship AI product / model
names that earn a scoring bonus (gpt-5, claude 4, …). It was maintained by hand
"quarterly", so it drifts: last year's flagships stop being news and this
year's aren't boosted. This script reads recent RSS headlines, asks Gemini for
the currently-trending flagship names, sanitises them hard, and rewrites the
list in `config.py`.

Idea borrowed from strike007-3000/BluBot's weekly config updater — adapted to
this repo's discipline: the workflow opens a **PR** (never pushes to main), so
every change goes through Codex + CI + a human merge, and the AI output is
strictly sanitised before it is ever written into source.

Run: `python -m scripts.refresh_momentum` (needs GEMINI_API_KEY; the key is
IP-restricted, so it only reaches the API from the GitHub runners). A genuinely
thin headline set or unchanged list is a successful skip. Missing credentials,
an exhausted model chain, invalid model responses and write failures are errors.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

import feedparser
import httpx

sys.path.append(str(Path(__file__).resolve().parent.parent))

from src.agents import _thinking_budget_for  # noqa: E402  (reuse canonical rule)
from src.config import (  # noqa: E402
    FEED_REQUEST_CONNECT_TIMEOUT_SECONDS,
    FEED_REQUEST_POOL_TIMEOUT_SECONDS,
    FEED_REQUEST_READ_TIMEOUT_SECONDS,
    FEED_REQUEST_WRITE_TIMEOUT_SECONDS,
    GEMINI_MODEL_PRIORITY,
    RSS_FEEDS,
)
from src.logger import SafeLogger  # noqa: E402
from src.net_safety import get_with_safe_redirects  # noqa: E402
from scripts.momentum_artifact import (  # noqa: E402
    MAX_HEADLINES,
    MIN_HEADLINES,
    MIN_PRODUCTS,
    PROMPT as _PROMPT,
    parse_json_array as _parse_json_array,
    rewrite_momentum_products,
    sanitize_products,
    write_headlines_artifact,
)

CONFIG_PATH = Path(__file__).resolve().parent.parent / "src" / "config.py"

_FEED_TIMEOUT = httpx.Timeout(
    connect=FEED_REQUEST_CONNECT_TIMEOUT_SECONDS,
    read=FEED_REQUEST_READ_TIMEOUT_SECONDS,
    write=FEED_REQUEST_WRITE_TIMEOUT_SECONDS,
    pool=FEED_REQUEST_POOL_TIMEOUT_SECONDS,
)


async def _fetch_headlines() -> list[str]:
    """Pull the first few headlines from each configured feed, in parallel.

    Routed through ``get_with_safe_redirects`` -- the same guard the daily feed
    path uses in ``src/news.py``: public-address validation, DNS pinning,
    per-hop redirect and scheme checks, and a body-size cap. This script used
    to call ``client.get`` directly with ``follow_redirects=True``, so a
    scheduled job reached the open network with none of the controls the rest
    of the repo goes through, including the one that blocks a compromised feed
    origin from redirecting the runner at an internal address. Flagged by an
    external scan, 2026-10-13.

    Entry selection is deliberately unchanged: the first 5 entries of each
    feed, no date filter. Reusing ``fetch_single_feed`` would have brought the
    safe fetch for free but also its 2-day lookback, which is the daily path's
    requirement and not this weekly job's -- it could thin the headline set
    under MIN headlines and turn a refresh into a skip.
    """
    async def one(client: httpx.AsyncClient, url: str) -> list[str]:
        try:
            resp = await get_with_safe_redirects(
                client, url, timeout=_FEED_TIMEOUT, enforce_metadata_policy=False)
            if resp is None:
                # None covers both a security block and an ordinary transport
                # failure; get_with_safe_redirects logs which one it was.
                SafeLogger.warn("momentum_feed_fetch_blocked",
                                "Feed fetch failed or was blocked (see prior log for cause)",
                                url=url)
                return []
            if not (200 <= resp.status_code < 300):
                SafeLogger.warn("momentum_feed_http_error",
                                "Feed returned a non-success HTTP status",
                                url=url, status_code=resp.status_code)
                return []
            feed = feedparser.parse(resp.content)
            return [t for e in feed.entries[:5] if (t := getattr(e, "title", "").strip())]
        except Exception as exc:  # best-effort per feed
            SafeLogger.warn("momentum_feed_fetch_failed", "Feed fetch failed",
                            url=url, error_type=type(exc).__name__, error_msg=str(exc)[:200])
            return []

    # follow_redirects stays off: get_with_safe_redirects walks the chain
    # itself so it can validate every hop. A client that followed redirects on
    # its own would skip exactly those checks.
    async with httpx.AsyncClient(follow_redirects=False, timeout=_FEED_TIMEOUT) as client:
        results = await asyncio.gather(*(one(client, u) for u in RSS_FEEDS))
    headlines: list[str] = [h for sub in results for h in sub]
    return headlines[:MAX_HEADLINES]


def _ask_gemini(api_key: str, headlines: list[str]) -> list[str]:
    """Ask the model chain for trending flagship names; return sanitised names.

    Failover only ends when a model yields at least MIN_PRODUCTS *usable* names.
    A response that parses to a nonempty list but sanitises to too few (garbage,
    over-long, or injection-shaped entries) is not a success — keep trying the
    next model. Raise after every model has failed or returned invalid data so
    automation cannot report a successful refresh without a trusted result.
    """
    from google import genai
    from google.genai import types as genai_types

    client = genai.Client(api_key=api_key)
    task = _PROMPT.format(headlines="\n".join(headlines))
    saw_invalid_response = False
    saw_api_error = False
    for model in GEMINI_MODEL_PRIORITY:
        try:
            # Pin thinking budget (canonical rule from agents.py): the 3.x/2.5
            # chain runs thinking by default, which would eat the 512-token cap
            # and can return empty output. None => send no thinking_config.
            config: genai_types.GenerateContentConfigDict = {"max_output_tokens": 512}
            budget = _thinking_budget_for(model)
            if budget is not None:
                config["thinking_config"] = {"thinking_budget": budget}
            resp = client.models.generate_content(
                model=model, contents=task, config=config)
            text = (resp.text or "").strip()
            cleaned = sanitize_products(_parse_json_array(text) or [])
            if len(cleaned) >= MIN_PRODUCTS:
                SafeLogger.info("momentum_model_used", "Model returned usable names",
                                model=model, count=len(cleaned))
                return cleaned
            saw_invalid_response = True
            SafeLogger.warn("momentum_model_thin",
                            "Too few usable names, trying next model",
                            model=model, count=len(cleaned))
        except Exception as exc:
            saw_api_error = True
            SafeLogger.warn("momentum_model_failed", "Model call failed",
                            model=model, error_type=type(exc).__name__, error_msg=str(exc)[:200])
    if saw_invalid_response:
        raise ValueError("Gemini model chain returned no trusted candidate")
    if saw_api_error:
        raise RuntimeError("all configured Gemini model calls failed")
    raise RuntimeError("no Gemini models are configured")


async def _run() -> int:
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        print("refresh_momentum: GEMINI_API_KEY not set — failing.")
        return 1

    headlines = await _fetch_headlines()
    if len(headlines) < MIN_HEADLINES:
        print(f"refresh_momentum: only {len(headlines)} headlines — too few, skipping.")
        return 0

    try:
        products = _ask_gemini(api_key, headlines)
    except (RuntimeError, ValueError) as exc:
        print(f"refresh_momentum: model chain failed ({type(exc).__name__}).")
        return 1

    source = CONFIG_PATH.read_text(encoding="utf-8")
    updated = rewrite_momentum_products(source, products)
    if updated == source:
        print("refresh_momentum: MOMENTUM_PRODUCTS already current — no change.")
        return 0

    CONFIG_PATH.write_text(updated, encoding="utf-8", newline="\n")
    print(f"refresh_momentum: updated MOMENTUM_PRODUCTS to {len(products)} names:")
    print("  " + ", ".join(products))
    return 0


async def _collect_headlines_artifact(output_directory: Path) -> int:
    headlines = await _fetch_headlines()
    write_headlines_artifact(output_directory, headlines)
    print(f"refresh_momentum: collected {len(headlines)} bounded headlines.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--headlines-artifact-dir", type=Path)
    args = parser.parse_args(argv)
    if args.headlines_artifact_dir is not None:
        return asyncio.run(_collect_headlines_artifact(args.headlines_artifact_dir))

    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:  # pragma: no cover
        pass
    return asyncio.run(_run())


if __name__ == "__main__":
    raise SystemExit(main())
