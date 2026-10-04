"""
rag/retriever.py
Hybrid dense+sparse retrieval with optional cross-encoder reranking.
"""
from __future__ import annotations

import pickle
import re
import threading
from functools import lru_cache
from pathlib import Path
from typing import List

from loguru import logger

from backend.config import get_settings

settings = get_settings()

#: Why each retrieval arm is unavailable, if it is. `lru_cache` does not cache
#: exceptions, so without this a missing FAISS index made every single query
#: reconstruct HuggingFaceEmbeddings and try to load the store again -- seconds
#: of work per call to reach the same failure. The first failure is recorded
#: and reported; it is not retried until the process restarts or
#: `reset_retrieval_state()` is called.
_FAILURES: dict[str, str] = {}
_FAILURE_LOCK = threading.Lock()


def _record_failure(arm: str, exc: BaseException) -> None:
    """Remember why an arm is down, and say so once at a level people see."""
    message = f"{type(exc).__name__}: {exc}"
    with _FAILURE_LOCK:
        first = arm not in _FAILURES
        _FAILURES[arm] = message
    if first:
        logger.warning(
            "RAG {} retrieval unavailable ({}). Retrieval continues on the "
            "remaining arm(s) at reduced quality; run "
            "`python -m backend.rag.ingest` to rebuild the indexes.",
            arm, message,
        )


def reset_retrieval_state() -> None:
    """Forget cached stores and failures -- call after re-running ingestion."""
    with _FAILURE_LOCK:
        _FAILURES.clear()
    for loader in (_load_vectorstore, _load_bm25, _load_cross_encoder):
        clear = getattr(loader, "cache_clear", None)
        if clear is not None:
            clear()


def retrieval_status() -> dict:
    """
    What retrieval can actually do right now, for /health and for logs.

    The audit found this system running on BM25 alone -- `index.faiss` had
    never been written, because ingestion catches its own embedding failure
    and still reports success. Nothing anywhere said so: the dense failure was
    logged at DEBUG, below the configured level, and the health endpoint did
    not mention retrieval at all.
    """
    store_path = Path(settings.vector_store_path)
    faiss_present = (store_path / "index.faiss").exists()
    bm25_present = (store_path / "bm25.pkl").exists()

    with _FAILURE_LOCK:
        failures = dict(_FAILURES)

    dense_ok = faiss_present and "dense" not in failures
    sparse_ok = bm25_present and "sparse" not in failures

    if dense_ok and sparse_ok:
        status = "ok"
    elif dense_ok or sparse_ok:
        status = "degraded"
    else:
        status = "unavailable"

    return {
        "status": status,
        "dense": "ok" if dense_ok else "unavailable",
        "sparse": "ok" if sparse_ok else "unavailable",
        "vector_store_path": str(store_path),
        "index_files_present": {"index.faiss": faiss_present, "bm25.pkl": bm25_present},
        "failures": failures,
        "detail": (
            "Hybrid dense + sparse retrieval is active."
            if status == "ok" else
            "Retrieval is running on one arm only; answers are grounded in "
            "fewer and less relevant passages. Run "
            "`python -m backend.rag.ingest` to rebuild the indexes."
            if status == "degraded" else
            "No retrieval index is loadable; answers are ungrounded. Run "
            "`python -m backend.rag.ingest`."
        ),
    }

HINGLISH_TO_ENGLISH = {
    "aata": "wheat flour",
    "atta": "wheat flour",
    "bhook": "hunger",
    "bimari": "disease",
    "chawal": "rice",
    "cheeni": "sugar",
    "dahi": "curd yogurt",
    "dal": "lentils pulses",
    "dawai": "medicine",
    "dawa": "medicine",
    "khana": "food meal",
    "namak": "salt sodium",
    "roti": "chapati wheat flatbread",
    "sabzi": "vegetable curry",
    "subah": "morning",
    "shaam": "evening",
    "raat": "night dinner",
    "tel": "oil fat",
}


@lru_cache(maxsize=1)
def _load_vectorstore():
    """Lazily load the vector store once and cache it."""
    if settings.vector_store_type == "faiss":
        index = Path(settings.vector_store_path) / "index.faiss"
        if not index.exists():
            # Fail before paying for the embedding model. Constructing it
            # downloads and initialises a transformer; doing that to discover
            # a missing file is expensive on every query.
            raise FileNotFoundError(
                f"FAISS index not found at {index}. "
                "Run `python -m backend.rag.ingest` to build it."
            )

    from langchain_huggingface import HuggingFaceEmbeddings

    embeddings = HuggingFaceEmbeddings(model_name=settings.embedding_model)
    if settings.vector_store_type == "faiss":
        from langchain_community.vectorstores import FAISS

        store = FAISS.load_local(
            settings.vector_store_path,
            embeddings,
            allow_dangerous_deserialization=True,
        )
    else:
        from langchain_community.vectorstores import Chroma

        store = Chroma(
            persist_directory=settings.vector_store_path,
            embedding_function=embeddings,
            collection_name="icmr_nin_guidelines",
        )
    logger.info("Vector store loaded ({})", settings.vector_store_type)
    return store


@lru_cache(maxsize=1)
def _load_bm25():
    path = Path(settings.vector_store_path) / "bm25.pkl"
    if not path.exists():
        raise FileNotFoundError(f"BM25 index not found at {path}")
    with path.open("rb") as fh:
        payload = pickle.load(fh)
    logger.info("BM25 sparse index loaded")
    return payload


