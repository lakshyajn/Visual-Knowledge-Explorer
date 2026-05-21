"""
api/documents.py
────────────────
Endpoints:
  POST /documents/upload     — upload a file, kick off background processing
  GET  /documents/{id}/status — poll processing status
  GET  /documents/           — list all uploaded documents
  DELETE /documents/{id}     — remove a document and its graph data
"""

import uuid
import shutil
import logging
from pathlib import Path

from fastapi import APIRouter, UploadFile, File, HTTPException, BackgroundTasks, Depends

from app.config import get_settings
from app.models.schemas import DocumentUploadResponse, DocumentStatus
from app.services.graph_extractor import GraphExtractor
from app.services.document_parser import DocumentParser
from app.services.gemini_service import GeminiService
from app.services.neo4j_service import Neo4jService
from app.services.vector_store import VectorStore
from app.services.auth_utils import get_current_user
from app.dependencies import get_neo4j_service, get_vector_store, get_gemini_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/documents", tags=["documents"])

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md", ".pptx", ".png", ".jpg", ".jpeg"}


# ── Upload endpoint ───────────────────────────────────────────────────────────

@router.post("/upload", response_model=DocumentUploadResponse)
async def upload_document(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    neo4j: Neo4jService = Depends(get_neo4j_service),
    vector_store: VectorStore = Depends(get_vector_store),
    gemini: GeminiService = Depends(get_gemini_service),
    current_user: dict = Depends(get_current_user),
):
    """
    1. Saves the file to disk
    2. Parses it into chunks (synchronously — fast)
    3. Kicks off background graph extraction (slow — Gemini calls)
    4. Returns immediately so the client can poll /status
    """
    # Validate file type
    suffix = Path(file.filename).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{suffix}'. Allowed: {ALLOWED_EXTENSIONS}",
        )

    settings = get_settings()
    upload_dir = Path(settings.upload_dir)
    upload_dir.mkdir(parents=True, exist_ok=True)

    # Assign document ID and save file
    document_id = str(uuid.uuid4())
    save_path = upload_dir / f"{document_id}{suffix}"

    with save_path.open("wb") as f:
        shutil.copyfileobj(file.file, f)

    # Parse into chunks immediately (fast, no network calls)
    parser = DocumentParser(
        chunk_size=settings.chunk_size,
        chunk_overlap=settings.chunk_overlap,
    )
    chunks = parser.parse(save_path, document_id)

    if not chunks:
        raise HTTPException(status_code=422, detail="Could not extract text from file.")

    # Register document in Neo4j + add chunks to vector store
    user_id = current_user["user_id"]
    await neo4j.upsert_document(document_id, file.filename, user_id=user_id)
    vector_store.add_chunks(chunks)

    # Heavy lifting happens in the background
    background_tasks.add_task(
        _process_document_background,
        document_id=document_id,
        chunks=chunks,
    )

    return DocumentUploadResponse(
        document_id=document_id,
        filename=file.filename,
        chunk_count=len(chunks),
        message="Document uploaded. Graph extraction running in background.",
    )


# ── Background processing task ────────────────────────────────────────────────

