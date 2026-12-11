"""The report as a PDF: the stored report.html printed by a headless Chrome (2026-12-11).

The HTML is the one document; the PDF is that page printed with every appendix section open, so the two never
say different things. Chrome is looked up at PRIVFRAME_CHROME, then the usual install paths, then Playwright's
headless shell; without one the endpoint answers 503 and the HTML stays available."""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from privframe.core.workflow.report import printable

CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
)
NAMES = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome")
TIMEOUT_SEC = 90


class PdfUnavailable(RuntimeError):
    """No Chrome to print with, or the print failed."""


def chrome() -> str | None:
    found = os.environ.get("PRIVFRAME_CHROME")
    if found and Path(found).exists():
        return found
    for path in CANDIDATES:
        if Path(path).exists():
            return path
    for name in NAMES:
        if which := shutil.which(name):
            return which
    shells = sorted(glob.glob(str(Path.home() / "Library/Caches/ms-playwright/chromium_headless_shell-*/chrome-*/*headless_shell*")))
    shells += sorted(glob.glob(str(Path.home() / ".cache/ms-playwright/chromium_headless_shell-*/chrome-*/*headless_shell*")))
    return next((s for s in reversed(shells) if os.access(s, os.X_OK)), None)


def report_pdf(html_path: Path, out: Path) -> Path:
    """out, printed from html_path unless a PDF newer than the HTML is already there."""
    if out.exists() and out.stat().st_mtime >= html_path.stat().st_mtime:
        return out
    binary = chrome()
    if binary is None:
        raise PdfUnavailable("PDF를 만들 Chrome을 찾지 못했습니다. PRIVFRAME_CHROME에 Chrome 경로를 지정하거나 HTML 보고서를 인쇄하세요.")
    with tempfile.TemporaryDirectory(prefix="privframe-pdf-") as work:
        page = Path(work) / "report.html"
        page.write_text(printable(html_path.read_text(encoding="utf-8")), encoding="utf-8")
        target = Path(work) / "report.pdf"
        command = [
            binary, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run", "--no-default-browser-check",
            "--no-pdf-header-footer", f"--user-data-dir={Path(work) / 'profile'}", f"--print-to-pdf={target}", page.as_uri(),
        ]  # fmt: skip
        try:
            subprocess.run(command, capture_output=True, timeout=TIMEOUT_SEC, check=False)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise PdfUnavailable(f"PDF를 만들지 못했습니다: {error}") from error
        if not target.exists() or target.stat().st_size == 0:
            raise PdfUnavailable("PDF를 만들지 못했습니다. HTML 보고서를 인쇄하세요.")
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(target), out)
    return out
