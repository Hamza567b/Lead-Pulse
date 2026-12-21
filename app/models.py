"""Pydantic schemas shared by the API, the pipeline and the CSV layer."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

EMAIL_MAX_WORDS = 100  # email body must be strictly under this
DM_MAX_CHARS = 300


class ICP(BaseModel):
    """The seller's Ideal Customer Profile, injected into the scoring prompt."""

    what_you_sell: str = Field("", max_length=1000)
    target_industries: str = Field("", max_length=1000)
    company_size: str = Field("", max_length=1000)
    signals: str = Field("", max_length=1000)

    def is_empty(self) -> bool:
        return not any(v.strip() for v in self.model_dump().values())

    def as_prompt_block(self) -> str:
        if self.is_empty():
            return "(No ICP provided. Score general B2B sales readiness instead.)"
        rows = [
            ("What the seller sells", self.what_you_sell),
            ("Target industries", self.target_industries),
            ("Target company size", self.company_size),
            ("Buying signals that matter", self.signals),
        ]
        return "\n".join(f"- {label}: {value.strip()}" for label, value in rows if value.strip())


class Lead(BaseModel):
    company_name: str = ""
    website_url: str
    contact_name: str = ""
    role: str = ""


class AnalysisResult(BaseModel):
    """Strict shape of the JSON the LLM must return. Violations trigger one retry."""

    summary: str = Field(min_length=1)
    score: int = Field(ge=1, le=10)
    score_rationale: str = ""
    pain_points: list[str] = Field(default_factory=list)
    email_subject: str = Field(min_length=1)
    email_body: str = Field(min_length=1)
    linkedin_dm: str = Field(min_length=1)

    @field_validator("score", mode="before")
    @classmethod
    def _coerce_score(cls, v):
        # Models sometimes answer "7", 7.0 or "7/10".
        if isinstance(v, str):
            v = v.split("/")[0].strip()
        try:
            return round(float(v))
        except (TypeError, ValueError):
            raise ValueError("score must be a number from 1 to 10")

    @field_validator("pain_points", mode="before")
    @classmethod
    def _coerce_pain_points(cls, v):
        if isinstance(v, str):
            return [line.strip("-• \t") for line in v.splitlines() if line.strip()]
        return v

    @field_validator("email_body")
    @classmethod
    def _email_length(cls, v: str) -> str:
        words = len(v.split())
        if words >= EMAIL_MAX_WORDS:
            raise ValueError(f"email_body has {words} words; it must be under {EMAIL_MAX_WORDS}")
        return v.strip()

    @field_validator("linkedin_dm")
    @classmethod
    def _dm_length(cls, v: str) -> str:
        if len(v) > DM_MAX_CHARS:
            raise ValueError(f"linkedin_dm has {len(v)} characters; it must be {DM_MAX_CHARS} or fewer")
        return v.strip()


class LeadResult(BaseModel):
    """One enriched row: the original lead plus analysis (or an error)."""

    company_name: str = ""
    website_url: str = ""
    contact_name: str = ""
    role: str = ""
    summary: str = ""
    score: int | None = None
    score_rationale: str = ""
    pain_points: list[str] = Field(default_factory=list)
    email_subject: str = ""
    email_body: str = ""
    linkedin_dm: str = ""
    pages_scraped: list[str] = Field(default_factory=list)
    status: Literal["ok", "error"] = "ok"
    error: str = ""
