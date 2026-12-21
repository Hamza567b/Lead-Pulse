import pytest

from app.scraper.discovery import fallback_paths, find_key_pages
from app.scraper.extractor import html_to_text
from app.scraper.fetcher import FetchError, normalize_url

HTML = """
<html><head><title>Acme Cold Storage</title>
<meta name="description" content="Temperature-controlled logistics"></head>
<body>
  <nav><a href="/about">About</a> <a href="/solutions/cold-chain">Solutions</a></nav>
  <script>var secret = 1;</script>
  <h1>We move frozen food safely</h1>
  <p>We move frozen food safely</p>
  <p>Serving grocery distributors across the Midwest.</p>
  <a href="/company/about-us">Our story</a>
  <a href="https://other.com/about">Not our site</a>
  <a href="/files/brochure.pdf">Brochure about us</a>
  <footer>Copyright 2026</footer>
</body></html>
"""


def test_extractor_strips_noise_and_dedupes():
    text = html_to_text(HTML, 5000)
    assert "Title: Acme Cold Storage" in text
    assert "Description: Temperature-controlled logistics" in text
    assert "secret" not in text and "Copyright" not in text
    assert text.count("We move frozen food safely") == 1


def test_extractor_truncates():
    assert len(html_to_text("<p>" + "word " * 2000 + "</p>", 500)) <= 505


def test_discovery_prefers_same_site_html_links():
    found = find_key_pages("https://www.acme.com/", HTML)
    assert found["about"] == "https://www.acme.com/about"  # shorter path beats /company/about-us
    assert found["services"] == "https://www.acme.com/solutions/cold-chain"


def test_fallback_paths():
    assert fallback_paths("https://acme.com/x", "about")[0] == "https://acme.com/about"


@pytest.mark.parametrize("raw,expected", [
    ("example.com", "https://example.com"),
    ("  http://example.com/a ", "http://example.com/a"),
])
def test_normalize_url(raw, expected):
    assert normalize_url(raw) == expected


@pytest.mark.parametrize("raw", ["", "ftp://example.com", "https://"])
def test_normalize_url_rejects_bad_input(raw):
    with pytest.raises(FetchError):
        normalize_url(raw)
