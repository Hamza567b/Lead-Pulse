"""Async HTTP fetching with timeouts, retries and basic SSRF protection."""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
import socket
from urllib.parse import urlparse

import httpx

from ..config import Settings

logger = logging.getLogger(__name__)

MAX_BYTES = 2_000_000  # never read more than ~2 MB of a page
RETRY_STATUSES = {429, 500, 502, 503, 504}


class FetchError(Exception):
    """A page could not be fetched. The message is safe to show to the user."""


class _Retryable(Exception):
    pass


def normalize_url(raw: str) -> str:
    """Accept 'example.com', 'http://example.com/' etc. and return a valid http(s) URL."""
    raw = (raw or "").strip()
    if not raw:
        raise FetchError("Empty website URL")
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", raw):
        raw = "https://" + raw
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise FetchError(f"Invalid website URL: {raw[:80]}")
    return raw


async def _assert_public_host(host: str) -> None:
    """Refuse localhost, private ranges and cloud-metadata addresses.

    Note: this checks DNS at request time, so a hostile DNS server could still
    rebind between check and connect. Fine for a self-hosted tool; put it behind
    an egress firewall if you expose it to untrusted users.
    """
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
        except socket.gaierror:
            raise FetchError(f"Could not resolve domain: {host}")
        addresses = [ipaddress.ip_address(info[4][0].split("%")[0]) for info in infos]
    if any(not addr.is_global for addr in addresses):
        raise FetchError("Blocked: address is not on the public internet")


def make_client(settings: Settings) -> httpx.AsyncClient:
    """One shared client. The request hook also runs for every redirect hop."""

    async def guard(request: httpx.Request) -> None:
        if not settings.allow_private_urls:
            await _assert_public_host(request.url.host)

    return httpx.AsyncClient(
        timeout=httpx.Timeout(settings.request_timeout),
        follow_redirects=True,
        max_redirects=5,
        headers={
            "User-Agent": settings.user_agent,
            "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5",
            "Accept-Language": "en;q=0.9",
        },
        event_hooks={"request": [guard]},
    )


async def fetch_html(client: httpx.AsyncClient, url: str, retries: int = 2) -> tuple[str, str]:
    """Return (final_url_after_redirects, html). Raises FetchError on failure."""
    last_problem = "unknown error"
    for attempt in range(retries + 1):
        try:
            async with client.stream("GET", url) as resp:
                if resp.status_code in RETRY_STATUSES:
                    raise _Retryable(f"HTTP {resp.status_code}")
                if resp.status_code >= 400:
                    raise FetchError(f"HTTP {resp.status_code} for {url}")
                ctype = resp.headers.get("content-type", "").lower()
                if ctype and "html" not in ctype and "text" not in ctype:
                    raise FetchError(f"Not a web page (content type: {ctype.split(';')[0]})")
                chunks, size = [], 0
                async for chunk in resp.aiter_bytes():
                    chunks.append(chunk)
                    size += len(chunk)
                    if size > MAX_BYTES:
                        break
                body = b"".join(chunks)[:MAX_BYTES]
                try:
                    html = body.decode(resp.encoding or "utf-8", errors="replace")
                except LookupError:
                    html = body.decode("utf-8", errors="replace")
                return str(resp.url), html
        except FetchError:
            raise  # not worth retrying (404, blocked host, wrong content type...)
        except (_Retryable, httpx.HTTPError) as exc:
            last_problem = str(exc) or type(exc).__name__
            if isinstance(exc, httpx.TimeoutException):
                last_problem = f"timed out after {client.timeout.read:.0f}s"
            logger.debug("Fetch attempt %d for %s failed: %s", attempt + 1, url, last_problem)
            if attempt < retries:
                await asyncio.sleep(0.7 * (2**attempt))  # 0.7s, 1.4s
    raise FetchError(f"Could not load {url} ({last_problem})")
