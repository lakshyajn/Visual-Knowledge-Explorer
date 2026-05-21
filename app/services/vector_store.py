"""
vector_store.py
───────────────
ChromaDB-backed vector store for semantic chunk retrieval.

Why we need this alongside Neo4j:
  - Neo4j is excellent for traversing *relationships* between entities
  - ChromaDB is excellent for finding text chunks *semantically similar*
    to a question
  - Graph-aware RAG uses both: ChromaDB to find the entry points,
    then Neo4j to expand outward through the graph

Embeddings are generated via Gemini's text-embedding-004 model.
"""

import logging
import uuid

import chromadb
from chromadb.config import Settings as ChromaSettings

from app.services.document_parser import TextChunk
from app.services.gemini_service import GeminiService

logger = logging.getLogger(__name__)

COLLECTION_NAME = "document_chunks"


class VectorStore:
    def __init__(self, gemini_service: GeminiService, persist_dir: str = "./chroma_db"):
        self.gemini = gemini_service
        self.client = chromadb.PersistentClient(
            path=persist_dir,
            settings=ChromaSettings(anonymized_telemetry=False),
        )
        self.collection = self.client.get_or_create_collection(
            name=COLLECTION_NAME,
            metadata={"hnsw:space": "cosine"},
        )
        logger.info("VectorStore initialised. Collection has %d chunks.", self.collection.count())

    # ── Ingestion ─────────────────────────────────────────────────────────────

    def add_chunks(self, chunks: list[TextChunk]) -> int:
        """
        Embeds and stores a list of chunks.
        Skips chunks already in the store (idempotent by chunk_id).
        Returns the number of newly added chunks.
        """
        if not chunks:
            return 0

        # Filter out already-stored chunks
        existing_ids = set(self.collection.get(ids=[c.chunk_id for c in chunks])["ids"])
        new_chunks = [c for c in chunks if c.chunk_id not in existing_ids]

        if not new_chunks:
            logger.info("All %d chunks already in vector store.", len(chunks))
            return 0

        texts = [c.text for c in new_chunks]
        ids = [c.chunk_id for c in new_chunks]
        metadatas = [
            {
                "document_id": c.document_id,
                "page": c.page or 0,
                "chunk_id": c.chunk_id,
            }
            for c in new_chunks
        ]

        # Embed in batches to avoid API rate limits (Gemini has per-minute limits)
        batch_size = 20
        all_embeddings: list[list[float]] = []
        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            for text in batch:
                embedding = self.gemini.get_embedding(text, purpose="document")
                all_embeddings.append(embedding)

        self.collection.add(
            ids=ids,
            embeddings=all_embeddings,
            documents=texts,
            metadatas=metadatas,
        )
        logger.info("Added %d new chunks to vector store.", len(new_chunks))
        return len(new_chunks)

    # ── Retrieval ─────────────────────────────────────────────────────────────

    def query(
        self,
        question: str,
        document_id: str | None = None,
        n_results: int = 6,
    ) -> list[dict]:
        """
        Returns the top-n most semantically similar chunks to the question.

        Each result: {"text": str, "document_id": str, "page": int, "score": float}
        """
        query_embedding = self.gemini.get_embedding(question, purpose="query")
        where = {"document_id": document_id} if document_id else None

        results = self.collection.query(
            query_embeddings=[query_embedding],
            n_results=min(n_results, self.collection.count()),
            where=where,
            include=["documents", "metadatas", "distances"],
        )

        output = []
        for doc, meta, dist in zip(
            results["documents"][0],
            results["metadatas"][0],
            results["distances"][0],
        ):
            output.append({
                "text": doc,
                "document_id": meta.get("document_id"),
                "page": meta.get("page", 0),
                "score": 1.0 - dist,  # convert distance to similarity
            })

        return output

    def get_chunks_for_entity(
        self, entity_name: str, document_id: str | None = None, n_results: int = 5
    ) -> list[str]:
        """
        Retrieves text chunks most relevant to a specific entity name.
        Used to generate node summaries.
        """
        results = self.query(entity_name, document_id=document_id, n_results=n_results)
        return [r["text"] for r in results]

    # ── Deletion ──────────────────────────────────────────────────────────────

    def delete_document_chunks(self, document_id: str):
        """Remove all chunks belonging to a document (e.g. on re-upload)."""
        self.collection.delete(where={"document_id": document_id})
        logger.info("Deleted chunks for document %s.", document_id)