"""Tests for the retrieval over the cleaned official pages (T2, RAG).

Most tests use tiny pages and hand-made two-number vectors. The last two read the committed
data/knowledge/embeddings.json: they fail until scripts/build_embeddings.py has been run
after the pages last changed. No network anywhere.
"""

import json
from datetime import date

import pytest

from student_workflow.config import embeddings_path, knowledge_path
from student_workflow.knowledge import KnowledgeHeader, parse, render
from student_workflow.retrieval import (
    MAX_CHUNK_CHARS,
    Index,
    all_chunks,
    chunk_file,
    load_index,
    search,
)

DMV_URL = "https://www.dmv.ca.gov/portal/sample/"
ARCHIVED_LOS_RIOS_URL = "https://web.archive.org/web/2026/https://losrios.edu/admissions/x"
TEXT = "Bring your passport and two proofs of residency to the office. " * 4


def page(name="sample", body=f"# Title\n\n{TEXT}", task_ids=("task_dmv_id",), url=DMV_URL):
    header = KnowledgeHeader(title="Sample page", source_url=url, publisher="Sample",
                             retrieved_on=date(2026, 12, 2), task_ids=list(task_ids),
                             verification_status="needs_verification")
    return parse(f"{name}.md", render(header, body))


def index_of(*pairs):
    """An index from (chunk, vector) pairs."""
    return Index("test-embed", 2, [chunk for chunk, _ in pairs], [vec for _, vec in pairs])


def test_sections_split_at_headings():
    chunks = chunk_file(page(body=f"# Title\n\n{TEXT}\n\n## Fees\n\n{TEXT}"))
    assert [chunk.id for chunk in chunks] == ["sample#1", "sample#2"]
    assert chunks[1].text.startswith("Sample page\n\n## Fees")


def test_short_section_joins_the_next():
    chunks = chunk_file(page(body=f"# Title\n\nHome\n\n## Fees\n\n{TEXT}"))
    assert len(chunks) == 1
    assert "Home" in chunks[0].text and "## Fees" in chunks[0].text


def test_long_section_is_cut_between_lines():
    lines = [f"line {n} " + "x" * 400 for n in range(8)]
    chunks = chunk_file(page(body="# Title\n" + "\n".join(lines)))
    assert len(chunks) > 1
    assert all(len(chunk.text) < MAX_CHUNK_CHARS + 500 for chunk in chunks)
    assert all(line in "".join(chunk.text for chunk in chunks) for line in lines)


def test_heading_stays_with_the_long_line_under_it():
    chunks = chunk_file(page(body="## Page 1\n\n" + "y" * 3000))
    assert len(chunks) == 1
    assert "## Page 1" in chunks[0].text


def test_los_rios_pages_are_for_crc_students_only():
    assert chunk_file(page(url=ARCHIVED_LOS_RIOS_URL))[0].school_id == "crc"
    assert chunk_file(page())[0].school_id is None


def test_search_ranks_closest_first():
    near, far = chunk_file(page("near"))[0], chunk_file(page("far"))[0]
    index = index_of((far, [0.6, 0.8]), (near, [1.0, 0.1]))
    assert search(index, [1.0, 0.0], task_id="task_dmv_id", school_id=None) == [near, far]


def test_search_leaves_out_weak_matches():
    chunk = chunk_file(page())[0]
    assert search(index_of((chunk, [0.0, 1.0])), [1.0, 0.0], task_id=None, school_id=None) == []


def test_search_keeps_to_the_matched_task():
    dmv = chunk_file(page("dmv"))[0]
    bank = chunk_file(page("bank", task_ids=["task_bank_account"]))[0]
    index = index_of((dmv, [1.0, 0.0]), (bank, [1.0, 0.0]))
    assert search(index, [1.0, 0.0], task_id="task_bank_account", school_id=None) == [bank]
    assert len(search(index, [1.0, 0.0], task_id=None, school_id=None)) == 2


