# LeadPulse

Self-hosted lead qualification and cold-outreach drafting. Paste a website or upload a CSV; LeadPulse reads each company's site, scores it against **your** ideal customer profile, and writes a personalized email and LinkedIn message.

## Problem

Sales teams and agencies spend hours opening websites, deciding "is this a fit?", and writing outreach that doesn't sound like a template. Hosted tools charge per seat and send your lead list to a third party. LeadPulse runs on your machine with your own LLM key.

## Features

- **Two inputs:** CSV upload (`Company Name, Website URL, Contact Name, Role`) or a single URL.
- **Resilient scraping:** homepage plus About and Services pages, with timeouts, retries and per-page failure tolerance. One dead site never stops a batch.
- **AI analysis per lead:** 1-2 sentence summary, fit score (1-10) with a one-line rationale, pain points, a cold email (under 100 words), and a LinkedIn DM (300 characters or fewer). Output is validated, and malformed answers get one automatic retry.
- **Your ICP drives the score:** describe what you sell, target industries, size and buying signals.
- **Bring any LLM:** OpenAI, Gemini or Claude, chosen by one environment variable.
- **Review and export:** sortable results table, score filter, copy buttons for email and DM, and CSV export that keeps your original columns.
- **Safe by default:** private/localhost addresses are blocked (SSRF guard), exported cells are protected against spreadsheet formula injection, and the container runs as a non-root user.

## Quick Start

```bash
git clone https://github.com/<your-username>/leadpulse && cd leadpulse
cp .env.example .env          # 1. add your API key and pick LLM_PROVIDER
docker compose up --build     # 2. build and start
# 3. open http://localhost:8000
```

Without Docker: `pip install -r requirements.txt && uvicorn app.main:app --port 8000`.

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `LLM_PROVIDER` | `openai` | `openai`, `gemini` or `claude` |
| `LLM_MODEL` | *(per provider)* | Override: defaults are `gpt-4o-mini`, `gemini-2.0-flash`, `claude-haiku-4-5` |
| `OPENAI_API_KEY` / `GEMINI_API_KEY` / `ANTHROPIC_API_KEY` | empty | Key for the provider you selected |
| `CONCURRENCY` | `5` | Leads processed in parallel |
| `REQUEST_TIMEOUT` | `10` | Seconds per page fetch |
| `MAX_CHARS_PER_PAGE` | `6000` | Text kept per page (controls token cost) |
| `MAX_LEADS` | `500` | Max rows per CSV |
| `ALLOW_PRIVATE_URLS` | `false` | Allow scraping localhost / private networks |
| `PORT` | `8000` | Host port for docker compose |

## API

| Method | Route | Purpose |
|---|---|---|
| POST | `/api/jobs` | Upload CSV (`file`) and ICP JSON (`icp`); starts a background job |
| POST | `/api/analyze` | Analyze one website immediately |
| GET | `/api/jobs/{id}` | Progress and results so far |
| GET | `/api/jobs/{id}/export.csv?min_score=N` | Enriched CSV |
| GET | `/api/health` | Provider and configuration status |

Interactive docs live at `/docs`.

## Project Structure

```
app/          FastAPI backend (config, pipeline, scraper/, llm/)
frontend/     Static UI (HTML, CSS, JS, no build step)
tests/        pytest suite (LLM and scraper are mocked)
```

## Responsible Use

LeadPulse drafts messages; **you** send them. Follow the rules that apply to you (CAN-SPAM, GDPR/PECR, CASL), include an opt-out in real emails, and review every draft. Scraping respects HTTP blocks but does not read `robots.txt`; don't point it at sites that forbid automated access. Jobs are kept in memory and disappear on restart, so download your CSV when you're done. The app has no login: keep it on localhost or behind your own authentication.

## Limitations and Roadmap

- JavaScript-only sites return little text and are reported as failed. A Playwright fetcher is the planned fix.
- No persistence or multi-user auth yet.
- Scores are only as good as the ICP you describe and the pages the site exposes.

Run the tests with `pip install -r requirements-dev.txt && pytest`.

## License

MIT. See [LICENSE](LICENSE).
