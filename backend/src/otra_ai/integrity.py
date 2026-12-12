"""Output validation.

The model is allowed to interpret; it is not allowed to invent observations.
Explanations are parsed as strict JSON and every numeric claim is checked
against numbers that came from the validated snapshot context. A violation is a
malformed response, so the router treats it exactly like a provider failure:
try the next provider, then fall back to the deterministic registry.
"""

from __future__ import annotations

import json
import re
from typing import Any

from .errors import ProviderError

REQUIRED_SECTIONS = (
    "main",
    "whatThisShows",
    "whyItMatters",
    "whatToNotice",
    "keyTakeaway",
    "caveats",
)

MAX_SECTION_CHARS = 1400
MAX_TOTAL_CHARS = 7000

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_NUMBER = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?(?![\w])")
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def extract_json(text: str) -> dict[str, Any]:
    raw = _FENCE.sub("", text.strip())
    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end <= start:
        raise ProviderError("Model did not return a JSON object", kind="malformed")
    try:
        parsed = json.loads(raw[start : end + 1])
    except ValueError as exc:
        raise ProviderError("Model returned invalid JSON", kind="malformed") from exc
    if not isinstance(parsed, dict):
        raise ProviderError("Model returned a non-object", kind="malformed")
    return parsed


def parse_explanation(text: str) -> dict[str, str]:
    parsed = extract_json(text)
    result: dict[str, str] = {}
    for key in REQUIRED_SECTIONS:
        value = parsed.get(key)
        if not isinstance(value, str):
            raise ProviderError(f"Missing explanation section: {key}", kind="malformed")
        cleaned = _CONTROL.sub(" ", value).strip()
        if not cleaned:
            raise ProviderError(f"Empty explanation section: {key}", kind="malformed")
        if len(cleaned) > MAX_SECTION_CHARS:
            raise ProviderError("Explanation section too long", kind="malformed")
        lowered = cleaned.lower()
        if "<script" in lowered or "<iframe" in lowered:
            raise ProviderError("Unsafe markup in explanation", kind="malformed")
        result[key] = cleaned
    if sum(len(v) for v in result.values()) > MAX_TOTAL_CHARS:
        raise ProviderError("Explanation too long", kind="malformed")
    return result


def numeric_violations(text: str, context: dict[str, Any]) -> list[str]:
    allowed_strings, allowed_floats = allowed_numbers(context)
    violations: list[str] = []
    for match in _NUMBER.finditer(text):
        token = match.group(0)
        normalised = token.replace(",", "").lstrip("+")
        if normalised in allowed_strings:
            continue
        try:
            value = float(normalised)
        except ValueError:
            continue
        # Small counts ("three channels" written as 3, list numbering) are not
        # factual claims about the data.
        if value.is_integer() and abs(value) <= 12:
            continue
        if any(abs(value - candidate) <= max(0.005, abs(candidate) * 0.0005) for candidate in allowed_floats):
            continue
        violations.append(token)
    return violations


def allowed_numbers(context: dict[str, Any]) -> tuple[set[str], list[float]]:
    strings: set[str] = set()
    floats: list[float] = []
    # Section and explanation id are client-supplied labels. Letting their text
    # whitelist numbers would let a caller smuggle a fabricated figure past the
    # guard, so they are excluded even though they are shown to the model.
    context = {
        key: value
        for key, value in context.items()
        if key not in ("section", "explanation_id")
    }

    def visit(value: Any) -> None:
        if isinstance(value, bool) or value is None:
            return
        if isinstance(value, (int, float)):
            number = float(value)
            floats.append(number)
            for text in {
                f"{number:g}",
                f"{number:.0f}",
                f"{number:.1f}",
                f"{number:.2f}",
                f"{number:.3f}",
            }:
                strings.add(text)
                strings.add(text.replace("-", ""))
            return
        if isinstance(value, str):
            for match in _NUMBER.finditer(value):
                strings.add(match.group(0).replace(",", "").lstrip("+"))
            return
        if isinstance(value, dict):
            for item in value.values():
                visit(item)
            return
        if isinstance(value, (list, tuple)):
            for item in value:
                visit(item)

    visit(context)
    return strings, floats
