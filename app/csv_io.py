"""CSV parsing (tolerant of header variations) and enriched CSV export."""
from __future__ import annotations

import csv
import io
import re

from .models import Lead, LeadResult


class CSVError(ValueError):
    """The uploaded file can't be used. The message is shown to the user."""


# Normalized header -> canonical field
_HEADER_ALIASES = {
    "company name": "company_name", "company": "company_name", "account": "company_name",
    "organization": "company_name", "organisation": "company_name",
    "website url": "website_url", "website": "website_url", "url": "website_url",
    "domain": "website_url", "site": "website_url", "web": "website_url",
    "contact name": "contact_name", "contact": "contact_name", "full name": "contact_name",
    "role": "role", "title": "role", "job title": "role", "position": "role",
}

EXPORT_COLUMNS = [
    "company_name", "website_url", "contact_name", "role",
    "summary", "score", "score_rationale", "pain_points",
    "email_subject", "email_body", "linkedin_dm",
    "pages_scraped", "status", "error",
]


def _normalize_header(header: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (header or "").lower()).strip()


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")  # also strips the BOM Excel adds
    except UnicodeDecodeError:
        return data.decode("latin-1")


def parse_leads(data: bytes, max_leads: int) -> tuple[list[Lead], list[str]]:
    """Return (leads, warnings). Raises CSVError if the file is unusable."""
    text = _decode(data)
    if not text.strip():
        raise CSVError("The CSV file is empty.")

    # Excel in some locales saves with ';' or tabs. Pick whichever the header uses most.
    header_line = text.splitlines()[0]
    delimiter = max(",;\t", key=header_line.count)

    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    columns = {
        original: _HEADER_ALIASES[_normalize_header(original)]
        for original in (reader.fieldnames or [])
        if _normalize_header(original) in _HEADER_ALIASES
    }
    if "website_url" not in columns.values():
        raise CSVError(
            "No website column found. Use these headers: Company Name, Website URL, Contact Name, Role."
        )

    leads: list[Lead] = []
    warnings: list[str] = []
    for line_no, row in enumerate(reader, start=2):  # line 1 is the header
        values = {canon: (row.get(orig) or "").strip() for orig, canon in columns.items()}
        if not any(values.values()):
            continue  # blank line
        if not values.get("website_url"):
            warnings.append(f"Row {line_no} skipped: no website URL.")
            continue
        if len(leads) >= max_leads:
            warnings.append(f"Only the first {max_leads} leads were loaded (MAX_LEADS limit).")
            break
        leads.append(Lead(**values))

    if not leads:
        raise CSVError("The CSV has no rows with a website URL.")
    return leads, warnings


def _safe_cell(value: object) -> object:
    """Neutralize spreadsheet formula injection: scraped or AI text must never run as a formula."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def to_csv(results: list[LeadResult], min_score: int = 1) -> str:
    """Original columns first, enriched columns after. UTF-8 with BOM so Excel opens it correctly."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=EXPORT_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for r in results:
        # Failed rows have no score; keep them only when no score filter is applied.
        if min_score > 1 and (r.score is None or r.score < min_score):
            continue
        row = r.model_dump()
        row["pain_points"] = "; ".join(r.pain_points)
        row["pages_scraped"] = "; ".join(r.pages_scraped)
        row["score"] = "" if r.score is None else r.score
        writer.writerow({col: _safe_cell(row[col]) for col in EXPORT_COLUMNS})
    return "\ufeff" + buffer.getvalue()
