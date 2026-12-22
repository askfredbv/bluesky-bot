"""Pure-stdlib boundary for momentum-refresh artifacts and Gemini generation.

The refresh workflow deliberately runs this module in the two jobs that hold
sensitive authority: the Gemini job and the repository writer.  Keep imports
here to the standard library and ``src.config`` so neither job needs to install
package-index code before handling a secret or a write token.
"""
from __future__ import annotations

import argparse
import ast
import http.client
import json
import os
import re
import ssl
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TypeAlias, cast
from urllib.parse import quote

from src.config import GEMINI_MODEL_PRIORITY


ARTIFACT_VERSION = 1
HEADLINES_FILENAME = "headlines.json"
CANDIDATE_FILENAME = "candidate.json"

MAX_HEADLINES = 150
MIN_HEADLINES = 10
MAX_HEADLINE_LEN = 1_000
MAX_PRODUCTS = 18
MIN_PRODUCTS = 8
MAX_NAME_LEN = 30

_MAX_HEADLINES_BYTES = 256 * 1024
_MAX_CANDIDATE_BYTES = 16 * 1024
_MAX_RESPONSE_BYTES = 1024 * 1024
_GEMINI_HOST = "generativelanguage.googleapis.com"
_GEMINI_TIMEOUT_SECONDS = 90
_SAFE_NAME = re.compile(r"^[a-z0-9][a-z0-9 .\-]{0,%d}$" % (MAX_NAME_LEN - 1))
_GEMINI_3_FLASH = re.compile(r"gemini-3(\.\d+)?-flash")

JsonScalar: TypeAlias = str | int | float | bool | None
JsonValue: TypeAlias = JsonScalar | list["JsonValue"] | dict[str, "JsonValue"]

PROMPT = (
    "From the AI/tech news headlines below, list the flagship AI products and "
    "models that are current momentum — the named systems a post about which is "
    "categorically more consequential than a generic 'new feature' story "
    "(e.g. gpt-5, claude 4, llama 4, gemini 3, grok 4, deepseek v4). Include "
    "both shipped and clearly-anticipated named systems. Exclude generic terms, "
    "companies, people, and events.\n\n"
    "Return ONLY a JSON array of 12-18 lowercase strings, no prose. Each string "
    "is a short product/model name (letters, digits, spaces, dots, hyphens only) "
    "that carries a version or qualifier: 'claude 5', not 'claude'."
    "\n\nHEADLINES:\n{headlines}"
)


def _decode_json(data: str | bytes) -> JsonValue:
    """Decode one JSON value while keeping its recursive type explicit."""
    return cast(JsonValue, json.loads(data))


def parse_json_array(text: str) -> list[JsonValue] | None:
    """Extract a JSON array of strings from model output, tolerating fences."""
    match = re.search(r"\[.*\]", text, re.DOTALL)
    if not match:
        return None
    try:
        data = _decode_json(match.group(0))
    except json.JSONDecodeError:
        return None
    return data if type(data) is list else None


def sanitize_products(raw: Sequence[object]) -> list[str]:
    """Keep only bounded, version-qualified product names safe for source."""
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            continue
        name = item.strip().lower()
        qualified = any(c.isdigit() for c in name) or " " in name or "-" in name
        if name and name not in seen and qualified and _SAFE_NAME.fullmatch(name):
            seen.add(name)
            out.append(name)
        if len(out) >= MAX_PRODUCTS:
            break
    return out


def _format_list_body(items: list[str]) -> str:
    lines = []
    for i in range(0, len(items), 5):
        chunk = ", ".join(f'"{item}"' for item in items[i:i + 5])
        lines.append(f"    {chunk},")
    return "\n".join(lines)


def rewrite_momentum_products(source: str, items: list[str]) -> str:
    """Replace only the MOMENTUM_PRODUCTS list body in config source."""
    pattern = re.compile(
        r"(MOMENTUM_PRODUCTS: List\[str\] = \[\n)(.*?)(\n\])", re.DOTALL)
    if not pattern.search(source):
        raise ValueError("MOMENTUM_PRODUCTS list literal not found in config source")
    return pattern.sub(
        lambda match: match.group(1) + _format_list_body(items) + match.group(3),
        source,
        count=1,
    )


