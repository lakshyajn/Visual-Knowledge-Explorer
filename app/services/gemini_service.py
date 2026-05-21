import json
import logging
import re

from google import genai
from google.genai import types
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
)

from app.config import get_settings

logger = logging.getLogger(__name__)


class GeminiService:
    def __init__(self):
        settings = get_settings()
        # New SDK Initialization
        self.client = genai.Client(api_key=settings.gemini_api_key)
        self.model_name = "gemini-2.5-flash"
        self.embed_model = "gemini-embedding-2"

    # ── Relationship / triple extraction ─────────────────────────────────────

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type(Exception),
    )
    async def extract_triples(self, text: str) -> list[dict]:
        prompt = f"""You are a knowledge graph extraction engine.
Extract all meaningful relationships from the text below as triples.

Rules:
- Each triple must have: subject, relation, object
- Use SHORT noun phrases for subject/object (2-4 words max)
- Use active verb phrases for relation (e.g. "impacts", "is part of", "caused by")
- Extract 5-15 triples per passage — prefer quality over quantity
- Ignore trivial relationships (e.g. "text mentions word")
- Return ONLY a JSON array, no explanation, no markdown fences

Text:
\"\"\"
{text}
\"\"\"

JSON array of triples:"""

        # New async call with strict JSON mode
        response = await self.client.aio.models.generate_content(
            model=self.model_name,
            contents=prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json")
        )
        return self._parse_json_response(response.text, expected_type=list)

    # ── Node summary generation ───────────────────────────────────────────────

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type(Exception),
    )
    async def generate_node_summary(
        self, entity_name: str, context_chunks: list[str]
    ) -> str:
        context = "\n\n---\n\n".join(context_chunks[:5]) 

        prompt = f"""You are summarising a concept from a document for a knowledge graph.

Concept: "{entity_name}"

Relevant passages from the document:
\"\"\"
{context}
\"\"\"

Write a 2-3 sentence summary of "{entity_name}" based ONLY on the passages above.
Be factual, concise, and avoid adding outside knowledge.
Return ONLY the summary text, no labels or preamble."""

        response = await self.client.aio.models.generate_content(
            model=self.model_name,
            contents=prompt
        )
        return response.text.strip()

    # ── Graph-aware RAG answer generation ────────────────────────────────────

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type(Exception),
    )
    async def answer_with_graph_context(
        self,
        question: str,
        vector_chunks: list[str],
        graph_context: str,
        reasoning_path: list[str],
    ) -> dict:
        prompt = f"""You are a helpful AI assistant answering questions from a document.
You have been given two types of context:

1. RELEVANT PASSAGES:
{chr(10).join(f"- {c}" for c in vector_chunks)}

2. GRAPH CONTEXT:
{graph_context}

Reasoning path through the knowledge graph: {" → ".join(reasoning_path)}

Question: {question}

Instructions:
- Answer based ONLY on the provided context
- If the context is insufficient, say so honestly
- Be concise (3-5 sentences unless detail is required)
- Return ONLY a JSON object with keys "answer" (string) and "confidence" (float 0-1)

JSON response:"""

        response = await self.client.aio.models.generate_content(
            model=self.model_name,
            contents=prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json")
        )
        result = self._parse_json_response(response.text, expected_type=dict)

        return {
            "answer": result.get("answer", response.text.strip()),
            "confidence": float(result.get("confidence", 0.7)),
        }

    # ── Embeddings ────────────────────────────────────────────────────────────

    def get_embedding(self, text: str, purpose: str = "document") -> list[float]:
        if purpose == "query":
            prepared_text = f"task: search result | query: {text}"
        else:
            prepared_text = f"title: none | text: {text}"

        result = self.client.models.embed_content(
            model=self.embed_model,
            contents=prepared_text,
            config=types.EmbedContentConfig(output_dimensionality=768),
        )
        return result.embeddings[0].values

    # ── Helpers ───────────────────────────────────────────────────────────────

    @staticmethod
    def _parse_json_response(text: str, expected_type: type) -> list | dict:
        cleaned = re.sub(r"```(?:json)?\s*", "", text).strip().rstrip("`").strip()
        try:
            parsed = json.loads(cleaned)
            if isinstance(parsed, expected_type):
                return parsed
        except json.JSONDecodeError:
            logger.warning("Failed to parse Gemini JSON response: %s", text[:200])
        return [] if expected_type is list else {}