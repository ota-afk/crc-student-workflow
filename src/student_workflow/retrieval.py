"""Find the passages of the cleaned official pages that answer a question (T2, RAG).

The pages in data/knowledge/ (W2) are split at their headings into chunks.
scripts/build_embeddings.py turns every chunk into a vector once and saves them all in
data/knowledge/embeddings.json. That file is committed, so the deployed API never embeds the
whole corpus. When a student asks, only the question is embedded, and the closest chunks are
found by cosine similarity.

The ranking is plain Python: a few hundred short vectors take well under a millisecond, so
numpy would be a new dependency for nothing.
"""

import hashlib
import json
import logging
import math
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from openai import OpenAI

from .ai_assistant import is_high_risk
from .config import embeddings_path, knowledge_path
from .knowledge import KnowledgeFile, KnowledgeHeader, load_knowledge

logger = logging.getLogger(__name__)

EMBEDDING_MODEL = "text-embedding-3-small"
# 256 numbers per vector instead of 1,536: the committed file stays small, and this model's
# shortened vectors keep most of their ranking quality.
DIMENSIONS = 256
# A section shorter than this (a heading alone, a breadcrumb line) joins the next section,
# so no chunk is too thin to mean anything on its own.
MIN_CHUNK_CHARS = 200
# Longer sections are cut at paragraph breaks, so a few retrieved chunks keep the answer
# prompt short (and fast).
MAX_CHUNK_CHARS = 1500
TOP_K = 4
# Below this cosine similarity a chunk is not about the question. Checked against the sample
# questions in data/knowledge/sample_questions.json (tests/test_retrieval.py).
MIN_SCORE = 0.35
# shortcut: a page from Los Rios (CRC's district) applies to CRC students only; add a
# school_id header field to the knowledge files when a second school's pages land.
SCHOOL_DOMAINS = {"losrios.edu": "crc"}


@dataclass(frozen=True)
class Chunk:
    # "<file name without .md>#<n>", e.g. "dmv-real-id-checklist#3": the id the model cites.
    id: str
    text: str
    # Hash of the text: a saved vector only counts while its chunk's text is unchanged.
    sha: str
    header: KnowledgeHeader
    # None = a page for every school (federal or California).
    school_id: str | None
    # True = the text is about immigration status or work (the guardrails' own patterns).
    # A question that matched no task never searches these: it would get status advice
    # without any task's risk check.
    status_advice: bool


@dataclass(frozen=True)
class Index:
    model: str
    dimensions: int
    chunks: list[Chunk]
    vectors: list[list[float]]


def _school_of(header: KnowledgeHeader) -> str | None:
    # A substring test, so an archived copy (web.archive.org/.../losrios.edu/...) counts too.
    return next((school for domain, school in SCHOOL_DOMAINS.items()
                 if domain in header.source_url), None)


def _split_long(section: str) -> list[str]:
    """Cut a long section between lines into pieces of at most about MAX_CHUNK_CHARS.

    Lines, not blank lines: text from a PDF can be one long paragraph, and a heading must
    stay with the lines under it. One line longer than the limit (a PDF page with no line
    breaks) stays whole: it is still far below what the embedding model accepts.
    """
    pieces: list[str] = []
    for line in section.splitlines():
        # A piece still too short to stand alone (a heading) always takes the next line.
        if pieces and (len(pieces[-1]) < MIN_CHUNK_CHARS
                       or len(pieces[-1]) + len(line) < MAX_CHUNK_CHARS):
            pieces[-1] += "\n" + line
        else:
            pieces.append(line)
    return pieces


def chunk_file(file: KnowledgeFile) -> list[Chunk]:
    """Split one page at its headings; short sections join the section after them."""
    sections: list[str] = []
    current: list[str] = []
    for line in file.body.splitlines():
        if line.startswith("#") and len("\n".join(current).strip()) >= MIN_CHUNK_CHARS:
            sections.append("\n".join(current).strip())
            current = []
        current.append(line)
    tail = "\n".join(current).strip()
    if sections and len(tail) < MIN_CHUNK_CHARS:
        sections[-1] += "\n\n" + tail  # a short last section has no next one to join
    elif tail:
        sections.append(tail)

    stem = file.name.removesuffix(".md")
    school = _school_of(file.header)
    pieces = [piece for section in sections for piece in _split_long(section)]
    chunks = []
    for number, piece in enumerate(pieces, 1):
        # The page title goes first, so a section called "Fees" still says whose fees.
        text = f"{file.header.title}\n\n{piece}"
        chunks.append(Chunk(id=f"{stem}#{number}", text=text,
                            sha=hashlib.sha256(text.encode()).hexdigest()[:16],
                            header=file.header, school_id=school,
                            status_advice=is_high_risk(text)))
    return chunks


def all_chunks(folder: Path | None = None) -> list[Chunk]:
    return [chunk for file in load_knowledge(folder) for chunk in chunk_file(file)]


def embed(client: OpenAI, texts: list[str], *, model: str = EMBEDDING_MODEL,
          dimensions: int = DIMENSIONS) -> list[list[float]]:
    """One vector per text, in the same order (one API call)."""
    response = client.embeddings.create(model=model, input=texts, dimensions=dimensions)
    return [item.embedding for item in response.data]


def load_index() -> Index | None:
    """The chunks that have a saved vector. None = no embeddings file, so answers stay
    rules-based. Loaded once per pair of paths (the API warms it at startup)."""
    return _load_index(knowledge_path(), embeddings_path())


@cache
def _load_index(folder: Path, vectors_file: Path) -> Index | None:
    if not vectors_file.exists():
        logger.warning("No %s: answers will not use the official pages", vectors_file.name)
        return None
    # A broken file is an error at startup, not a silently weaker assistant.
    saved = json.loads(vectors_file.read_text(encoding="utf-8"))
    every = all_chunks(folder)
    chunks, vectors = [], []
    for chunk in every:
        entry = saved["chunks"].get(chunk.id)
        if entry is not None and entry["sha"] == chunk.sha:
            if len(entry["vector"]) != saved["dimensions"]:
                raise ValueError(f"{vectors_file.name}: {chunk.id} has {len(entry['vector'])}"
                                 f" numbers, not {saved['dimensions']}; rebuild the file")
            chunks.append(chunk)
            vectors.append(entry["vector"])
    if missing := len(every) - len(chunks):
        # Never retrieve a chunk by an old vector: it is left out until the script is run.
        logger.warning("%d chunks have no current vector; run scripts/build_embeddings.py",
                       missing)
    return Index(saved["model"], saved["dimensions"], chunks, vectors)


def _cosine(a: list[float], b: list[float]) -> float:
    norms = math.hypot(*a) * math.hypot(*b)
    return math.sumprod(a, b) / norms if norms else 0.0


def search(index: Index, vector: list[float], *, task_id: str | None,
           school_id: str | None, k: int = TOP_K) -> list[Chunk]:
    """The k closest chunks that score at least MIN_SCORE, best first.

    task_id None = the question matched no task, so every page is searched except its status
    advice. A school's own pages are only searched for that school's students.
    [] = nothing relevant on file.
    """
    scored = []
    for chunk, other in zip(index.chunks, index.vectors, strict=True):
        if chunk.school_id not in (None, school_id):
            continue
        if task_id is not None and task_id not in chunk.header.task_ids:
            continue
        if task_id is None and chunk.status_advice:
            continue
        if (score := _cosine(vector, other)) >= MIN_SCORE:
            scored.append((score, chunk))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [chunk for _, chunk in scored[:k]]