async def _process_document_background(
    document_id: str,
    chunks,
):
    """
    Full pipeline run in the background after upload:
      1. Extract entities + relationships
      2. Load into Neo4j
      3. Generate AI summaries for top nodes
      4. Mark document as ready
    """
    neo4j = None
    try:
        logger.info("Starting background processing for document %s", document_id)
        logger.info("Total chunks to process: %d", len(chunks))

        settings = get_settings()
        neo4j = Neo4jService()
        gemini = GeminiService()
        vector_store = VectorStore(
            gemini_service=gemini,
            persist_dir=settings.chroma_persist_dir,
        )

        extractor = GraphExtractor(gemini_service=gemini)
        logger.info("GraphExtractor created, starting extraction...")
        result = await extractor.extract(chunks)
        logger.info("Graph extraction complete. Nodes: %d, Edges: %d", len(result.nodes), len(result.edges))

        logger.info("Loading extraction result into Neo4j...")
        await neo4j.load_extraction_result(result)
        logger.info("Extraction result loaded successfully")

        # Generate summaries for the top 20 most-mentioned nodes
        top_nodes = sorted(
            result.nodes.values(),
            key=lambda n: n.mention_count,
            reverse=True,
        )[:20]
        
        logger.info("Generating summaries for top %d nodes", len(top_nodes))

        for i, node in enumerate(top_nodes):
            try:
                context_chunks = vector_store.get_chunks_for_entity(
                    node.name, document_id=document_id
                )
                if context_chunks:
                    summary = await gemini.generate_node_summary(node.name, context_chunks)
                    await neo4j.update_node_summary(node.name, summary)
                    logger.info("Summary generated for node %d/%d: %s", i+1, len(top_nodes), node.name)
            except Exception as e:
                logger.warning("Failed to generate summary for node %s: %s", node.name, e)

        await neo4j.mark_document_ready(document_id)
        logger.info("Background processing complete for document %s", document_id)

    except Exception as e:
        logger.exception("Background processing failed for document %s: %s", document_id, e)
        # Mark as failed in Neo4j so the frontend can display an error
        try:
            if neo4j is not None:
                await neo4j.mark_document_failed(document_id, str(e))
        except Exception as e2:
            logger.error("Failed to mark document as failed: %s", e2)
    finally:
        try:
            if neo4j is not None:
                await neo4j.close()
        except Exception:
            pass


# ── Status endpoint ───────────────────────────────────────────────────────────

@router.get("/{document_id}/status")
async def get_document_status(
    document_id: str,
    neo4j: Neo4jService = Depends(get_neo4j_service),
    current_user: dict = Depends(get_current_user),
):
    async with neo4j._driver.session() as session:
        result = await session.run(
            "MATCH (d:Document {id: $id}) RETURN d",
            id=document_id,
        )
        record = await result.single()

    if not record:
        raise HTTPException(status_code=404, detail="Document not found.")

    doc = record["d"]
    stats = await neo4j.get_document_stats(document_id)

    return {
        "document_id": document_id,
        "filename": doc.get("filename"),
        "status": doc.get("status", "processing"),
        "node_count": stats["node_count"],
        "edge_count": stats["edge_count"],
        "created_at": doc.get("created_at"),
        "error": doc.get("error"),
    }


# ── List all documents ────────────────────────────────────────────────────────

@router.get("/")
async def list_documents(
    neo4j: Neo4jService = Depends(get_neo4j_service),
    current_user: dict = Depends(get_current_user),
):
    user_id = current_user["user_id"]
    async with neo4j._driver.session() as session:
        result = await session.run(
            """
            MATCH (d:Document)-[:OWNED_BY]->(:User {id: $user_id})
            RETURN d ORDER BY d.created_at DESC
            """,
            user_id=user_id,
        )
        docs = []
        async for record in result:
            d = record["d"]
            docs.append({
                "document_id": d["id"],
                "filename": d.get("filename"),
                "status": d.get("status"),
                "created_at": d.get("created_at"),
            })
    return docs


# ── Delete document ───────────────────────────────────────────────────────────

@router.delete("/{document_id}")
async def delete_document(
    document_id: str,
    neo4j: Neo4jService = Depends(get_neo4j_service),
    vector_store: VectorStore = Depends(get_vector_store),
    current_user: dict = Depends(get_current_user),
):
    # Remove from vector store
    vector_store.delete_document_chunks(document_id)

    # Remove from Neo4j (detach to remove all relationships)
    async with neo4j._driver.session() as session:
        await session.run(
            """
            MATCH (e:Entity)-[:MENTIONED_IN]->(d:Document {id: $id})
            DETACH DELETE e
            WITH d DETACH DELETE d
            """,
            id=document_id,
        )

    return {"message": f"Document {document_id} deleted."}