def test_a_question_without_a_task_never_searches_status_advice():
    status = chunk_file(page(body="# Title\n\nStudents must keep their F-1 status. " * 6))[0]
    assert status.status_advice
    index = index_of((status, [1.0, 0.0]))
    assert search(index, [1.0, 0.0], task_id=None, school_id=None) == []
    assert search(index, [1.0, 0.0], task_id="task_dmv_id", school_id=None) == [status]


def test_school_pages_only_reach_that_schools_students():
    crc = chunk_file(page(url=ARCHIVED_LOS_RIOS_URL))[0]
    index = index_of((crc, [1.0, 0.0]))
    assert search(index, [1.0, 0.0], task_id=None, school_id="crc") == [crc]
    assert search(index, [1.0, 0.0], task_id=None, school_id="other_school") == []
    assert search(index, [1.0, 0.0], task_id=None, school_id=None) == []


def test_no_embeddings_file_means_no_index(tmp_path, monkeypatch):
    monkeypatch.setenv("EMBEDDINGS_PATH", str(tmp_path / "missing.json"))
    assert load_index() is None


def test_changed_chunk_is_left_out_until_re_embedded(tmp_path, monkeypatch):
    (tmp_path / "sample.md").write_text(render(page().header, f"# Title\n\n{TEXT}"),
                                        encoding="utf-8")
    saved = {"model": "test-embed", "dimensions": 2,
             "chunks": {"sample#1": {"sha": "old-text-hash", "vector": [1.0, 0.0]}}}
    (tmp_path / "embeddings.json").write_text(json.dumps(saved), encoding="utf-8")
    monkeypatch.setenv("KNOWLEDGE_PATH", str(tmp_path))
    monkeypatch.setenv("EMBEDDINGS_PATH", str(tmp_path / "embeddings.json"))
    assert load_index().chunks == []


def test_vectors_default_to_beside_the_pages(tmp_path, monkeypatch):
    monkeypatch.delenv("EMBEDDINGS_PATH", raising=False)
    monkeypatch.setenv("KNOWLEDGE_PATH", str(tmp_path))
    assert embeddings_path() == tmp_path / "embeddings.json"


def test_a_wrong_length_vector_fails_at_load(tmp_path, monkeypatch):
    (tmp_path / "sample.md").write_text(render(page().header, f"# Title\n\n{TEXT}"),
                                        encoding="utf-8")
    sha = chunk_file(page())[0].sha
    saved = {"model": "test-embed", "dimensions": 2,
             "chunks": {"sample#1": {"sha": sha, "vector": [1.0, 0.0, 0.0]}}}
    (tmp_path / "embeddings.json").write_text(json.dumps(saved), encoding="utf-8")
    monkeypatch.setenv("KNOWLEDGE_PATH", str(tmp_path))
    monkeypatch.setenv("EMBEDDINGS_PATH", str(tmp_path / "embeddings.json"))
    with pytest.raises(ValueError, match="sample#1 has 3 numbers, not 2"):
        load_index()


def _saved() -> dict:
    return json.loads(embeddings_path().read_text(encoding="utf-8"))


def test_saved_vectors_cover_every_chunk():
    saved = _saved()["chunks"]
    stale = [chunk.id for chunk in all_chunks()
             if saved.get(chunk.id, {}).get("sha") != chunk.sha]
    assert stale == [], "pages changed: run scripts/build_embeddings.py"


SAMPLES = json.loads((knowledge_path() / "sample_questions.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("sample", SAMPLES, ids=[s["question"] for s in SAMPLES])
def test_sample_question_finds_its_page(sample):
    # The question's vector was saved by the build script, so this ranks real vectors offline.
    vector = _saved()["questions"][sample["question"]]
    found = search(load_index(), vector, task_id=sample["task_id"],
                   school_id=sample["school_id"])
    pages = {chunk.id.split("#")[0] for chunk in found}
    if sample["pages"]:
        assert pages & set(sample["pages"]), pages
    else:
        assert found == []  # nothing on file is about it: the honest "ask your office"
