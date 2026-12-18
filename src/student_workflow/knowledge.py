"""Cleaned official pages in data/knowledge/ (W2): one Markdown file per page.

Each file is a short header, then the page's main text split at its headings:

    ---
    title: REAL ID Checklist
    source_url: https://www.dmv.ca.gov/...
    publisher: California DMV
    retrieved_on: 2026-12-02
    task_ids: task_dmv_id, task_proof_of_residency
    verification_status: needs_verification
    ---

    # REAL ID Checklist
    ...

scripts/ingest_sources.py writes them. The same files feed the checklist guides' wording and,
the AI's retrieval (T2, retrieval.py): one cleaned data set, no second copy.
"""

from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .config import knowledge_path

# extra="forbid": an unknown header key (a typo like "sorce_url") is an error, not ignored.
STRICT = ConfigDict(extra="forbid")
FENCE = "---"


class KnowledgeHeader(BaseModel):
    model_config = STRICT

    title: str = Field(min_length=1)
    source_url: str = Field(pattern=r"^https://\S+$")
    publisher: str = Field(min_length=1)
    retrieved_on: date
    # [] = background page that no task in rules.json cites yet (e.g. the SSN pages).
    task_ids: list[str] = []
    # Every file starts as needs_verification; a person reviews it before it counts as verified.
    verification_status: Literal["verified", "needs_verification"]


class KnowledgeFile(BaseModel):
    name: str
    header: KnowledgeHeader
    body: str = Field(min_length=1)


def render(header: KnowledgeHeader, body: str) -> str:
    """The file's text: the header between --- lines, then the body."""
    fields = header.model_dump()
    fields["task_ids"] = ", ".join(header.task_ids)
    lines = [FENCE, *(f"{key}: {value}" for key, value in fields.items()), FENCE]
    return "\n".join(lines) + "\n\n" + body.strip() + "\n"


def parse(name: str, text: str) -> KnowledgeFile:
    """Read one file back, rejecting a missing, repeated or unknown header key."""
    if not text.startswith(FENCE + "\n"):
        raise ValueError(f"{name}: no header (the file must start with {FENCE})")
    header_text, separator, body = text[len(FENCE) + 1:].partition("\n" + FENCE + "\n")
    if not separator:
        raise ValueError(f"{name}: the header has no closing {FENCE}")
    fields: dict[str, str | list[str]] = {}
    for line in header_text.splitlines():
        key, colon, value = line.partition(": ")
        if not colon or key in fields:
            raise ValueError(f"{name}: bad or repeated header line {line!r}")
        fields[key] = value.strip()
    if "task_ids" in fields:
        fields["task_ids"] = [t.strip() for t in str(fields["task_ids"]).split(",") if t.strip()]
    return KnowledgeFile(name=name, header=KnowledgeHeader.model_validate(fields),
                         body=body.strip())


def load_knowledge(folder: Path | None = None) -> list[KnowledgeFile]:
    # None = use KNOWLEDGE_PATH (default data/knowledge), read fresh on every call.
    folder = folder or knowledge_path()
    return [parse(path.name, path.read_text(encoding="utf-8"))
            for path in sorted(folder.glob("*.md"))]
