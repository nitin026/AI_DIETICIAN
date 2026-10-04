"""
tests/test_rag_retrieval_health.py
==================================

Regression tests for audit item 10: retrieval was running on one arm and
nothing said so.

`rag/vector_store/` shipped with `bm25.pkl` and no `index.faiss`. Every query
therefore used sparse retrieval only. Three things kept that invisible:

  * `ingest()` caught its own dense-indexing failure, logged a warning and
    then reported "Ingestion complete" with a zero exit code, so the partial
    build looked like a success;
  * `_hybrid_candidates` caught the resulting load error at DEBUG level, below
    the configured log level, so nothing appeared in the logs at runtime;
  * `/health` said "healthy" because it did not look at retrieval at all.

And it was expensive as well as silent: `lru_cache` does not cache exceptions,
so every single query reconstructed a sentence-transformer before failing.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.rag import ingest as ingest_module
from backend.rag import retriever


@pytest.fixture(autouse=True)
def clean_retrieval_state():
    retriever.reset_retrieval_state()
    yield
    retriever.reset_retrieval_state()


@pytest.fixture
def empty_store(tmp_path, monkeypatch):
    """A vector-store directory with neither index present."""
    monkeypatch.setattr(retriever.settings, "vector_store_path", str(tmp_path))
    return tmp_path


# ── Status reporting ─────────────────────────────────────────────────────────

def test_status_reports_degraded_when_only_one_index_exists(empty_store):
    (empty_store / "bm25.pkl").write_bytes(b"x")
    status = retriever.retrieval_status()

    assert status["status"] == "degraded"
    assert status["dense"] == "unavailable"
    assert status["sparse"] == "ok"
    assert "ingest" in status["detail"]


def test_status_is_ok_only_when_both_arms_are_available(empty_store):
    (empty_store / "bm25.pkl").write_bytes(b"x")
    (empty_store / "index.faiss").write_bytes(b"x")
    assert retriever.retrieval_status()["status"] == "ok"


def test_status_is_unavailable_with_no_indexes(empty_store):
    status = retriever.retrieval_status()
    assert status["status"] == "unavailable"
    assert status["dense"] == status["sparse"] == "unavailable"


def test_a_recorded_failure_downgrades_a_present_index(empty_store):
    """A file on disk that will not load is not a working arm."""
    (empty_store / "index.faiss").write_bytes(b"not actually an index")
    (empty_store / "bm25.pkl").write_bytes(b"x")
    assert retriever.retrieval_status()["status"] == "ok"

    retriever._record_failure("dense", RuntimeError("corrupt index"))
    status = retriever.retrieval_status()
    assert status["status"] == "degraded"
    assert "corrupt index" in status["failures"]["dense"]


def test_the_shipped_repository_state_is_what_the_audit_described(empty_store):
    """bm25.pkl and no index.faiss — degraded, and it says which arm is down."""
    (empty_store / "bm25.pkl").write_bytes(b"x")
    status = retriever.retrieval_status()
    assert status["index_files_present"] == {"index.faiss": False, "bm25.pkl": True}
    assert status["status"] != "ok"


# ── A missing index must be cheap to discover ────────────────────────────────

def test_missing_index_fails_before_building_the_embedding_model(empty_store, monkeypatch):
    """
    The check must come first. Constructing HuggingFaceEmbeddings downloads and
    initialises a transformer -- roughly 36 seconds cold -- and doing that to
    find out a file is absent is the whole cost of this bug, paid per query.
    """
    import langchain_huggingface

    def _must_not_be_called(*args, **kwargs):
        raise AssertionError("the embedding model was constructed before the file check")

    monkeypatch.setattr(langchain_huggingface, "HuggingFaceEmbeddings", _must_not_be_called)
    retriever._load_vectorstore.cache_clear()

    with pytest.raises(FileNotFoundError, match="ingest"):
        retriever._load_vectorstore()


def test_a_known_failure_is_not_retried(empty_store, monkeypatch):
    calls: list[int] = []

    def _counting_load():
        calls.append(1)
        raise RuntimeError("index unreadable")

    monkeypatch.setattr(retriever, "_load_vectorstore", _counting_load)

    for _ in range(5):
        with pytest.raises(RuntimeError):
            retriever._dense_store()

    assert len(calls) == 1, (
        f"the dense store was loaded {len(calls)} times for one known failure"
    )


def test_resetting_state_allows_a_retry_after_reingestion(empty_store, monkeypatch):
    monkeypatch.setattr(
        retriever, "_load_vectorstore",
        lambda: (_ for _ in ()).throw(RuntimeError("index unreadable")),
    )
    with pytest.raises(RuntimeError):
        retriever._dense_store()
    assert "dense" in retriever._FAILURES

    retriever.reset_retrieval_state()
    assert retriever._FAILURES == {}


def test_the_first_failure_is_logged_where_people_will_see_it(empty_store, caplog):
    """It was logged at DEBUG, below the configured level, so nobody ever did."""
    import logging

    class _Sink(logging.Handler):
        def __init__(self):
            super().__init__()
            self.records: list[str] = []

        def emit(self, record):
            self.records.append(record.getMessage())

    sink = _Sink()
    handler_id = retriever.logger.add(sink, level="WARNING")
    try:
        retriever._record_failure("dense", FileNotFoundError("no index.faiss"))
        retriever._record_failure("dense", FileNotFoundError("no index.faiss"))
    finally:
        retriever.logger.remove(handler_id)

    assert len(sink.records) == 1, "the same failure was announced more than once"
    assert "unavailable" in sink.records[0]


# ── Retrieval degrades, it does not crash ────────────────────────────────────

def test_retrieve_returns_empty_rather_than_raising(empty_store):
    assert retriever.retrieve("what should a diabetic eat for breakfast") == []


def test_retrieve_still_works_on_the_sparse_arm_alone(monkeypatch):
    """Degraded means fewer and less relevant passages, not none."""
    monkeypatch.setattr(
        retriever, "_load_vectorstore",
        lambda: (_ for _ in ()).throw(FileNotFoundError("no index.faiss")),
    )
    monkeypatch.setattr(retriever, "_load_cross_encoder", lambda: None)
    monkeypatch.setattr(retriever, "_load_bm25", lambda: {
        "bm25": _StubBM25(),
        "texts": ["Pulses are a good source of protein.", "Limit added salt."],
        "metadatas": [{"page": 12}, {"page": 40}],
    })

    passages = retriever.retrieve("protein pulses")
    # Stored 0-based by PyPDFLoader; shown 1-based since the October 2026 ingest.
    assert passages and passages[0]["page"] == 13


class _StubBM25:
    def get_scores(self, tokens):
        return [2.0, 0.1]


# ── Ingestion must not call a half-built index a success ─────────────────────

def test_partial_ingestion_reports_failure(monkeypatch):
    monkeypatch.setattr(ingest_module, "load_and_split_pdf", lambda path, title=None: ["chunk"])
    monkeypatch.setattr(ingest_module, "write_manifest", lambda chunks: None)
    monkeypatch.setattr(ingest_module, "build_bm25_store", lambda chunks: None)
    monkeypatch.setattr(
        ingest_module, "get_embeddings",
        lambda: (_ for _ in ()).throw(OSError("cannot reach huggingface.co")),
    )
    assert ingest_module.ingest() is False


def test_complete_ingestion_reports_success(monkeypatch):
    monkeypatch.setattr(ingest_module, "load_and_split_pdf", lambda path, title=None: ["chunk"])
    monkeypatch.setattr(ingest_module, "write_manifest", lambda chunks: None)
    monkeypatch.setattr(ingest_module, "build_bm25_store", lambda chunks: None)
    monkeypatch.setattr(ingest_module, "get_embeddings", lambda: object())
    monkeypatch.setattr(ingest_module, "build_faiss_store", lambda chunks, emb: None)
    monkeypatch.setattr(ingest_module.settings, "vector_store_type", "faiss")
    assert ingest_module.ingest() is True


# ── Phase 3.6: citations, thresholds, sources ───────────────────────────────

def test_passages_carry_a_one_based_page_and_a_source_title():
    from backend.rag.retriever import _passage
    legacy = _passage("text", {"page": 0})
    assert legacy["page"] == 1
    current = _passage("text", {"page": 4, "page_number": 5,
                                "source_title": "ICMR-NIN Nutrient Requirements for Indians 2020"})
    assert current["page"] == 5 and "2020" in current["source_title"]


def test_irrelevant_passages_are_dropped_by_the_reranker(monkeypatch):
    from backend.rag import retriever

    class FakeReranker:
        def predict(self, pairs):
            return [6.0 if "protein" in text else -9.0 for _, text in pairs]

    monkeypatch.setattr(retriever, "_load_cross_encoder", lambda: FakeReranker())
    kept = retriever._rerank("protein", [{"text": "protein 0.83 g/kg"}, {"text": "map of Paris"}], k=4)
    assert [p["text"] for p in kept] == ["protein 0.83 g/kg"]
    assert kept[0]["score"] == 6.0


def test_nothing_relevant_returns_nothing(monkeypatch):
    from backend.rag import retriever

    class RejectAll:
        def predict(self, pairs):
            return [-10.0] * len(pairs)

    monkeypatch.setattr(retriever, "_load_cross_encoder", lambda: RejectAll())
    monkeypatch.setattr(retriever, "_hybrid_candidates", lambda q, **k: [{"text": "x", "page": 1}])
    assert retriever.retrieve("what is the capital of France") == []


def test_both_icmr_documents_are_configured_sources():
    from backend.rag.ingest import configured_sources
    titles = [title for _, title in configured_sources()]
    assert any("Dietary Guidelines" in t for t in titles)
    assert any("Nutrient Requirements" in t for t in titles)
