"""Turn raw HTML into compact, readable text for the LLM."""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

# Tags that never contain useful copy about the business.
_NOISE_TAGS = ["script", "style", "noscript", "svg", "iframe", "form", "nav", "footer",
               "aside", "template", "canvas", "button"]


def html_to_text(html: str, max_chars: int) -> str:
    """Return title + meta description + de-duplicated visible text, capped at max_chars."""
    soup = BeautifulSoup(html, "lxml")

    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    meta = soup.find("meta", attrs={"name": re.compile(r"^description$", re.I)})
    description = (meta.get("content") or "").strip() if meta else ""

    for tag in soup(_NOISE_TAGS):
        tag.decompose()

    seen: set[str] = set()
    lines: list[str] = []
    for raw in soup.get_text("\n", strip=True).splitlines():
        line = re.sub(r"\s+", " ", raw).strip()
        key = line.lower()
        if len(line) < 3 or key in seen:  # skip fragments and repeated menu/CTA text
            continue
        seen.add(key)
        lines.append(line)

    parts = []
    if title:
        parts.append(f"Title: {title}")
    if description:
        parts.append(f"Description: {description}")
    parts.extend(lines)
    text = "\n".join(parts).strip()

    if len(text) > max_chars:
        text = text[:max_chars].rsplit(None, 1)[0] + " …"
    return text
