"""
rag/ingest.py
One-time ingestion of the ICMR-NIN source documents into dense FAISS and
sparse BM25 indexes.

Usage:
    python -m backend.rag.ingest

Sources come from Settings.rag_sources ("path|title;path|title"). Each chunk
carries `source_title` and a 1-based `page_number`, so an answer can cite
"ICMR-NIN Dietary Guidelines for Indians 2024, page 49" -- PyPDFLoader's
`page` is 0-based and was shown to users as "Page 0". A manifest records how
the index was built, so a later change of embedding model or chunking is
detected instead of silently mixing vectors.
"""
from __future__ import annotations

import json
import os
import pickle
import re
from datetime import datetime, timezone
from pathlib import Path

try:
    from langchain_text_splitters import RecursiveCharacterTextSplitter
except ImportError:
    from langchain.text_splitter import RecursiveCharacterTextSplitter
from langchain_community.document_loaders import PyPDFLoader
from langchain_huggingface import HuggingFaceEmbeddings
from loguru import logger

from backend.config import get_settings

settings = get_settings()

MANIFEST = "manifest.json"


def configured_sources() -> list[tuple[str, str]]:
    """[(path, title)] from Settings.rag_sources, falling back to pdf_path."""
    sources = []
    for entry in (settings.rag_sources or "").split(";"):
        if not entry.strip():
            continue
        path, _, title = entry.partition("|")
        sources.append((path.strip(), title.strip() or Path(path.strip()).stem))
    return sources or [(settings.pdf_path, "ICMR-NIN Dietary Guidelines for Indians")]


def load_and_split_pdf(pdf_path: str, title: str | None = None) -> list:
    """Load one PDF and split it into overlapping chunks with citation metadata."""
    if not Path(pdf_path).exists():
        raise FileNotFoundError(
            f"PDF not found at '{pdf_path}'. Place the ICMR-NIN source documents in the data/ folder."
        )
    logger.info("Loading PDF: {}", pdf_path)
    pages = PyPDFLoader(pdf_path).load()
    for page in pages:
        page.metadata["source_title"] = title or Path(pdf_path).stem
        page.metadata["page_number"] = int(page.metadata.get("page", 0)) + 1
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=settings.chunk_size,
        chunk_overlap=settings.chunk_overlap,
        # Paragraphs, then lines, then sentences: tables are line-structured,
        # so splitting on lines before sentences keeps rows together.
        separators=["\n\n", "\n", ". ", " "],
    )
    chunks = splitter.split_documents(pages)
    logger.info("{}: {} pages -> {} chunks", title, len(pages), len(chunks))
    return chunks


def load_all_sources() -> list:
    chunks = []
    for path, title in configured_sources():
        chunks.extend(load_and_split_pdf(path, title))
    return chunks


def get_embeddings() -> HuggingFaceEmbeddings:
    return HuggingFaceEmbeddings(model_name=settings.embedding_model)


def build_faiss_store(chunks: list, embeddings: HuggingFaceEmbeddings) -> None:
    from langchain_community.vectorstores import FAISS

    store_path = settings.vector_store_path
    os.makedirs(store_path, exist_ok=True)
    logger.info("Building FAISS index ...")
    vectorstore = FAISS.from_documents(chunks, embeddings)
    vectorstore.save_local(store_path)
    logger.info("FAISS index saved to {}", store_path)


def build_bm25_store(chunks: list) -> None:
    from rank_bm25 import BM25Okapi

    store_path = Path(settings.vector_store_path)
    store_path.mkdir(parents=True, exist_ok=True)
    logger.info("Building RankBM25 sparse index ...")
    texts = [chunk.page_content for chunk in chunks]
    tokens = [_tokenize(text) for text in texts]
    payload = {
        "texts": texts,
        "metadatas": [getattr(chunk, "metadata", {}) for chunk in chunks],
        "tokens": tokens,
        "bm25": BM25Okapi(tokens),
    }
    with (store_path / "bm25.pkl").open("wb") as fh:
        pickle.dump(payload, fh)
    logger.info("BM25 index saved to {}", store_path / "bm25.pkl")


def build_chroma_store(chunks: list, embeddings: HuggingFaceEmbeddings) -> None:
    from langchain_community.vectorstores import Chroma

    store_path = settings.vector_store_path
    logger.info("Building ChromaDB collection ...")
    Chroma.from_documents(
        chunks,
        embeddings,
        persist_directory=store_path,
        collection_name="icmr_nin_guidelines",
    )
    logger.info("ChromaDB persisted to {}", store_path)


def write_manifest(chunks: list) -> None:
    manifest = {
        "built_at": datetime.now(timezone.utc).isoformat(),
        "embedding_model": settings.embedding_model,
        "chunk_size": settings.chunk_size,
        "chunk_overlap": settings.chunk_overlap,
        "sources": [{"path": path, "title": title} for path, title in configured_sources()],
        "chunks": len(chunks),
    }
    path = Path(settings.vector_store_path) / MANIFEST
    path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    logger.info("Manifest written to {}", path)


def ingest() -> bool:
    """
    Build both indexes. Returns True only if both were written.

    This used to swallow a dense-indexing failure, log a warning and then say
    "Ingestion complete". That is how the repository ended up shipping
    `bm25.pkl` with no `index.faiss`: the embedding step failed once, nothing
    downstream treated it as a failure, and retrieval quietly ran on one arm
    from then on. Half an index is not a complete ingestion.
    """
    chunks = load_all_sources()
    build_bm25_store(chunks)
    try:
        embeddings = get_embeddings()
        build_faiss_store(chunks, embeddings)
        if settings.vector_store_type != "faiss":
            build_chroma_store(chunks, embeddings)
    except Exception as exc:
        logger.error(
            "Dense vector store indexing FAILED ({}: {}). The sparse BM25 "
            "index was built, so retrieval will work at reduced quality, but "
            "this ingestion is INCOMPLETE -- rerun it once the cause is fixed "
            "(usually no network access to download '{}').",
            type(exc).__name__, exc, settings.embedding_model,
        )
        return False
    write_manifest(chunks)
    logger.info("Ingestion complete: dense and sparse indexes written")
    return True


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-zA-Z0-9]+", text.lower())


if __name__ == "__main__":
    # Exit non-zero on a partial build so a deployment step or CI job notices.
    raise SystemExit(0 if ingest() else 1)
