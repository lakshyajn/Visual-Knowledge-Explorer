"""
neo4j_service.py
────────────────
All interactions with the Neo4j graph database.

Graph schema:
  (:Entity {id, label, entity_type, summary, mention_count})
  (:Document {id, filename, created_at})
  (:Entity)-[:RELATION {type, weight}]->(:Entity)
  (:Entity)-[:MENTIONED_IN {chunk_text}]->(:Document)

Design notes:
- Node IDs are lowercase canonical names (spaces → underscores).
  This makes Cypher queries readable.
- All write operations use MERGE to be idempotent — safe to reprocess
  the same document without creating duplicates.
- Graph-aware RAG uses Neo4j's variable-length path queries to
  fetch neighborhood context in a single round-trip.
"""

import logging
from datetime import datetime, timezone

from neo4j import AsyncGraphDatabase, AsyncDriver
from neo4j.exceptions import ServiceUnavailable

from app.config import get_settings
from app.services.graph_extractor import ExtractionResult, ExtractedNode, ExtractedEdge
from app.models.schemas import NodeData, EdgeData

logger = logging.getLogger(__name__)


def _make_id(name: str) -> str:
    """Canonical node ID: lowercase, spaces to underscores."""
    return name.lower().strip().replace(" ", "_").replace("-", "_")[:100]


