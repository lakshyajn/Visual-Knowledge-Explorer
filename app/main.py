import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.services.neo4j_service import Neo4jService
from app.api import documents, graph, query, auth

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    FastAPI lifespan handler — runs setup on startup, teardown on shutdown.
    """
    # ── Startup ───────────────────────────────────────────────────────────────
    logger.info("Starting Visual Knowledge Explorer backend...")

    neo4j = Neo4jService()
    connected = await neo4j.verify_connection()
    if not connected:
        logger.error("Could not connect to Neo4j. Check your Docker container and .env settings.")
    else:
        await neo4j.create_constraints()
        logger.info("Neo4j connected and constraints verified.")

    yield  # Server is running

    # ── Shutdown ──────────────────────────────────────────────────────────────
    await neo4j.close()
    logger.info("Neo4j connection closed.")

app = FastAPI(
    title="Visual Knowledge Explorer",
    description="Upload documents, explore knowledge graphs, ask questions.",
    version="0.1.0",
    lifespan=lifespan,
)

# ── CORS ──────────────────────────────────────────────────────────────────────
# For development: allow all localhost origins
# In production, restrict to specific domains
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost",
        "http://127.0.0.1",
        "http://localhost:3000",
        "http://localhost:5173",
        "http://localhost:5174",
        "http://localhost:5175",
        "http://localhost:5176",
        "http://localhost:5177",
        "http://localhost:5178",
        "http://localhost:8000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Routers ───────────────────────────────────────────────────────────────────
app.include_router(auth.router,      prefix="/api/v1", tags=["Auth"])
app.include_router(documents.router, prefix="/api/v1", tags=["Documents"])
app.include_router(graph.router,     prefix="/api/v1", tags=["Graph"])
app.include_router(query.router,     prefix="/api/v1", tags=["Query"])

@app.get("/health")
async def health_check():
    """Quick liveness probe."""
    return {"status": "ok", "version": app.version}