@lru_cache(maxsize=1)
def _load_cross_encoder():
    try:
        from sentence_transformers import CrossEncoder
        model_name = getattr(settings, "cross_encoder_model", None) or "cross-encoder/ms-marco-MiniLM-L-6-v2"
        logger.info("Loading cross-encoder reranker: {}", model_name)
        return CrossEncoder(model_name)
    except Exception as exc:
        logger.warning("CrossEncoder unavailable ({}); using first-stage ranking.", exc)
        return None


def retrieve(query: str, k: int | None = None) -> List[dict]:
    """
    Retrieve relevant ICMR-NIN passages using dense FAISS, sparse BM25, and reranking.
    """
    k = k or settings.top_k_retrieval
    normalized_query = normalize_hinglish_query(query)
    try:
        candidates = _hybrid_candidates(normalized_query, dense_k=10, sparse_k=10)
        passages = _rerank(normalized_query, candidates, k=min(k, 4))
        if candidates:
            # An empty result here means the reranker judged every candidate
            # irrelevant. That is an answer, not a failure: falling through to
            # the unranked dense search would re-inject the passages it rejected.
            logger.debug("Hybrid RAG retrieved {} passages for query: '{}'", len(passages), normalized_query[:80])
            return passages
    except Exception as exc:
        logger.warning("Hybrid RAG retrieval failed ({}); trying dense fallback.", exc)

    try:
        store = _dense_store()
        docs = store.similarity_search(normalized_query, k=k)
        passages = [_passage(d.page_content, d.metadata) for d in docs]
        logger.debug("RAG retrieved {} passages for query: '{}'", len(passages), normalized_query[:80])
        return passages
    except Exception:
        logger.warning("RAG returned no context for this query.")
        return []


def normalize_hinglish_query(query: str) -> str:
    tokens = re.findall(r"\w+|[^\w\s]", query, flags=re.UNICODE)
    expanded: list[str] = []
    for token in tokens:
        replacement = HINGLISH_TO_ENGLISH.get(token.lower())
        expanded.append(f"{token} {replacement}" if replacement else token)
    return " ".join(expanded)


def _hybrid_candidates(query: str, dense_k: int = 10, sparse_k: int = 10) -> list[dict]:
    candidates: list[dict] = []
    seen: set[str] = set()

    try:
        store = _dense_store()
        for doc in store.similarity_search(query, k=dense_k):
            text = doc.page_content
            if text not in seen:
                candidates.append(_passage(text, doc.metadata))
                seen.add(text)
    except Exception:
        pass  # _dense_store has already recorded and announced this.

    try:
        if "sparse" in _FAILURES:
            raise RuntimeError(_FAILURES["sparse"])
        bm25_payload = _load_bm25()
        scores = bm25_payload["bm25"].get_scores(_tokenize(query))
        ranked = sorted(range(len(scores)), key=lambda idx: scores[idx], reverse=True)[:sparse_k]
        for idx in ranked:
            text = bm25_payload["texts"][idx]
            metadata = bm25_payload.get("metadatas", [])
            if text not in seen:
                candidates.append(_passage(text, metadata[idx] if idx < len(metadata) else {}))
                seen.add(text)
    except Exception as exc:
        _record_failure("sparse", exc)
    return candidates[: dense_k + sparse_k]


def _dense_store():
    """
    The dense store, or a fast re-raise of why it is not available.

    The failure is recorded here rather than in the callers, so the "load
    once, fail once" guarantee holds wherever the store is asked for.
    """
    if "dense" in _FAILURES:
        raise RuntimeError(_FAILURES["dense"])
    try:
        return _load_vectorstore()
    except Exception as exc:
        _record_failure("dense", exc)
        raise


def _passage(text: str, metadata: dict) -> dict:
    """
    A retrieved passage with what a citation needs. Indexes built before the
    October 2026 ingest carry only PyPDFLoader's 0-based `page`, shown to
    users as "Page 0"; `page_number` is 1-based.
    """
    metadata = metadata or {}
    page = metadata.get("page_number")
    if page is None:
        page = int(metadata.get("page", 0) or 0) + 1
    return {
        "text": text,
        "page": page,
        "source_title": metadata.get("source_title") or "ICMR-NIN Dietary Guidelines for Indians 2024",
    }


def _rerank(query: str, candidates: list[dict], k: int) -> list[dict]:
    """
    Order candidates by cross-encoder relevance and drop those below
    `rerank_min_score`. The top k used to be returned whatever their score,
    so an unrelated passage was always injected into the prompt; now a query
    with nothing relevant in the guidelines gets no passages, and the prompt
    says so.
    """
    if not candidates:
        return []
    reranker = _load_cross_encoder()
    if reranker is None:
        return candidates[:k]
    try:
        scores = reranker.predict([(query, c["text"]) for c in candidates])
        ranked = sorted(zip(candidates, scores), key=lambda item: float(item[1]), reverse=True)
        floor = float(getattr(settings, "rerank_min_score", -4.0))
        return [{**c, "score": round(float(score), 2)}
                for c, score in ranked[:k] if float(score) >= floor]
    except Exception as exc:
        logger.warning("Cross-encoder reranking failed ({}); using first-stage order.", exc)
        return candidates[:k]


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-zA-Z0-9]+", text.lower())
