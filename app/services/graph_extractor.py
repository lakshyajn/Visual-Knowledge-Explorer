"""
graph_extractor.py
──────────────────
The core NLP pipeline: takes text chunks and produces a set of
nodes (entities) and edges (relationships) ready to load into Neo4j.

Two-stage extraction:
  Stage 1 — spaCy NER
    Fast, deterministic. Finds named entities: PERSON, ORG, GPE, etc.
    Also extracts noun chunks as candidate CONCEPT nodes.

  Stage 2 — Gemini triple extraction
    Sends each chunk to Gemini to extract (subject, relation, object).
    The LLM catches semantic relationships that spaCy's dependency
    parser would miss.

After both stages, the EntityDisambiguator merges variant forms.
"""

import asyncio
import logging
from dataclasses import dataclass, field

import spacy

from app.services.document_parser import TextChunk
from app.services.gemini_service import GeminiService
from app.services.entity_disambiguator import EntityDisambiguator

logger = logging.getLogger(__name__)

# spaCy model — using medium model for better accuracy
# Run once: python -m spacy download en_core_web_md
NLP_MODEL = "en_core_web_sm"


@dataclass
class ExtractedNode:
    name: str               # canonical name after disambiguation
    entity_type: str        # PERSON | ORG | GPE | CONCEPT | ...
    source_chunks: list[str] = field(default_factory=list)
    mention_count: int = 1


@dataclass
class ExtractedEdge:
    source: str             # canonical node name
    target: str             # canonical node name
    relation: str
    weight: float = 1.0


@dataclass
class ExtractionResult:
    nodes: dict[str, ExtractedNode]     # canonical_name → node
    edges: list[ExtractedEdge]
    document_id: str


class GraphExtractor:
    def __init__(self, gemini_service: GeminiService):
        self.gemini = gemini_service
        self.disambiguator = EntityDisambiguator(gemini_service)

        try:
            self.nlp = spacy.load(NLP_MODEL)
            logger.info("Loaded spaCy model: %s", NLP_MODEL)
        except OSError:
            logger.warning(
                "spaCy model %s not found. Run: python -m spacy download %s",
                NLP_MODEL, NLP_MODEL,
            )
            # Fall back to small model
            self.nlp = spacy.load("en_core_web_sm")

    # ── Public interface ──────────────────────────────────────────────────────

    async def extract(self, chunks: list[TextChunk]) -> ExtractionResult:
        """
        Full pipeline: NER → Gemini triples → disambiguation → merge.
        Processes Gemini calls concurrently (one per chunk) for speed.
        """
        document_id = chunks[0].document_id if chunks else "unknown"

        # Stage 1: spaCy NER on all chunks (synchronous, fast)
        ner_entities: dict[str, list[str]] = {}   # raw_name → [chunk_texts]
        entity_types: dict[str, str] = {}

        for chunk in chunks:
            ner_result = self._extract_ner(chunk.text)
            for name, etype in ner_result:
                ner_entities.setdefault(name, []).append(chunk.text)
                entity_types[name] = etype

        # Stage 2: Gemini triple extraction (concurrent)
        all_triples: list[dict] = []
        triple_tasks = [self.gemini.extract_triples(chunk.text) for chunk in chunks]

        results = await asyncio.gather(*triple_tasks, return_exceptions=True)
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                logger.warning("Triple extraction failed for chunk %d: %s", i, result)
            else:
                all_triples.extend(result)

        # Collect all raw entity names for disambiguation
        all_raw_names: list[str] = list(ner_entities.keys())
        for triple in all_triples:
            all_raw_names.append(triple.get("subject", ""))
            all_raw_names.append(triple.get("object", ""))

        all_raw_names = [n for n in all_raw_names if n.strip()]

        # Stage 3: Entity disambiguation
        canonical_map = self.disambiguator.disambiguate(all_raw_names)

        # Stage 4: Build final nodes
        nodes: dict[str, ExtractedNode] = {}

        # From NER
        for raw_name, chunk_texts in ner_entities.items():
            canonical = canonical_map.get(raw_name, raw_name)
            if canonical not in nodes:
                nodes[canonical] = ExtractedNode(
                    name=canonical,
                    entity_type=entity_types.get(raw_name, "CONCEPT"),
                    source_chunks=chunk_texts,
                )
            else:
                nodes[canonical].source_chunks.extend(chunk_texts)
                nodes[canonical].mention_count += 1

        # Stage 5: Build edges from triples (after canonicalisation)
        edge_counts: dict[tuple, int] = {}

        for triple in all_triples:
            subj = triple.get("subject", "").strip()
            rel = triple.get("relation", "").strip()
            obj = triple.get("object", "").strip()

            if not (subj and rel and obj):
                continue

            canon_subj = canonical_map.get(subj, subj)
            canon_obj = canonical_map.get(obj, obj)

            # Add nodes for entities found only in triples (missed by NER)
            for name in (canon_subj, canon_obj):
                if name and name not in nodes:
                    nodes[name] = ExtractedNode(
                        name=name,
                        entity_type="CONCEPT",
                    )

            key = (canon_subj, canon_obj, rel)
            edge_counts[key] = edge_counts.get(key, 0) + 1

        edges = [
            ExtractedEdge(
                source=subj,
                target=obj,
                relation=rel,
                weight=float(count),
            )
            for (subj, obj, rel), count in edge_counts.items()
            if subj != obj  # skip self-loops
        ]

        logger.info(
            "Extracted %d nodes, %d edges from document %s",
            len(nodes), len(edges), document_id,
        )
        return ExtractionResult(nodes=nodes, edges=edges, document_id=document_id)

    # ── spaCy NER ─────────────────────────────────────────────────────────────

    def _extract_ner(self, text: str) -> list[tuple[str, str]]:
        """
        Runs spaCy NER + noun chunk extraction.
        Returns list of (entity_text, entity_type).

        We include noun chunks as CONCEPT nodes alongside named entities —
        this captures abstract concepts like "monetary policy" that NER misses.
        """
        # spaCy has a 1M char limit; slice if needed
        doc = self.nlp(text[:900000])

        results: list[tuple[str, str]] = []

        # Named entities (PERSON, ORG, GPE, DATE, etc.)
        for ent in doc.ents:
            # Filter out noise: very short or very long spans, pure numbers
            if 2 < len(ent.text) < 80 and not ent.text.isnumeric():
                results.append((ent.text.strip(), ent.label_))

        # Noun chunks as CONCEPT nodes (exclude simple pronouns)
        for chunk in doc.noun_chunks:
            text_clean = chunk.text.strip()
            if (
                3 < len(text_clean) < 60
                and chunk.root.pos_ != "PRON"
                and not text_clean.isnumeric()
            ):
                results.append((text_clean, "CONCEPT"))

        return results