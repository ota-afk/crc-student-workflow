"""Turn the cleaned official pages into saved vectors for the assistant's retrieval (T2).

    uv run --env-file .env python scripts/build_embeddings.py

Needs OPENAI_API_KEY. Splits every page in data/knowledge/ into chunks (the same split the
API uses: src/student_workflow/retrieval.py), embeds each chunk once, and writes
data/knowledge/embeddings.json. It also embeds the questions in
data/knowledge/sample_questions.json, so tests/test_retrieval.py can check the ranking with
real vectors and no network.

Run it again after scripts/ingest_sources.py changes a page: the API leaves out any chunk
whose text no longer matches its saved vector, and a test fails until this is re-run.
"""

import json
import logging
import os
import sys

from openai import OpenAI, OpenAIError

from student_workflow.config import embeddings_path, knowledge_path
from student_workflow.retrieval import DIMENSIONS, EMBEDDING_MODEL, all_chunks, embed

logger = logging.getLogger("build_embeddings")

# Well under the API's per-request limits (2,048 inputs and 300,000 tokens).
BATCH = 100
# Six decimals is far finer than the ranking needs, and keeps the committed file small.
DECIMALS = 6


def _embed_all(client: OpenAI, texts: list[str]) -> list[list[float]]:
    vectors = []
    for start in range(0, len(texts), BATCH):
        batch = embed(client, texts[start:start + BATCH])
        vectors += [[round(value, DECIMALS) for value in vector] for vector in batch]
    return vectors


def main() -> int:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(message)s")
    key = os.getenv("OPENAI_API_KEY")
    if not key:
        logger.error("OPENAI_API_KEY is not set (run with: uv run --env-file .env ...)")
        return 1
    chunks = all_chunks()
    questions = [item["question"] for item in json.loads(
        (knowledge_path() / "sample_questions.json").read_text(encoding="utf-8"))]
    try:
        with OpenAI(api_key=key, timeout=60, max_retries=2) as client:
            chunk_vectors = _embed_all(client, [chunk.text for chunk in chunks])
            question_vectors = _embed_all(client, questions)
    except OpenAIError as error:
        # Nothing is written, so the last good file stays in place.
        logger.error("Embedding failed: %s", error)
        return 1

    saved = {
        "model": EMBEDDING_MODEL,
        "dimensions": DIMENSIONS,
        "chunks": {chunk.id: {"sha": chunk.sha, "vector": vector}
                   for chunk, vector in zip(chunks, chunk_vectors, strict=True)},
        "questions": dict(zip(questions, question_vectors, strict=True)),
    }
    path = embeddings_path()
    path.write_text(json.dumps(saved, separators=(",", ":")) + "\n", encoding="utf-8")
    logger.info("Wrote %d chunk vectors and %d question vectors to %s",
                len(chunks), len(questions), path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