def _prepare_output_directory(directory: Path) -> None:
    if directory.is_symlink():
        raise ValueError(f"artifact directory may not be a symlink: {directory}")
    directory.mkdir(parents=True, exist_ok=True)
    if not directory.is_dir() or any(directory.iterdir()):
        raise ValueError(f"artifact directory must be empty: {directory}")


def _write_artifact(directory: Path, filename: str,
                    payload: Mapping[str, object]) -> None:
    _prepare_output_directory(directory)
    encoded = json.dumps(payload, ensure_ascii=True, separators=(",", ":")) + "\n"
    (directory / filename).write_text(encoded, encoding="utf-8", newline="\n")


def _read_only_artifact(directory: Path, filename: str, max_bytes: int) -> JsonValue:
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError(f"artifact directory is not a real directory: {directory}")
    entries = list(directory.iterdir())
    if len(entries) != 1 or entries[0].name != filename:
        raise ValueError(f"artifact must contain only {filename}")
    artifact = entries[0]
    if artifact.is_symlink() or not artifact.is_file():
        raise ValueError(f"artifact must be a regular {filename} file")
    size = artifact.stat().st_size
    if size > max_bytes:
        raise ValueError(f"{filename} exceeds its size limit")
    try:
        return _decode_json(artifact.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{filename} is not valid UTF-8 JSON") from exc


def _validate_headlines(raw: object) -> list[str]:
    if type(raw) is not dict or set(raw) != {"version", "headlines"}:
        raise ValueError("headline artifact has unexpected fields")
    if type(raw["version"]) is not int or raw["version"] != ARTIFACT_VERSION:
        raise ValueError("headline artifact version is unsupported")
    headlines = raw["headlines"]
    if type(headlines) is not list or len(headlines) > MAX_HEADLINES:
        raise ValueError("headline artifact has an invalid item count")
    checked: list[str] = []
    for headline in headlines:
        if type(headline) is not str or not headline or headline != headline.strip():
            raise ValueError("headline artifact contains an invalid string")
        if len(headline) > MAX_HEADLINE_LEN or any(ord(char) < 32 for char in headline):
            raise ValueError("headline artifact contains an unsafe string")
        checked.append(headline)
    return checked


def write_headlines_artifact(directory: Path, headlines: list[str]) -> None:
    """Write the collector's bounded data-only handoff."""
    checked = _validate_headlines({"version": ARTIFACT_VERSION, "headlines": headlines})
    _write_artifact(
        directory,
        HEADLINES_FILENAME,
        {"version": ARTIFACT_VERSION, "headlines": checked},
    )


def read_headlines_artifact(directory: Path) -> list[str]:
    raw = _read_only_artifact(directory, HEADLINES_FILENAME, _MAX_HEADLINES_BYTES)
    return _validate_headlines(raw)


def _validate_candidate(raw: object) -> list[str]:
    if type(raw) is not dict or set(raw) != {"version", "products"}:
        raise ValueError("candidate artifact has unexpected fields")
    if type(raw["version"]) is not int or raw["version"] != ARTIFACT_VERSION:
        raise ValueError("candidate artifact version is unsupported")
    products = raw["products"]
    if type(products) is not list or not (MIN_PRODUCTS <= len(products) <= MAX_PRODUCTS):
        raise ValueError("candidate artifact has an invalid product count")
    checked = sanitize_products(products)
    if checked != products:
        raise ValueError("candidate artifact contains a non-canonical product name")
    return checked


def write_candidate_artifact(directory: Path, products: list[str]) -> None:
    """Write a validated candidate for the clean validator and writer jobs."""
    checked = _validate_candidate({"version": ARTIFACT_VERSION, "products": products})
    _write_artifact(
        directory,
        CANDIDATE_FILENAME,
        {"version": ARTIFACT_VERSION, "products": checked},
    )


def read_candidate_artifact(directory: Path) -> list[str]:
    raw = _read_only_artifact(directory, CANDIDATE_FILENAME, _MAX_CANDIDATE_BYTES)
    return _validate_candidate(raw)


def apply_candidate(candidate_directory: Path, config_path: Path) -> bool:
    """Independently validate and apply one candidate to the fixed config path."""
    products = read_candidate_artifact(candidate_directory)
    source = config_path.read_text(encoding="utf-8")
    updated = rewrite_momentum_products(source, products)
    ast.parse(updated, filename=str(config_path))
    if updated == source:
        return False
    config_path.write_text(updated, encoding="utf-8", newline="\n")
    return True


def _thinking_budget_for(model: str) -> int | None:
    return 0 if _GEMINI_3_FLASH.search(model.lower()) else None


def _request_model(model: str, task: str, api_key: str) -> str:
    generation_config: dict[str, object] = {"maxOutputTokens": 512}
    budget = _thinking_budget_for(model)
    if budget is not None:
        generation_config["thinkingConfig"] = {"thinkingBudget": budget}
    request_body = json.dumps({
        "contents": [{"parts": [{"text": task}]}],
        "generationConfig": generation_config,
    }).encode("utf-8")

    connection = http.client.HTTPSConnection(
        _GEMINI_HOST,
        timeout=_GEMINI_TIMEOUT_SECONDS,
        context=ssl.create_default_context(),
    )
    try:
        model_path = quote(model, safe="-._")
        connection.request(
            "POST",
            f"/v1beta/models/{model_path}:generateContent",
            body=request_body,
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": api_key,
            },
        )
        response = connection.getresponse()
        raw_response = response.read(_MAX_RESPONSE_BYTES + 1)
        if not 200 <= response.status < 300:
            raise RuntimeError(f"Gemini returned HTTP {response.status}")
        if len(raw_response) > _MAX_RESPONSE_BYTES:
            raise ValueError("Gemini response exceeds its size limit")
    finally:
        connection.close()

    payload = _decode_json(raw_response.decode("utf-8"))
    candidates = payload.get("candidates") if isinstance(payload, dict) else None
    if not isinstance(candidates, list):
        raise ValueError("Gemini response has no candidates")
    text_parts: list[str] = []
    for candidate in candidates:
        content = candidate.get("content") if isinstance(candidate, dict) else None
        if not isinstance(content, dict):
            continue
        parts = content.get("parts")
        if type(parts) is not list:
            continue
        for part in parts:
            if type(part) is not dict or part.get("thought") is True:
                continue
            text = part.get("text")
            if type(text) is str:
                text_parts.append(text)
    if not text_parts:
        raise ValueError("Gemini response has no text")
    return "".join(text_parts).strip()


