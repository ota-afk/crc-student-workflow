"""Fetch and clean the official pages behind each task into data/knowledge/ (W2).

    uv run python scripts/ingest_sources.py

The pages: every source_url in data/rules/rules.json, plus EXTRA_SOURCES below (pages from the
plan's Appendix A that no rule cites yet). Each page becomes one Markdown file: its main text
split at its headings, under a header with the source URL, publisher, retrieval date and the
tasks it belongs to (format: src/student_workflow/knowledge.py). Every file is written as
needs_verification; a person reviews it before it counts as verified.

A page that can't be fetched, or that has almost no text (a block page, say), is reported and
not written, so an older good copy is never replaced by an empty one. Run it again to refresh
the retrieval dates before a demo (the plan's risk: official pages change).
"""

import io
import logging
import os
import re
import sys
from datetime import date
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader

from student_workflow.config import knowledge_path
from student_workflow.knowledge import KnowledgeHeader, render
from student_workflow.rules import RulesFile, load_rules

logger = logging.getLogger("ingest_sources")

TIMEOUT_SECONDS = 30
# Less text than this is not a real page (an error or bot-check page), so it's not saved.
MIN_TEXT_CHARS = 300
# Says who is asking; no browser disguise. A site that refuses it is reported as failed.
HEADERS = {"User-Agent": "FlyoverSourceIngest/1.0 (student hackathon project)"}

# Host -> (short name for the file name, publisher). An unknown host is an error, so a new
# source can't arrive without someone saying who publishes it.
PUBLISHERS = {
    "www.dmv.ca.gov": ("dmv", "California DMV"),
    "www.ssa.gov": ("ssa", "Social Security Administration"),
    "www.ice.gov": ("ice", "U.S. Immigration and Customs Enforcement (SEVP)"),
    "ice.gov": ("ice", "U.S. Immigration and Customs Enforcement (SEVP)"),
    "studyinthestates.dhs.gov": ("sits", "DHS Study in the States"),
    "www.usa.gov": ("usagov", "USA.gov"),
    "i94.cbp.dhs.gov": ("cbp", "U.S. Customs and Border Protection"),
    "crc.losrios.edu": ("crc", "Cosumnes River College"),
    "files.consumerfinance.gov": ("cfpb", "Consumer Financial Protection Bureau"),
    "web.archive.org": ("archive", "Internet Archive copy of a Los Rios page"),
}

# Appendix A pages no rule cites yet, with the tasks they belong to.
EXTRA_SOURCES = {
    "https://i94.cbp.dhs.gov/": ["task_i94_retrieval"],
    "https://studyinthestates.dhs.gov/arriving-in-the-united-states": ["task_i94_retrieval"],
    "https://www.ice.gov/sevis/students": ["task_sevis_fee"],
    "https://studyinthestates.dhs.gov/guide/f-1/f-1-postsecondary": ["task_school_checkin"],
    "https://crc.losrios.edu/admissions/enroll-in-classes": ["task_crc_fee_payment"],
}

# Tags that are never content.
DROP_TAGS = ["script", "style", "noscript", "nav", "svg", "iframe", "button", "template"]
DROP_ROLES = "[role=navigation], [role=banner], [role=contentinfo], [aria-hidden=true]"
# Site chrome, dropped only on a page without <main>. Inside <main> they can hold the content:
# DMV's REAL ID checklist is a <form>, and a Study in the States guide sits in a <header>.
CHROME_TAGS = ["header", "footer", "aside", "form"]
# Tags that start a new line, so words from two paragraphs never run together.
BLOCK_TAGS = ["p", "li", "dt", "dd", "tr", "div", "section", "article", "table", "ul", "ol",
              "blockquote", "pre", "br"]


def collect_sources(rules: RulesFile) -> dict[str, list[str]]:
    """Every page to fetch -> the task ids whose rules cite it (in file order)."""
    sources: dict[str, list[str]] = {}
    for rule in rules.rules:
        if rule.source_url:
            sources.setdefault(rule.source_url, [])
    for task in rules.tasks:
        facts = task.before_you_go.facts() if task.before_you_go else []
        for rule_id in [*task.rule_ids, *(step.rule_id for step in task.steps),
                        *(fact.rule_id for _field, fact in facts)]:
            url = rules.rule(rule_id).source_url
            if url and task.id not in sources[url]:
                sources[url].append(task.id)
    for url, task_ids in EXTRA_SOURCES.items():
        sources.setdefault(url, [])
        sources[url] += [t for t in task_ids if t not in sources[url]]
    return sources