class Neo4jService:
    def __init__(self):
        settings = get_settings()
        self._driver: AsyncDriver = AsyncGraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_username, settings.neo4j_password),
        )

    async def verify_connection(self) -> bool:
        try:
            await self._driver.verify_connectivity()
            return True
        except ServiceUnavailable as e:
            logger.error("Neo4j connection failed: %s", e)
            return False

    async def close(self):
        await self._driver.close()

    # ── Schema setup ──────────────────────────────────────────────────────────

    async def create_constraints(self):
        """Create uniqueness constraints on startup. Safe to call repeatedly."""
        async with self._driver.session() as session:
            await session.run(
                "CREATE CONSTRAINT entity_id IF NOT EXISTS "
                "FOR (e:Entity) REQUIRE e.id IS UNIQUE"
            )
            await session.run(
                "CREATE CONSTRAINT document_id IF NOT EXISTS "
                "FOR (d:Document) REQUIRE d.id IS UNIQUE"
            )
            await session.run(
                "CREATE CONSTRAINT user_email IF NOT EXISTS "
                "FOR (u:User) REQUIRE u.email IS UNIQUE"
            )
            await session.run(
                "CREATE CONSTRAINT user_id IF NOT EXISTS "
                "FOR (u:User) REQUIRE u.id IS UNIQUE"
            )

    # ── User management ───────────────────────────────────────────────────────

    async def create_user(self, user_id: str, email: str, username: str, password_hash: str):
        async with self._driver.session() as session:
            await session.run(
                """
                CREATE (u:User {
                    id: $id,
                    email: $email,
                    username: $username,
                    password_hash: $password_hash,
                    created_at: $created_at
                })
                """,
                id=user_id,
                email=email,
                username=username,
                password_hash=password_hash,
                created_at=datetime.now(timezone.utc).isoformat(),
            )

    async def get_user_by_email(self, email: str) -> dict | None:
        async with self._driver.session() as session:
            result = await session.run(
                "MATCH (u:User {email: $email}) RETURN u",
                email=email,
            )
            record = await result.single()
            if not record:
                return None
            u = record["u"]
            return dict(u)

    # ── Document node ─────────────────────────────────────────────────────────

    async def upsert_document(self, document_id: str, filename: str, user_id: str = None):
        async with self._driver.session() as session:
            await session.run(
                """
                MERGE (d:Document {id: $id})
                ON CREATE SET d.filename = $filename,
                              d.created_at = $created_at,
                              d.status = 'processing'
                ON MATCH  SET d.filename = $filename
                """,
                id=document_id,
                filename=filename,
                created_at=datetime.now(timezone.utc).isoformat(),
            )
            # Link document to user
            if user_id:
                await session.run(
                    """
                    MATCH (d:Document {id: $doc_id})
                    MATCH (u:User {id: $user_id})
                    MERGE (d)-[:OWNED_BY]->(u)
                    """,
                    doc_id=document_id,
                    user_id=user_id,
                )

    async def mark_document_ready(self, document_id: str):
        async with self._driver.session() as session:
            await session.run(
                "MATCH (d:Document {id: $id}) SET d.status = 'ready'",
                id=document_id,
            )

    async def mark_document_failed(self, document_id: str, error: str):
        """Mark a document as failed with an error message."""
        async with self._driver.session() as session:
            await session.run(
                "MATCH (d:Document {id: $id}) SET d.status = 'failed', d.error = $error",
                id=document_id,
                error=error,
            )

    # ── Entity / relationship loading ─────────────────────────────────────────

    async def load_extraction_result(self, result: ExtractionResult):
        """
        Bulk-loads nodes and edges from an extraction run into Neo4j.
        Uses MERGE everywhere so re-processing is safe (idempotent).
        """
        async with self._driver.session() as session:
            # Load nodes
            await session.execute_write(
                self._write_nodes,
                result.nodes,
                result.document_id,
            )
            # Load edges
            await session.execute_write(
                self._write_edges,
                result.edges,
            )

    @staticmethod
    async def _write_nodes(tx, nodes: dict[str, ExtractedNode], document_id: str):
        for node in nodes.values():
            node_id = _make_id(node.name)
            await tx.run(
                """
                MERGE (e:Entity {id: $id})
                ON CREATE SET e.label        = $label,
                              e.entity_type  = $entity_type,
                              e.mention_count = $mention_count,
                              e.document_ids = [$doc_id]
                ON MATCH  SET e.mention_count = e.mention_count + $mention_count,
                              e.document_ids = CASE
                                WHEN NOT $doc_id IN e.document_ids
                                THEN e.document_ids + [$doc_id]
                                ELSE e.document_ids
                              END
                WITH e
                MATCH (d:Document {id: $doc_id})
                MERGE (e)-[:MENTIONED_IN]->(d)
                """,
                id=node_id,
                label=node.name,
                entity_type=node.entity_type,
                mention_count=node.mention_count,
                doc_id=document_id,
            )

    @staticmethod
    async def _write_edges(tx, edges: list[ExtractedEdge]):
        for edge in edges:
            src_id = _make_id(edge.source)
            tgt_id = _make_id(edge.target)
            await tx.run(
                """
                MATCH (src:Entity {id: $src_id})
                MATCH (tgt:Entity {id: $tgt_id})
                MERGE (src)-[r:RELATION {type: $rel_type}]->(tgt)
                ON CREATE SET r.weight = $weight
                ON MATCH  SET r.weight = r.weight + $weight
                """,
                src_id=src_id,
                tgt_id=tgt_id,
                rel_type=edge.relation,
                weight=edge.weight,
            )

    # ── Node summary update ───────────────────────────────────────────────────

    async def update_node_summary(self, node_name: str, summary: str):
        async with self._driver.session() as session:
            await session.run(
                "MATCH (e:Entity {id: $id}) SET e.summary = $summary",
                id=_make_id(node_name),
                summary=summary,
            )

    # ── Graph queries ─────────────────────────────────────────────────────────

    async def get_graph(self, document_id: str | None = None, user_id: str | None = None) -> tuple[list[NodeData], list[EdgeData]]:
        """
        Returns all nodes and edges, optionally filtered to one document.
        If user_id is provided, only returns data owned by that user.
        Used to render the initial graph view.
        """
        async with self._driver.session() as session:
            if document_id:
                result = await session.run(
                    """
                    MATCH (e:Entity)-[:MENTIONED_IN]->(d:Document {id: $doc_id})
                    OPTIONAL MATCH (e)-[r:RELATION]->(e2:Entity)-[:MENTIONED_IN]->(d)
                    RETURN e, collect(DISTINCT {rel: r, target: e2}) AS edges
                    """,
                    doc_id=document_id,
                )
            elif user_id:
                result = await session.run(
                    """
                    MATCH (d:Document)-[:OWNED_BY]->(:User {id: $user_id})
                    MATCH (e:Entity)-[:MENTIONED_IN]->(d)
                    OPTIONAL MATCH (e)-[r:RELATION]->(e2:Entity)-[:MENTIONED_IN]->(d)
                    RETURN e, collect(DISTINCT {rel: r, target: e2}) AS edges
                    """,
                    user_id=user_id,
                )
            else:
                result = await session.run(
                    """
                    MATCH (e:Entity)
                    OPTIONAL MATCH (e)-[r:RELATION]->(e2:Entity)
                    RETURN e, collect(DISTINCT {rel: r, target: e2}) AS edges
                    """
                )

            nodes_map: dict[str, NodeData] = {}
            edges: list[EdgeData] = []
            edge_seen: set[tuple] = set()

            async for record in result:
                e = record["e"]
                node_id = e["id"]
                if node_id not in nodes_map:
                    nodes_map[node_id] = NodeData(
                        id=node_id,
                        label=e.get("label", node_id),
                        entity_type=e.get("entity_type", "CONCEPT"),
                        summary=e.get("summary"),
                        document_ids=list(e.get("document_ids", [])),
                        mention_count=e.get("mention_count", 1),
                    )

                for edge_data in record["edges"]:
                    rel = edge_data.get("rel")
                    target = edge_data.get("target")
                    if rel and target:
                        key = (node_id, target["id"], rel["type"])
                        if key not in edge_seen:
                            edge_seen.add(key)
                            edges.append(EdgeData(
                                source=node_id,
                                target=target["id"],
                                relation=rel["type"],
                                weight=rel.get("weight", 1.0),
                            ))

        return list(nodes_map.values()), edges

    async def get_node_with_neighbors(
        self, node_id: str, max_hops: int = 2
    ) -> tuple[NodeData | None, list[NodeData], list[EdgeData]]:
        """
        Returns a node and its neighborhood (up to max_hops away).
        Powers the "click on a node" detail view.
        """
        async with self._driver.session() as session:
            result = await session.run(
                f"""
                MATCH path = (center:Entity {{id: $id}})-[*1..{max_hops}]-(neighbor:Entity)
                WITH center, nodes(path) AS path_nodes, relationships(path) AS rels
                RETURN center,
                       collect(DISTINCT neighbor) AS neighbors,
                       collect(DISTINCT rels) AS all_rels
                """,
                id=node_id,
            )
            record = await result.single()
            if not record:
                return None, [], []

            center = record["center"]
            center_node = NodeData(
                id=center["id"],
                label=center.get("label", center["id"]),
                entity_type=center.get("entity_type", "CONCEPT"),
                summary=center.get("summary"),
                document_ids=list(center.get("document_ids", [])),
                mention_count=center.get("mention_count", 1),
            )

            neighbor_nodes = [
                NodeData(
                    id=n["id"],
                    label=n.get("label", n["id"]),
                    entity_type=n.get("entity_type", "CONCEPT"),
                    summary=n.get("summary"),
                    document_ids=list(n.get("document_ids", [])),
                    mention_count=n.get("mention_count", 1),
                )
                for n in record["neighbors"]
                if n
            ]

            edge_list: list[EdgeData] = []
            seen_edges: set[tuple] = set()
            for rels in record["all_rels"]:
                for r in rels:
                    if r:
                        key = (r.start_node.get("id", ""), r.end_node.get("id", ""), r["type"])
                        if key not in seen_edges:
                            seen_edges.add(key)
                            edge_list.append(EdgeData(
                                source=r.start_node.get("id", ""),
                                target=r.end_node.get("id", ""),
                                relation=r["type"],
                                weight=r.get("weight", 1.0),
                            ))

            return center_node, neighbor_nodes, edge_list

    async def get_graph_context_for_query(
        self, entity_ids: list[str], max_hops: int = 2
    ) -> tuple[str, list[str]]:
        """
        Given a list of entities relevant to a query, builds a natural-language
        description of their graph neighborhood.

        Returns: (context_string, reasoning_path_ids)
        Used by the RAG query endpoint to augment the LLM prompt.
        """
        async with self._driver.session() as session:
            result = await session.run(
                f"""
                UNWIND $ids AS eid
                MATCH (e:Entity {{id: eid}})
                OPTIONAL MATCH (e)-[r:RELATION*1..{max_hops}]-(neighbor:Entity)
                RETURN e.label AS entity,
                       neighbor.label AS neighbor_label,
                       [rel IN r | rel.type] AS rel_chain
                """,
                ids=entity_ids,
            )

            lines: list[str] = []
            path_ids: list[str] = list(entity_ids)

            async for record in result:
                entity = record["entity"]
                neighbor = record["neighbor_label"]
                chain = record["rel_chain"] or []

                if entity and neighbor and chain:
                    relation_str = " → ".join(chain)
                    lines.append(f"{entity} —[{relation_str}]→ {neighbor}")
                    path_ids.append(_make_id(neighbor))

            return "\n".join(lines), list(dict.fromkeys(path_ids))  # deduplicate

    # ── Stats ─────────────────────────────────────────────────────────────────

    async def get_document_stats(self, document_id: str) -> dict:
        async with self._driver.session() as session:
            node_result = await session.run(
                """
                MATCH (e:Entity)-[:MENTIONED_IN]->(d:Document {id: $id})
                RETURN count(e) AS node_count
                """,
                id=document_id,
            )
            node_record = await node_result.single()

            edge_result = await session.run(
                """
                MATCH (e1:Entity)-[:MENTIONED_IN]->(d:Document {id: $id})
                MATCH (e1)-[r:RELATION]->(e2:Entity)-[:MENTIONED_IN]->(d)
                RETURN count(r) AS edge_count
                """,
                id=document_id,
            )
            edge_record = await edge_result.single()

            return {
                "node_count": node_record["node_count"] if node_record else 0,
                "edge_count": edge_record["edge_count"] if edge_record else 0,
            }