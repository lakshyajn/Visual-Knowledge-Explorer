"""
entity_disambiguator.py
───────────────────────
Ensures that surface-form variants of the same concept map to a single
canonical node in the graph.

Example problem:  "LLM", "Large Language Model", "large language models"
                  → should all become one node: "Large Language Model"

Strategy (three-pass pipeline):
  1. String normalisation  — lowercase, strip punctuation, sort tokens
  2. Fuzzy matching        — rapidfuzz token_sort_ratio >= threshold
  3. Embedding similarity  — cosine similarity on Gemini embeddings
                             (catches abbreviations that fuzzy misses)

The canonical form chosen is the longest / most common variant, which
tends to be the most descriptive for display in the graph.
"""

import logging
from dataclasses import dataclass, field

import numpy as np
from rapidfuzz import fuzz

from app.services.gemini_service import GeminiService
from app.config import get_settings

logger = logging.getLogger(__name__)


@dataclass
class EntityCluster:
    canonical: str              # The name shown on the graph node
    variants: set[str] = field(default_factory=set)
    mention_count: int = 1


class EntityDisambiguator:
    def __init__(self, gemini_service: GeminiService):
        self.gemini = gemini_service
        self.threshold = get_settings().similarity_threshold
        # embedding cache to avoid re-computing for the same string
        self._embed_cache: dict[str, list[float]] = {}

    # ── Public interface ──────────────────────────────────────────────────────

    def disambiguate(self, entities: list[str]) -> dict[str, str]:
        """
        Takes a raw list of entity strings (may have duplicates / variants)
        and returns a mapping:
            {raw_entity: canonical_name}

        Example:
            input:  ["LLM", "Large Language Model", "GPT-4", "gpt 4"]
            output: {"LLM": "Large Language Model",
                     "Large Language Model": "Large Language Model",
                     "GPT-4": "GPT-4",
                     "gpt 4": "GPT-4"}
        """
        # Deduplicate input list while preserving order
        seen = set()
        unique = [e for e in entities if not (e in seen or seen.add(e))]

        clusters: list[EntityCluster] = []

        for entity in unique:
            matched_cluster = self._find_matching_cluster(entity, clusters)
            if matched_cluster:
                matched_cluster.variants.add(entity)
                matched_cluster.mention_count += 1
                # Promote to canonical if this variant is longer
                if len(entity) > len(matched_cluster.canonical):
                    matched_cluster.canonical = entity
            else:
                clusters.append(EntityCluster(canonical=entity, variants={entity}))

        # Build lookup map
        mapping: dict[str, str] = {}
        for cluster in clusters:
            for variant in cluster.variants:
                mapping[variant] = cluster.canonical

        logger.info(
            "Disambiguated %d entities → %d canonical nodes",
            len(unique),
            len(clusters),
        )
        return mapping

    def get_canonical_counts(self, entities: list[str]) -> dict[str, int]:
        """Returns {canonical_name: mention_count} after disambiguation."""
        mapping = self.disambiguate(entities)
        counts: dict[str, int] = {}
        for raw in entities:
            canonical = mapping.get(raw, raw)
            counts[canonical] = counts.get(canonical, 0) + 1
        return counts

    # ── Cluster matching ──────────────────────────────────────────────────────

    def _find_matching_cluster(
        self, entity: str, clusters: list[EntityCluster]
    ) -> EntityCluster | None:
        """
        Tests entity against all existing cluster canonicals.
        Returns the first cluster that passes any matching threshold.
        """
        for cluster in clusters:
            if self._is_match(entity, cluster.canonical):
                return cluster
        return None

    def _is_match(self, a: str, b: str) -> bool:
        """
        Three-level check.  Returns True if any level considers them a match.
        Order: cheap → expensive.
        """
        # Level 1: exact match after normalisation (free)
        if self._normalise(a) == self._normalise(b):
            return True

        # Level 2: fuzzy string match (fast, O(n) string ops)
        fuzzy_score = fuzz.token_sort_ratio(a.lower(), b.lower()) / 100.0
        if fuzzy_score >= self.threshold:
            return True

        # Level 3: embedding cosine similarity (network call, only if needed)
        # Skip if either string is very short — embeddings aren't reliable there
        if len(a) > 4 and len(b) > 4:
            sim = self._embedding_similarity(a, b)
            if sim >= self.threshold:
                return True

        return False

    # ── Embedding similarity ──────────────────────────────────────────────────

    def _embedding_similarity(self, a: str, b: str) -> float:
        """Cosine similarity between Gemini embeddings of two strings."""
        try:
            vec_a = self._get_embedding(a)
            vec_b = self._get_embedding(b)
            return float(self._cosine(vec_a, vec_b))
        except Exception as e:
            logger.warning("Embedding similarity failed for (%s, %s): %s", a, b, e)
            return 0.0

    def _get_embedding(self, text: str) -> np.ndarray:
        if text not in self._embed_cache:
            self._embed_cache[text] = self.gemini.get_embedding(text)
        return np.array(self._embed_cache[text])

    # ── Utilities ─────────────────────────────────────────────────────────────

    @staticmethod
    def _normalise(text: str) -> str:
        """Lowercase, remove punctuation, sort tokens for canonical comparison."""
        import re
        text = text.lower()
        text = re.sub(r"[^\w\s]", "", text)
        return " ".join(sorted(text.split()))

    @staticmethod
    def _cosine(a: np.ndarray, b: np.ndarray) -> float:
        denom = np.linalg.norm(a) * np.linalg.norm(b)
        if denom == 0:
            return 0.0
        return float(np.dot(a, b) / denom)