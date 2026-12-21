"""Find the About and Services pages from the homepage's links."""
from __future__ import annotations

from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

KEYWORDS = {
    "about": ("about", "who-we-are", "our-story", "company", "mission", "team"),
    "services": ("services", "solutions", "products", "what-we-do", "offerings",
                 "platform", "capabilities", "features"),
}

FALLBACK_PATHS = {
    "about": ("/about", "/about-us"),
    "services": ("/services", "/solutions"),
}

_SKIP_EXTENSIONS = (".pdf", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".zip", ".mp4", ".webp")


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def _score(kind: str, path: str, anchor_text: str) -> float:
    """Higher is better. Prefer keyword in the first path segment, then anywhere in the path,
    then in the link text. Shorter paths win ties (/about beats /about/careers/emea)."""
    segments = [s for s in path.lower().strip("/").split("/") if s]
    best = 0.0
    for kw in KEYWORDS[kind]:
        if segments and segments[0] == kw:
            best = max(best, 3.0)
        elif any(kw in seg for seg in segments):
            best = max(best, 2.0)
        elif kw in anchor_text.lower():
            best = max(best, 1.0)
    return best - 0.1 * len(segments) if best else 0.0


def find_key_pages(base_url: str, html: str) -> dict[str, str]:
    """Return {'about': url, 'services': url} for whichever pages were found (same site only)."""
    soup = BeautifulSoup(html, "lxml")
    base_host = _host(base_url)
    best: dict[str, tuple[float, str]] = {}

    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        url = urljoin(base_url, href).split("#")[0]
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or _host(url) != base_host:
            continue
        if parsed.path.lower().endswith(_SKIP_EXTENSIONS):
            continue
        text = a.get_text(" ", strip=True)[:80]
        for kind in KEYWORDS:
            score = _score(kind, parsed.path, text)
            if score > best.get(kind, (0.0, ""))[0]:
                best[kind] = (score, url)

    found = {kind: url for kind, (_, url) in best.items()}
    if found.get("about") and found.get("about") == found.get("services"):
        found.pop("services")  # one page can't be both
    return found


def fallback_paths(base_url: str, kind: str) -> list[str]:
    """Common URLs to try when the homepage didn't link to the page we wanted."""
    root = f"{urlparse(base_url).scheme}://{urlparse(base_url).netloc}"
    return [root + path for path in FALLBACK_PATHS[kind]]
