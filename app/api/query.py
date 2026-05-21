"""
api/query.py
────────────
Graph-aware RAG endpoint.

The key differentiator from plain RAG:

  Plain RAG:   question → vector search → top-k chunks → LLM → answer

  Graph RAG:   question → vector search → top-k chunks
                       ↓
               extract entities from those chunks
                       ↓
               Neo4j graph traversal (max_hops)
                       ↓
               combine chunk context + graph context → LLM → answer

The graph traversal adds *relational context* that vector search alone
misses. For example: if the question is about "inflation", the graph
can pull in that "inflation → impacts → bond prices → impacts → yields",
giving the LLM a richer reasoning basis.
"""

import logging
import re

from fastapi import APIRouter, Depends

from app.models.schemas import QueryRequest, QueryResponse
from app.services.neo4j_service import Neo4jService, _make_id
from app.services.vector_store import VectorStore
from app.services.gemini_service import GeminiService
from app.services.auth_utils import get_current_user
from app.dependencies import get_neo4j_service, get_vector_store, get_gemini_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/query", tags=["query"])


@router.post("", response_model=QueryResponse)
async def query_documents(
    request: QueryRequest,
    neo4j: Neo4jService = Depends(get_neo4j_service),
    vector_store: VectorStore = Depends(get_vector_store),
    gemini: GeminiService = Depends(get_gemini_service),
    current_user: dict = Depends(get_current_user),
):
    """
    Graph-aware RAG pipeline.

    Steps:
      1. Semantic search  → find top-k relevant chunks
      2. Entity extraction → pull entity names from those chunks using regex + 
                             capitalisation heuristics (fast, no LLM call)
      3. Graph traversal  → expand outward from those entities in Neo4j
      4. LLM answer       → Gemini with both chunk + graph context
    """

    # ── Step 1: Vector retrieval ──────────────────────────────────────────────
    retrieved = vector_store.query(
        question=request.question,
        document_id=request.document_id,
        n_results=6,
    )
    chunk_texts = [r["text"] for r in retrieved]

    if not chunk_texts:
        return QueryResponse(
            answer="I couldn't find relevant information in the uploaded documents.",
            reasoning_path=[],
            source_chunks=[],
        )

    # ── Step 2: Entity extraction from retrieved chunks ───────────────────────
    # Heuristic: capitalised words/phrases are likely entities.
    # This avoids an extra LLM call for entity detection.
    combined_text = " ".join(chunk_texts)
    raw_entities = _extract_capitalized_phrases(combined_text)
    entity_ids = [_make_id(e) for e in raw_entities[:15]]  # cap to avoid huge queries

    # ── Step 3: Graph context retrieval ───────────────────────────────────────
    graph_context = ""
    reasoning_path: list[str] = []

    if entity_ids:
        graph_context, reasoning_path = await neo4j.get_graph_context_for_query(
            entity_ids=entity_ids,
            max_hops=request.max_hops,
        )

    # ── Step 4: LLM answer generation ────────────────────────────────────────
    llm_result = await gemini.answer_with_graph_context(
        question=request.question,
        vector_chunks=chunk_texts,
        graph_context=graph_context or "No graph relationships found.",
        reasoning_path=reasoning_path,
    )

    return QueryResponse(
        answer=llm_result["answer"],
        reasoning_path=reasoning_path,
        source_chunks=chunk_texts,
        confidence=llm_result.get("confidence"),
    )


# ── Helper ────────────────────────────────────────────────────────────────────

def _extract_capitalized_phrases(text: str, max_length: int = 40) -> list[str]:
    """
    Extracts runs of capitalised words as candidate entity names.
    E.g. "The Federal Reserve raised interest rates" → ["Federal Reserve"]

    Not perfect, but fast and good enough as a first-pass entity detector
    before the graph lookup.
    """
    # Match one or more Title-Case or ALL-CAPS words
    pattern = r"\b(?:[A-Z][a-z]{1,}(?:\s+[A-Z][a-z]{1,})*|[A-Z]{2,})\b"
    matches = re.findall(pattern, text)

    # Deduplicate, filter noise
    seen: set[str] = set()
    results: list[str] = []
    for m in matches:
        if m not in seen and len(m) > 2 and m.lower() not in {"the", "and", "for", "but"}:
            seen.add(m)
            results.append(m[:max_length])

    return results