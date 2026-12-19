"""Privacy controls: PII scrubbing, untrusted-data XML fencing, and payload auditing (NFR-07, NFR-10)."""

from __future__ import annotations

import re

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?<!\w)(?:\+?\d[\d\s\-()]{7,}\d)(?!\w)")


def scrub_pii(text: str, extra_names: list[str] | None = None) -> str:
    """Mask email addresses, phone numbers, and optional participant names before sending to Claude."""
    out = _EMAIL_RE.sub("[EMAIL]", text)
    out = _PHONE_RE.sub("[PHONE]", out)
    for name in extra_names or []:
        cleaned = name.strip()
        if len(cleaned) >= 2:
            out = re.sub(rf"\b{re.escape(cleaned)}\b", "[NAME]", out, flags=re.IGNORECASE)
    return out


def escape_xml_fence(tag: str, content: str) -> str:
    """Wrap untrusted text in named XML tags, neutralizing any closing tag injection."""
    safe = re.sub(rf"<\s*/\s*{re.escape(tag)}\s*>", f"[/{tag}]", content, flags=re.IGNORECASE)
    return f"<{tag}>\n{safe}\n</{tag}>"


def estimate_tokens(text: str) -> int:
    """Conservative heuristic (~3.8 chars/token for English prose/JSON)."""
    return max(1, int(len(text) / 3.8)) if text else 0
