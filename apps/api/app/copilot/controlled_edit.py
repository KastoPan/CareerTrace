from __future__ import annotations

import math
import re

SHORTEN_TERMS = ("更短", "短一点", "短一些", "再短", "精简", "缩短")


def requests_shortening(text: str) -> bool:
    lowered = text.lower()
    return any(term in lowered for term in SHORTEN_TERMS)


def visible_length(text: str) -> int:
    """Count user-visible content without whitespace or Markdown decoration."""
    normalized = re.sub(r"[`*_#]", "", text)
    normalized = re.sub(r"(?m)^\s*[-+•]\s*", "", normalized)
    normalized = re.sub(r"\s+", "", normalized)
    return len(normalized)


def shortening_target(text: str) -> int:
    current = visible_length(text)
    reduction = max(4, math.ceil(current * 0.2))
    return max(12, current - reduction)


def is_meaningfully_shorter(candidate: str, current: str) -> bool:
    current_length = visible_length(current)
    candidate_length = visible_length(candidate)
    minimum_reduction = max(2, math.ceil(current_length * 0.08))
    return candidate_length <= current_length - minimum_reduction


def deterministic_context_trim(
    text: str,
    *,
    removable_context_labels: list[str],
) -> str | None:
    """Remove only presentation context already supplied by the resume locator."""
    candidate = text.strip()
    for label in sorted(
        {item.strip() for item in removable_context_labels if item.strip()},
        key=len,
        reverse=True,
    ):
        escaped = re.escape(label)
        candidate = re.sub(
            rf"\s*[（(]\s*{escaped}\s*[）)]\s*([。.!！]?)$",
            r"\1",
            candidate,
        ).strip()
    candidate = re.sub(r"(?m)^\s*[-+•]\s*", "", candidate).strip()
    candidate = re.sub(r"[ \t]+", " ", candidate)
    if candidate == text.strip() or not is_meaningfully_shorter(candidate, text):
        return None
    return candidate