def generate_candidate(headline_directory: Path, output_directory: Path) -> bool:
    """Generate one candidate without importing or installing third-party code."""
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set")
    headlines = read_headlines_artifact(headline_directory)
    if len(headlines) < MIN_HEADLINES:
        print(f"momentum_artifact: only {len(headlines)} headlines — skipping.")
        return False

    task = PROMPT.format(headlines="\n".join(headlines))
    saw_invalid_response = False
    saw_api_error = False
    for model in GEMINI_MODEL_PRIORITY:
        try:
            response = _request_model(model, task, api_key)
        except Exception as exc:  # best-effort model failover; never print secret-bearing data
            saw_api_error = True
            print(f"momentum_artifact: {model} failed ({type(exc).__name__}).")
            continue

        parsed = parse_json_array(response)
        products = sanitize_products(parsed or [])
        if parsed is None or len(products) < MIN_PRODUCTS:
            saw_invalid_response = True
            print(f"momentum_artifact: {model} returned no trusted candidate.")
            continue

        # This is deliberately outside the model-call exception handler. A disk
        # or artifact-boundary failure must stop the workflow, not look like a
        # provider failure and silently fall through to another model.
        write_candidate_artifact(output_directory, products)
        print(f"momentum_artifact: {model} returned {len(products)} usable names.")
        return True

    if saw_invalid_response:
        raise ValueError("Gemini model chain returned no trusted candidate")
    if saw_api_error:
        raise RuntimeError("all configured Gemini model calls failed")
    raise RuntimeError("no Gemini models are configured")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)

    generate_parser = subparsers.add_parser("generate")
    generate_parser.add_argument("headline_directory", type=Path)
    generate_parser.add_argument("output_directory", type=Path)

    apply_parser = subparsers.add_parser("apply")
    apply_parser.add_argument("candidate_directory", type=Path)
    apply_parser.add_argument("config_path", type=Path)

    args = parser.parse_args(argv)
    if args.command == "generate":
        generate_candidate(args.headline_directory, args.output_directory)
    else:
        changed = apply_candidate(args.candidate_directory, args.config_path)
        print("momentum_artifact: config updated." if changed
              else "momentum_artifact: config already current.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
