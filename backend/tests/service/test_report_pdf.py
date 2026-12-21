"""The PDF is the stored report.html printed by Chrome: cached until the HTML changes, a clear error without Chrome."""

import os

import pytest

from privframe.service import report_pdf as printing


def test_a_pdf_newer_than_the_html_is_served_without_printing_again(tmp_path, monkeypatch):
    html = tmp_path / "report.html"
    html.write_text("<!doctype html><p>보고서</p>", encoding="utf-8")
    pdf = tmp_path / "report.pdf"
    pdf.write_bytes(b"%PDF-1.7")
    os.utime(pdf, (html.stat().st_mtime + 5, html.stat().st_mtime + 5))
    monkeypatch.setattr(printing, "chrome", lambda: pytest.fail("printed again"))
    assert printing.report_pdf(html, pdf) == pdf


def test_without_chrome_the_pdf_says_how_to_get_one(tmp_path, monkeypatch):
    html = tmp_path / "report.html"
    html.write_text("<!doctype html><p>보고서</p>", encoding="utf-8")
    monkeypatch.setattr(printing, "chrome", lambda: None)
    with pytest.raises(printing.PdfUnavailable, match="PRIVFRAME_CHROME"):
        printing.report_pdf(html, tmp_path / "report.pdf")
