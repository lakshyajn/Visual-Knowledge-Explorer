"""
api/graph.py
────────────
Endpoints:
  GET /graph                        — full graph (all docs or filtered by doc)
  GET /graph/node/{node_id}         — node detail + neighbors (on-click)
  GET /graph/search?q=...           — find nodes matching a search term
"""

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Depends

from app.models.schemas import GraphResponse, NodeDetailResponse
from app.services.neo4j_service import Neo4jService
from app.services.vector_store import VectorStore
from app.services.auth_utils import get_current_user
from app.dependencies import get_neo4j_service, get_vector_store

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/graph", tags=["graph"])


# ── Full graph ────────────────────────────────────────────────────────────────

@router.get("", response_model=GraphResponse)
async def get_graph(
    document_id: Optional[str] = Query(None, description="Filter to a single document"),
    neo4j: Neo4jService = Depends(get_neo4j_service),
    current_user: dict = Depends(get_current_user),
):
    """
    Returns the full node-edge list for the graph visualisation.
    Scoped to the current user's documents.
    """
    user_id = current_user["user_id"]
    nodes, edges = await neo4j.get_graph(document_id=document_id, user_id=user_id)

    if not nodes:
        return GraphResponse(nodes=[], edges=[], document_id=document_id)

    return GraphResponse(nodes=nodes, edges=edges, document_id=document_id)


# ── Node detail (on-click) ────────────────────────────────────────────────────

@router.get("/node/{node_id}", response_model=NodeDetailResponse)
async def get_node_detail(
    node_id: str,
    max_hops: int = Query(2, ge=1, le=3, description="Neighborhood traversal depth"),
    neo4j: Neo4jService = Depends(get_neo4j_service),
    vector_store: VectorStore = Depends(get_vector_store),
    current_user: dict = Depends(get_current_user),
):
    """
    Returns full detail for a single node including:
    - AI-generated summary
    - Neighbor nodes and connecting edges
    - Raw text chunks that mention this node
    """
    node, neighbors, edges = await neo4j.get_node_with_neighbors(
        node_id=node_id,
        max_hops=max_hops,
    )

    if not node:
        raise HTTPException(status_code=404, detail=f"Node '{node_id}' not found.")

    # Retrieve source text chunks for context panel
    source_chunks = vector_store.get_chunks_for_entity(
        entity_name=node.label,
        n_results=5,
    )

    return NodeDetailResponse(
        node=node,
        neighbors=neighbors,
        edges=edges,
        source_chunks=source_chunks,
    )


# ── Search ────────────────────────────────────────────────────────────────────

@router.get("/search")
async def search_nodes(
    q: str = Query(..., min_length=2, description="Search term"),
    limit: int = Query(10, ge=1, le=50),
    neo4j: Neo4jService = Depends(get_neo4j_service),
    current_user: dict = Depends(get_current_user),
):
    """
    Full-text search across node labels, scoped to current user.
    """
    user_id = current_user["user_id"]
    async with neo4j._driver.session() as session:
        result = await session.run(
            """
            MATCH (e:Entity)-[:MENTIONED_IN]->(d:Document)-[:OWNED_BY]->(:User {id: $user_id})
            WHERE toLower(e.label) CONTAINS toLower($query)
            RETURN DISTINCT e
            ORDER BY e.mention_count DESC
            LIMIT $limit
            """,
            query=q,
            limit=limit,
            user_id=user_id,
        )
        nodes = []
        async for record in result:
            e = record["e"]
            nodes.append({
                "id": e["id"],
                "label": e.get("label", e["id"]),
                "entity_type": e.get("entity_type", "CONCEPT"),
                "mention_count": e.get("mention_count", 1),
                "summary": e.get("summary"),
            })

    return {"results": nodes, "count": len(nodes)}