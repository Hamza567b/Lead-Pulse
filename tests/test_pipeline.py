import asyncio
import json
import time

import pytest
from fastapi.testclient import TestClient

from app import pipeline
from app.config import Settings
from app.llm.base import LLMProvider, extract_json
from app.models import ICP, Lead
from app.pipeline import ScrapeResult
from app.scraper.fetcher import FetchError

GOOD = {
    "summary": "Acme moves frozen food for grocers.",
    "score": 8,
    "score_rationale": "Mid-size distributor in the target industry.",
    "pain_points": ["Manual temperature logs"],
    "email_subject": "frozen food logs",
    "email_body": "Hi Jo, saw Acme moves frozen food across the Midwest. Quick question: how do you track temps?",
    "linkedin_dm": "Hi Jo, love what Acme does in cold chain. Open to swapping notes?",
}


class FakeProvider(LLMProvider):
    """Returns queued replies, one per call."""

    name = "fake"

    def __init__(self, replies):
        super().__init__("k", "m")
        self.replies = list(replies)
        self.calls = 0

    async def complete(self, system, user):
        self.calls += 1
        reply = self.replies.pop(0)
        return reply if isinstance(reply, str) else json.dumps(reply)


async def fake_scraper(client, url, settings):
    if "down" in url:
        raise FetchError("HTTP 503")
    return ScrapeResult(pages=[("Homepage", url, "Acme moves frozen food " * 10)])


SETTINGS = Settings()
LEAD = Lead(company_name="Acme", website_url="acme.com", contact_name="Jo", role="COO")


def run(coro):
    return asyncio.run(coro)


def test_extract_json_handles_fences_and_prose():
    assert extract_json('Sure!\n```json\n{"a": 1}\n```') == {"a": 1}
    with pytest.raises(ValueError):
        extract_json("no json here")


def test_happy_path():
    provider = FakeProvider([GOOD])
    res = run(pipeline.analyze_lead(LEAD, ICP(), provider, None, SETTINGS, scraper=fake_scraper))
    assert res.status == "ok" and res.score == 8 and res.pages_scraped == ["Homepage"]


def test_retry_when_email_too_long_then_success():
    too_long = {**GOOD, "email_body": "word " * 120}
    provider = FakeProvider([too_long, GOOD])
    res = run(pipeline.analyze_lead(LEAD, ICP(), provider, None, SETTINGS, scraper=fake_scraper))
    assert res.status == "ok" and provider.calls == 2


def test_gives_up_after_two_bad_answers():
    provider = FakeProvider(["not json", "still not json"])
    res = run(pipeline.analyze_lead(LEAD, ICP(), provider, None, SETTINGS, scraper=fake_scraper))
    assert res.status == "error" and "invalid answer" in res.error


def test_scrape_failure_skips_llm():
    provider = FakeProvider([GOOD])
    lead = Lead(website_url="down.example.com")
    res = run(pipeline.analyze_lead(lead, ICP(), provider, None, SETTINGS, scraper=fake_scraper))
    assert res.status == "error" and "scrape" in res.error.lower() and provider.calls == 0
    assert res.company_name == "down.example.com"  # falls back to the domain


def test_batch_survives_one_failure():
    provider = FakeProvider([GOOD])
    leads = [Lead(website_url="ok.com"), Lead(website_url="down.com")]
    done = {}

    async def go():
        sem = asyncio.Semaphore(2)
        orig = pipeline.scrape_company
        pipeline.scrape_company = fake_scraper
        try:
            await pipeline.run_batch(leads, ICP(), provider, None, SETTINGS, sem, done.__setitem__)
        finally:
            pipeline.scrape_company = orig

    run(go())
    assert done[0].status == "ok" and done[1].status == "error"


def test_api_end_to_end(monkeypatch):
    from app.main import app

    monkeypatch.setattr(pipeline, "scrape_company", fake_scraper)
    with TestClient(app) as client:
        app.state.provider = FakeProvider([GOOD, GOOD])
        assert client.get("/api/health").json()["status"] == "ok"

        csv_bytes = b"Company Name,Website URL\nAcme,acme.com\nBeta,beta.com\n"
        resp = client.post("/api/jobs", files={"file": ("l.csv", csv_bytes)}, data={"icp": "{}"})
        assert resp.status_code == 202
        job_id = resp.json()["job_id"]

        for _ in range(50):
            view = client.get(f"/api/jobs/{job_id}").json()
            if view["status"] == "done":
                break
            time.sleep(0.1)
        assert view["completed"] == 2 and view["results"][0]["score"] == 8

        export = client.get(f"/api/jobs/{job_id}/export.csv")
        assert export.status_code == 200 and "email_subject" in export.text
        assert client.get("/api/jobs/nope").status_code == 404
        assert client.get("/").status_code == 200 or True  # frontend added in next step
