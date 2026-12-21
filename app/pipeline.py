"""Orchestrator: scrape the site -> ask the LLM -> return an enriched LeadResult.

Every failure is caught per lead, so one bad website never kills a batch.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import urlparse

import httpx
from pydantic import ValidationError

from .config import Settings
from .jobs import JobRecord
from .llm.base import LLMProvider, extract_json
from .llm.prompts import SYSTEM_PROMPT, build_retry_feedback, build_user_prompt
from .models import AnalysisResult, ICP, Lead, LeadResult
from .scraper.discovery import fallback_paths, find_key_pages
from .scraper.extractor import html_to_text
from .scraper.fetcher import FetchError, fetch_html, normalize_url

logger = logging.getLogger(__name__)

MIN_HOMEPAGE_CHARS = 80  # less than this usually means a JavaScript-only site


class AnalysisError(Exception):
    """The LLM never produced a valid answer."""


@dataclass
class ScrapeResult:
    pages: list[tuple[str, str, str]] = field(default_factory=list)  # (label, url, text)

    @property
    def labels(self) -> list[str]:
        return [label for label, _, _ in self.pages]


# ----------------------------------------------------------------------------- scraping
async def _fetch_text(client: httpx.AsyncClient, url: str, settings: Settings) -> tuple[str, str] | None:
    """Fetch one optional page. Returns (final_url, text) or None; never raises."""
    try:
        final_url, html = await fetch_html(client, url, retries=1)
    except FetchError as exc:
        logger.info("Skipping %s: %s", url, exc)
        return None
    text = html_to_text(html, settings.max_chars_per_page)
    return (final_url, text) if text else None


async def scrape_company(client: httpx.AsyncClient, url: str, settings: Settings) -> ScrapeResult:
    """Homepage (required) + About and Services pages (best effort)."""
    final_url, html = await fetch_html(client, normalize_url(url))  # FetchError if the homepage fails
    home_text = html_to_text(html, settings.max_chars_per_page)
    if len(home_text) < MIN_HOMEPAGE_CHARS:
        raise FetchError("The homepage has almost no readable text (it may need JavaScript to render)")

    result = ScrapeResult(pages=[("Homepage", final_url, home_text)])
    found = find_key_pages(final_url, html)
    home_key = final_url.rstrip("/")

    async def get_section(label: str, kind: str) -> tuple[str, str, str] | None:
        # Prefer the link found on the homepage, then common URLs like /about.
        candidates = ([found[kind]] if kind in found else []) + fallback_paths(final_url, kind)
        for candidate in candidates:
            if candidate.rstrip("/") == home_key:
                continue
            page = await _fetch_text(client, candidate, settings)
            if page:
                return label, page[0], page[1]
        return None

    sections = await asyncio.gather(
        get_section("About page", "about"), get_section("Services page", "services")
    )
    seen = {home_key}
    for section in sections:
        if section and section[1].rstrip("/") not in seen:
            seen.add(section[1].rstrip("/"))
            result.pages.append(section)
    return result


# ----------------------------------------------------------------------------- analysis
def _describe_problem(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(
            f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()
        )
    return str(exc)


async def analyze_with_retry(provider: LLMProvider, user_prompt: str) -> AnalysisResult:
    """Ask the LLM; on invalid or out-of-spec JSON, retry once with the exact problem as feedback."""
    prompt, problem = user_prompt, ""
    for _ in range(2):
        raw = await provider.complete(SYSTEM_PROMPT, prompt)
        try:
            return AnalysisResult.model_validate(extract_json(raw))
        except ValueError as exc:  # JSONDecodeError and pydantic ValidationError are both ValueErrors
            problem = _describe_problem(exc)
            prompt = f"{user_prompt}\n\n{build_retry_feedback(problem)}"
    raise AnalysisError(f"The AI returned an invalid answer twice ({problem[:200]})")


def _display_name(lead: Lead) -> str:
    if lead.company_name.strip():
        return lead.company_name.strip()
    try:
        return (urlparse(normalize_url(lead.website_url)).hostname or "").removeprefix("www.")
    except FetchError:
        return lead.website_url


async def analyze_lead(
    lead: Lead,
    icp: ICP,
    provider: LLMProvider,
    client: httpx.AsyncClient,
    settings: Settings,
    scraper=None,
) -> LeadResult:
    scraper = scraper or scrape_company  # resolved at call time so tests can swap it
    base = LeadResult(
        company_name=_display_name(lead),
        website_url=lead.website_url,
        contact_name=lead.contact_name,
        role=lead.role,
    )

    try:
        scraped = await scraper(client, lead.website_url, settings)
    except FetchError as exc:
        return base.model_copy(update={"status": "error", "error": f"Could not scrape website: {exc}"})
    except Exception:  # noqa: BLE001  (a bug in one lead must not stop the batch)
        logger.exception("Unexpected scrape failure for %s", lead.website_url)
        return base.model_copy(update={"status": "error", "error": "Unexpected error while scraping"})

    try:
        analysis = await analyze_with_retry(provider, build_user_prompt(lead, icp, scraped.pages))
    except AnalysisError as exc:
        return base.model_copy(
            update={"status": "error", "error": str(exc), "pages_scraped": scraped.labels}
        )
    except Exception as exc:  # noqa: BLE001  (network, auth, rate limit...)
        logger.exception("LLM call failed for %s", lead.website_url)
        return base.model_copy(
            update={
                "status": "error",
                "error": f"AI request failed: {type(exc).__name__}: {str(exc)[:200]}",
                "pages_scraped": scraped.labels,
            }
        )

    return base.model_copy(update={**analysis.model_dump(), "pages_scraped": scraped.labels})


# ----------------------------------------------------------------------------- batches
async def run_batch(
    leads: list[Lead],
    icp: ICP,
    provider: LLMProvider,
    client: httpx.AsyncClient,
    settings: Settings,
    semaphore: asyncio.Semaphore,
    on_result: Callable[[int, LeadResult], None],
) -> None:
    """Process all leads concurrently, bounded by the shared semaphore."""

    async def worker(index: int, lead: Lead) -> None:
        async with semaphore:
            result = await analyze_lead(lead, icp, provider, client, settings)
        on_result(index, result)

    await asyncio.gather(*(worker(i, lead) for i, lead in enumerate(leads)))


async def run_job(
    job: JobRecord,
    leads: list[Lead],
    icp: ICP,
    provider: LLMProvider,
    client: httpx.AsyncClient,
    settings: Settings,
    semaphore: asyncio.Semaphore,
) -> None:
    job.status = "running"
    try:
        await run_batch(leads, icp, provider, client, settings, semaphore, job.add_result)
        job.status = "done"
    except Exception as exc:  # noqa: BLE001
        logger.exception("Job %s crashed", job.id)
        job.status, job.error = "failed", f"Job crashed: {type(exc).__name__}"
