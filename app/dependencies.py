"""
dependencies.py
───────────────
FastAPI dependency injection providers.
"""

from typing import AsyncGenerator
from fastapi import Depends

from app.config import get_settings, Settings
from app.services.gemini_service import GeminiService
from app.services.neo4j_service import Neo4jService
from app.services.vector_store import VectorStore


def get_gemini_service() -> GeminiService:
    """Provides a singleton-like instance of the Gemini API wrapper."""
    return GeminiService()

# Aliases used by API routes
get_gemini = get_gemini_service


async def get_neo4j_service() -> AsyncGenerator[Neo4jService, None]:
    """
    Provides the Neo4j service.
    Yields the service for the route to use, and cleanly closes the 
    driver connection when the request is finished.
    """
    service = Neo4jService()
    try:
        yield service
    finally:
        await service.close()

# Alias
get_neo4j = get_neo4j_service


def get_vector_store(
    settings: Settings = Depends(get_settings),
    gemini_service: GeminiService = Depends(get_gemini_service)
) -> VectorStore:
    """
    Provides the ChromaDB vector store.
    Injects the GeminiService (for embeddings) and reads the persist directory from settings.
    """
    return VectorStore(
        gemini_service=gemini_service,
        persist_dir=settings.chroma_persist_dir
    )