def file_name(url: str) -> str:
    """e.g. dmv-real-id-checklist.md: publisher's short name + the URL's last path part."""
    parts = urlparse(url)
    if parts.netloc not in PUBLISHERS:
        raise ValueError(f"unknown publisher for {url}: add its host to PUBLISHERS")
    last = parts.path.rstrip("/").rsplit("/", 1)[-1].removesuffix(".pdf")
    slug = re.sub(r"[^a-z0-9]+", "-", (last or parts.netloc.split(".")[0]).lower()).strip("-")
    return f"{PUBLISHERS[parts.netloc][0]}-{slug}.md"


def clean_html(html: str) -> tuple[str, str]:
    """(title, Markdown body): the page's main text, with headings as # lines."""
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    main = soup.find("main") or soup.find(attrs={"role": "main"})
    if main is None:
        main = soup.body or soup
        for tag in main(CHROME_TAGS):
            tag.decompose()
    for tag in main(DROP_TAGS) + main.select(DROP_ROLES):
        tag.decompose()
    for level in range(1, 5):
        for heading in main.find_all(f"h{level}"):
            text = heading.get_text(" ", strip=True)
            heading.replace_with(f"\n\n{'#' * level} {text}\n\n" if text else "\n")
    for item in main.find_all("li"):
        item.insert(0, "- ")
    for tag in main.find_all(BLOCK_TAGS):
        tag.insert_after("\n")
    lines = [" ".join(line.split()) for line in main.get_text().splitlines()]
    # "-" alone = a list item whose text sat in its own paragraph; the text follows anyway.
    body = "\n".join(line for line in lines if line != "-")
    return title, re.sub(r"\n{3,}", "\n\n", body).strip()


def clean_pdf(data: bytes) -> tuple[str, str]:
    """(title, Markdown body) of a PDF: one section per page (PDFs have no headings to keep)."""
    reader = PdfReader(io.BytesIO(data))
    title = (reader.metadata.title if reader.metadata else None) or ""
    pages = [" ".join((page.extract_text() or "").split()) for page in reader.pages]
    return title, "\n\n".join(f"## Page {n}\n\n{text}" for n, text in enumerate(pages, 1) if text)


def ingest(url: str, task_ids: list[str], retrieved_on: date) -> str:
    """Fetch one page and write its file; returns the file name. Raises if the page is unusable."""
    name = file_name(url)
    response = requests.get(url, headers=HEADERS, timeout=TIMEOUT_SECONDS)
    response.raise_for_status()
    is_pdf = "pdf" in response.headers.get("Content-Type", "") or url.endswith(".pdf")
    title, body = clean_pdf(response.content) if is_pdf else clean_html(response.text)
    if len(body) < MIN_TEXT_CHARS:
        raise ValueError(f"only {len(body)} characters of text (blocked or empty page?)")
    header = KnowledgeHeader(
        title=title or name.removesuffix(".md"),
        source_url=url,
        publisher=PUBLISHERS[urlparse(url).netloc][1],
        retrieved_on=retrieved_on,
        task_ids=task_ids,
        verification_status="needs_verification",
    )
    folder = knowledge_path()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(render(header, body), encoding="utf-8")
    return name


def main() -> int:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(message)s")
    sources = collect_sources(load_rules())
    names = [file_name(url) for url in sources]  # also fails early on an unknown host
    if len(set(names)) != len(names):
        raise ValueError("two sources would share a file name; adjust file_name()")
    failed = []
    for url, task_ids in sources.items():
        try:
            logger.info("ok   %s <- %s", ingest(url, task_ids, date.today()), url)
        except (requests.RequestException, ValueError) as error:
            logger.error("FAIL %s: %s", url, error)
            failed.append(url)
    logger.info("%d written, %d failed", len(sources) - len(failed), len(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
