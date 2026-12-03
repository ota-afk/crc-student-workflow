"""Tests for the cleaned source files in data/knowledge/ (W2) and the script that writes them.

requests.get is replaced in the script tests: no real network.
"""

import importlib.util
from datetime import date
from pathlib import Path

import pytest
import requests
from pydantic import ValidationError

from student_workflow.knowledge import KnowledgeHeader, load_knowledge, parse, render
from student_workflow.rules import load_rules

# scripts/ is not a package, so load the script from its file.
_PATH = Path(__file__).resolve().parents[1] / "scripts" / "ingest_sources.py"
_SPEC = importlib.util.spec_from_file_location("ingest_sources", _PATH)
ingest_sources = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(ingest_sources)

HEADER = KnowledgeHeader(
    title="Sample page (sample)",
    source_url="https://www.dmv.ca.gov/portal/sample/",
    publisher="California DMV",
    retrieved_on=date(2026, 12, 2),
    task_ids=["task_dmv_id", "task_proof_of_residency"],
    verification_status="needs_verification",
)
PAGE = """<html><head><title>Sample (sample)</title></head><body>
<header>Site menu</header><nav>Home | About</nav>
<main><h1>REAL ID</h1><p>Bring <a href="/x">two documents</a> to the office.</p>
<form><h2>Step 1</h2><ul><li>Foreign passport</li><li>I-94</li></ul></form>
<script>track()</script></main>
<footer>Copyright</footer></body></html>"""


class Page:
    def __init__(self, text: str, content_type: str = "text/html"):
        self.text = text
        self.content = text.encode()
        self.headers = {"Content-Type": content_type}

    def raise_for_status(self) -> None:
        pass


# ---- The committed files: the plan's W2 "done when" ----

def test_every_task_has_at_least_one_cleaned_file():
    covered = {task_id for f in load_knowledge() for task_id in f.header.task_ids}
    assert {task.id for task in load_rules().tasks} <= covered


def test_every_file_lists_its_source_url_and_date_and_starts_unverified():
    files = load_knowledge()  # each header is validated while loading
    assert files
    for f in files:
        assert f.header.source_url.startswith("https://")
        assert f.header.retrieved_on
        # A person reviews a file before it counts as verified; the script never decides that.
        assert f.header.verification_status == "needs_verification"


# ---- The file format ----

def test_a_file_reads_back_as_written():
    f = parse("sample.md", render(HEADER, "# Title\n\nText (sample)"))
    assert (f.header, f.body) == (HEADER, "# Title\n\nText (sample)")


def test_an_unknown_header_key_is_rejected():
    text = render(HEADER, "Text").replace("publisher:", "publsher:")
    with pytest.raises(ValidationError, match="publsher"):
        parse("sample.md", text)


def test_a_file_without_a_source_url_is_rejected():
    text = render(HEADER, "Text").replace(f"source_url: {HEADER.source_url}\n", "")
    with pytest.raises(ValidationError, match="source_url"):
        parse("sample.md", text)


def test_a_file_without_a_header_is_rejected():
    with pytest.raises(ValueError, match="no header"):
        parse("sample.md", "# Just text")


# ---- Cleaning a page ----

def test_cleaning_keeps_the_main_text_split_at_its_headings():
    title, body = ingest_sources.clean_html(PAGE)
    assert title == "Sample (sample)"
    assert body.splitlines() == [
        "# REAL ID", "", "Bring two documents to the office.", "",
        "## Step 1", "", "- Foreign passport", "- I-94",
    ]


def test_cleaning_drops_menus_footers_and_scripts():
    _title, body = ingest_sources.clean_html(PAGE)
    for junk in ("Site menu", "Home | About", "Copyright", "track()"):
        assert junk not in body


def test_a_page_without_main_drops_the_site_header_and_footer():
    _title, body = ingest_sources.clean_html(PAGE.replace("<main>", "<div>").replace(
        "</main>", "</div>"))
    assert "Site menu" not in body and "Copyright" not in body
    assert "Bring two documents to the office." in body


# ---- Fetching ----

def test_a_page_is_written_with_its_header(monkeypatch, tmp_path):
    monkeypatch.setenv("KNOWLEDGE_PATH", str(tmp_path))
    long_page = PAGE.replace("to the office.", "to the office. " + "More text (sample). " * 20)
    monkeypatch.setattr(ingest_sources.requests, "get", lambda url, **kw: Page(long_page))
    name = ingest_sources.ingest(HEADER.source_url, ["task_dmv_id"], date(2026, 12, 2))
    f = load_knowledge(tmp_path)[0]
    assert (f.name, f.header.publisher, f.header.task_ids) == (
        name, "California DMV", ["task_dmv_id"])


def test_a_page_with_almost_no_text_is_not_written(monkeypatch, tmp_path):
    monkeypatch.setenv("KNOWLEDGE_PATH", str(tmp_path))
    monkeypatch.setattr(ingest_sources.requests, "get",
                        lambda url, **kw: Page("<main><p>Access denied</p></main>"))
    with pytest.raises(ValueError, match="characters of text"):
        ingest_sources.ingest(HEADER.source_url, [], date(2026, 12, 2))
    assert list(tmp_path.iterdir()) == []


def test_a_failed_fetch_is_reported_and_nothing_is_written(monkeypatch, tmp_path):
    monkeypatch.setenv("KNOWLEDGE_PATH", str(tmp_path))

    def refused(url, **kw):
        raise requests.HTTPError("403 Client Error: Forbidden")

    monkeypatch.setattr(ingest_sources.requests, "get", refused)
    assert ingest_sources.main() == 1
    assert list(tmp_path.iterdir()) == []


def test_an_unknown_publisher_is_refused():
    with pytest.raises(ValueError, match="add its host to PUBLISHERS"):
        ingest_sources.file_name("https://example.com/page")
