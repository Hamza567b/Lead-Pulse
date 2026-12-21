import pytest

from app.csv_io import CSVError, parse_leads, to_csv
from app.models import LeadResult


def test_parse_flexible_headers_and_bom():
    data = "\ufeffCompany,Website,Job Title,Contact Name\nAcme,acme.com,CTO,Jo\n".encode("utf-8")
    leads, warnings = parse_leads(data, 100)
    assert warnings == []
    assert leads[0].company_name == "Acme" and leads[0].role == "CTO" and leads[0].contact_name == "Jo"


def test_semicolon_delimiter_and_skipped_rows():
    data = b"Company Name;Website URL\nAcme;acme.com\nNoSite;\n;\n"
    leads, warnings = parse_leads(data, 100)
    assert len(leads) == 1
    assert any("Row 3" in w for w in warnings)


def test_max_leads_limit():
    rows = "\n".join(f"C{i},site{i}.com" for i in range(5))
    leads, warnings = parse_leads(f"Company,Website\n{rows}".encode(), 3)
    assert len(leads) == 3 and warnings


def test_missing_website_column():
    with pytest.raises(CSVError):
        parse_leads(b"Company,Contact\nAcme,Jo\n", 10)


def test_empty_file():
    with pytest.raises(CSVError):
        parse_leads(b"", 10)


def test_export_columns_and_formula_injection():
    ok = LeadResult(company_name="=EVIL()", website_url="a.com", score=8, pain_points=["x", "y"],
                    summary="s", email_subject="hi", email_body="body", linkedin_dm="dm")
    bad = LeadResult(company_name="B", website_url="b.com", status="error", error="boom")
    out = to_csv([ok, bad])
    lines = out.lstrip("\ufeff").splitlines()
    assert lines[0].startswith("company_name,website_url,contact_name,role,summary,score")
    assert "'=EVIL()" in lines[1] and "x; y" in lines[1]
    assert "boom" in lines[2]
    # score filter drops errors and low scores
    assert len(to_csv([ok, bad], min_score=9).lstrip("\ufeff").splitlines()) == 1
