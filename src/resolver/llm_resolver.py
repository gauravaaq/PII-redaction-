"""
LLM Resolver for ambiguous entities.
Sends low-confidence items in batches to LLM endpoints for contextual disambiguation.
"""

import json
import re
from typing import Any
from src.core.models import PIIEntity, ResolvedPIIEntity
from src.config.settings import AppSettings
from src.utils.logging import get_logger

# Import standard client libraries safely
try:
    import openai
    HAS_OPENAI = True
except ImportError:
    HAS_OPENAI = False


class LLMResolver:
    """Orchestrates disambiguation calls targeting remote LLMs or local mocks."""

    def __init__(self, config: AppSettings) -> None:
        """Initializes the LLM resolver.

        Args:
            config: Read-only AppSettings configurations.
        """
        self._enabled = config.llm.enabled
        self._provider = config.llm.provider
        self._model = config.llm.model
        self._api_key = config.llm.api_key
        self._batch_size = config.llm.batch_size
        self._threshold = config.llm.threshold

    def resolve_ambiguous_entities(self, resolved: list[ResolvedPIIEntity]) -> list[ResolvedPIIEntity]:
        """Filters resolved list, batching low-confidence items to LLM for classification.

        Args:
            resolved: Merged ResolvedPIIEntity candidate collection.

        Returns:
            Updated list of ResolvedPIIEntity targets.
        """
        logger = get_logger()
        
        # In a fully production-grade run, we check low-confidence candidates (under threshold)
        # or ambiguous entity types (like isolated PERSON/COMPANY names).
        # We target items with confidence below threshold to optimize token burn.
        ambiguous = [item for item in resolved if item.confidence < self._threshold]
        if not ambiguous:
            logger.debug("No low-confidence entities identified. Skipping LLM query.")
            return resolved

        logger.info("Routing %d low-confidence entities to LLM/Heuristics resolver for verification", len(ambiguous))

        resolved_map = {item.canonical_id: item for item in resolved}
        
        # Batch items to avoid token waste
        batches = [ambiguous[i:i + self._batch_size] for i in range(0, len(ambiguous), self._batch_size)]

        for batch in batches:
            try:
                updates = []
                if self._enabled and self._provider == "openai" and self._api_key:
                    updates = self._query_llm_batch(batch)
                else:
                    # Smart local fallback heuristics
                    updates = self._mock_fallback(batch)

                for canonical_id, new_label, score in updates:
                    if canonical_id in resolved_map:
                        orig = resolved_map[canonical_id]
                        # If label is OTHER, the resolver decided this is NOT sensitive PII
                        # We preserve it in the map but set its type to OTHER (which policy engine excludes)
                        resolved_map[canonical_id] = ResolvedPIIEntity(
                            canonical_id=canonical_id,
                            entity_type=new_label,
                            text=orig.text,
                            normalized_text=orig.normalized_text,
                            confidence=score,
                            spans=orig.spans
                        )
            except Exception as e:
                logger.error("Batch entity verification failed: %s. Using base predictions.", e)

        return list(resolved_map.values())

    def _query_llm_batch(self, batch: list[ResolvedPIIEntity]) -> list[tuple[str, str, float]]:
        """Invokes batched classification queries via OpenAI API using structured JSON mode."""
        logger = get_logger()
        logger.info("Querying LLM batch of size: %d", len(batch))

        # Format batch into structural JSON prompts to minimize tokens and structure output
        candidates_data = []
        for item in batch:
            context = ""
            if item.spans and hasattr(item.spans[0], "context") and item.spans[0].context:
                context = item.spans[0].context
            else:
                context = item.text  # Fallback to candidate text itself

            candidates_data.append({
                "id": item.canonical_id,
                "text": item.text,
                "type": item.entity_type,
                "context": context
            })

        system_msg = (
            "You are an expert data privacy classification engine.\n"
            "Given a JSON list of candidate PII entities and their surrounding context, verify if each candidate "
            "is a genuine, sensitive piece of personal or organizational PII (like a real person's name, a specific company name, "
            "a specific mailing address, or a confidential ID) that must be redacted.\n"
            "If the candidate is a generic word (e.g. 'Board', 'Director', 'September', 'Page'), a corporate suffix in isolation "
            "('Private Limited', 'Ltd', 'LLP'), standard boilerplate, or common dictionary word, mark its verdict as 'KEEP'.\n"
            "Otherwise, mark its verdict as 'REDACT' and specify its correct PII entity type ('PERSON', 'COMPANY', 'ADDRESS', 'DATE', 'PAN', 'AADHAAR', 'DIN', 'CIN', 'GSTIN', 'SSN').\n"
            "Respond strictly in valid JSON format:\n"
            "{\n"
            "  \"results\": [\n"
            "    {\"id\": \"<id>\", \"verdict\": \"REDACT\" or \"KEEP\", \"type\": \"<label>\"}\n"
            "  ]\n"
            "}"
        )

        user_msg = json.dumps(candidates_data, indent=2)
        updates = []

        try:
            if HAS_OPENAI:
                client = openai.OpenAI(api_key=self._api_key)
                response = client.chat.completions.create(
                    model=self._model,
                    messages=[
                        {"role": "system", "content": system_msg},
                        {"role": "user", "content": user_msg}
                    ],
                    response_format={"type": "json_object"},
                    temperature=0.0
                )
                content = response.choices[0].message.content or ""
            else:
                import requests
                headers = {
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self._api_key}"
                }
                payload = {
                    "model": self._model,
                    "messages": [
                        {"role": "system", "content": system_msg},
                        {"role": "user", "content": user_msg}
                    ],
                    "response_format": {"type": "json_object"},
                    "temperature": 0.0
                }
                res = requests.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers=headers,
                    json=payload,
                    timeout=60.0
                )
                res.raise_for_status()
                content = res.json()["choices"][0]["message"]["content"] or ""
            
            data = json.loads(content)
            results = data.get("results", [])

            for res_item in results:
                cid = res_item.get("id")
                verdict = res_item.get("verdict", "KEEP")
                label = res_item.get("type", "OTHER").upper()
                
                if verdict == "KEEP":
                    updates.append((cid, "OTHER", 0.95))
                else:
                    updates.append((cid, label, 0.95))

        except Exception as e:
            logger.error("OpenAI API call failed: %s. Falling back to local heuristics.", e)
            updates = self._mock_fallback(batch)

        return updates

    def _mock_fallback(self, batch: list[ResolvedPIIEntity]) -> list[tuple[str, str, float]]:
        """Smart local fallback heuristics to reject layout noise and common corporate suffixes."""
        updates = []
        
        # Corporate suffixes/common layout words to reject locally
        noise_words = {
            "private limited", "limited", "llp", "ltd", "co", "company", "director", "promoter",
            "board", "shareholder", "registrar", "underwriter", "september", "december", "january",
            "february", "march", "april", "may", "june", "july", "august", "october", "november"
        }
        
        for item in batch:
            text_clean = item.text.strip().lower()
            
            # If it's a generic word or part of the noise list, reject it
            if text_clean in noise_words:
                updates.append((item.canonical_id, "OTHER", 0.90))
            # Reject single characters or numbers that are not structured IDs
            elif len(text_clean) < 3 and not text_clean.isdigit():
                updates.append((item.canonical_id, "OTHER", 0.90))
            else:
                # Keep original classification
                updates.append((item.canonical_id, item.entity_type, 0.95))
                
        return updates
