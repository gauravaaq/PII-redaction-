"""
Central entity resolution coordinator.
Merges overlapping text intervals, groups variant clusters, and runs confidence fusion.
"""

import re
from src.core.models import PIIEntity, ResolvedPIIEntity
from src.config.settings import AppSettings
from src.resolver.merge import SpanMerger
from src.resolver.canonicalizer import EntityCanonicalizer
from src.resolver.confidence import ConfidenceFusion
from src.resolver.llm_resolver import LLMResolver
from src.utils.logging import get_logger


class PolicyEngine:
    """Decides whether to redact or keep candidate entities based on business policy rules."""

    def __init__(self) -> None:
        # Standard corporate prospectus boilerplate allowlist to avoid false positives
        self.allowlist = {
            "sebi", "bse", "nse", "india", "maharashtra", "mumbai", "bombay", "pune", "delhi",
            "companies act", "companies", "act", "rules", "regulations", "board", "promoters",
            "directors", "shareholders", "fiscal", "year", "years", "days", "months", "auditors",
            "standard", "financial", "reporting", "disclosure", "requirements", "regulations",
            "annexure", "schedule", "section", "table", "report", "statement", "government",
            "policy", "public", "private", "limited", "partnership", "society", "meeting",
            "resolution", "annual", "general", "extraordinary", "registrar", "expert", "underwriters",
            # Programming languages, frameworks & tech stacks to prevent false positives on resumes/IT docs
            "java", "python", "fastapi", "spring boot", "docker", "git", "linux", "html", "css", "js", 
            "javascript", "react", "react.js", "node.js", "express.js", "celery", "redis", "postgresql", 
            "mysql", "mongodb", "kotlin", "android", "crewai", "gliner", "ollama", "pymupdf", "b.tech", 
            "undergraduate", "engineer", "development", "staging", "groq", "llama", "chromadb", "sqlite", 
            "aws", "azure", "gcp", "rest api", "rest apis", "deep neural networks", "hyperparameter tuning", 
            "algorithmic toolbox", "machine learning", "regression", "databases", "sql", "operating systems", 
            "researcher", "teacher", "quiz maker", "summarizer", "ai agents", "multimodal emotion ai", 
            "plant disease detection", "vector databases", "multimodal ai", "deep learning", "nlp", 
            "llm inference", "github", "devops", "cloud", "ci/cd", "hobbies", "cricket", "reading", "writing", 
            "hugging face", "transformers", "spring", "boot", "sse", "postgres", "wav2vec2", 
            "distilroberta", "opencv", "gemini api", "gemini", "rag", "aes-256", "deepgram", "nova-2", 
            "mvvm", "html5", "css3", "hybrid ml", "hybrid", "ml", "artificial intelligence", "ai",
            "scifi", "fiction", "sport", "sports", "hobby", "academic", "projects", "certifications", 
            "experience", "internship", "education"
        }


    def should_redact(self, candidate: PIIEntity) -> bool:
        text_clean = candidate.text.strip().lower()
        
        # 1. Allowlist filtering (exact matches of common words)
        if text_clean in self.allowlist:
            return False
            
        # 2. Filter out extremely short strings (e.g., 'in', 'ns', '5', 'co')
        if len(text_clean) < 3:
            if not (text_clean.isdigit() and candidate.entity_type == "DATE"):
                return False

        # 3. Strict format length verification for structured IDs
        id_lengths = {
            "PAN": 10,
            "AADHAAR": 12,
            "CIN": 21,
            "DIN": 8,
            "GSTIN": 15,
            "SSN": 9
        }
        if candidate.entity_type in id_lengths:
            clean_val = text_clean.replace(" ", "").replace("-", "")
            if len(clean_val) != id_lengths[candidate.entity_type] or not clean_val.isalnum():
                return False

        # 4. Filter out generic company suffixes detected by themselves
        generic_companies = {
            "private limited", "limited", "llp", "ltd", "co", "company", 
            "private ltd", "pvt ltd", "corp", "corporation", "inc", "incorporated",
            "pvt. ltd.", "private ltd.", "ltd."
        }
        if candidate.entity_type == "COMPANY" and text_clean in generic_companies:
            return False

        # 5. Category filtering
        valid_types = {
            "PERSON", "EMAIL", "PHONE", "ADDRESS", "PAN", "AADHAAR", "CIN", 
            "GSTIN", "DIN", "COMPANY", "DATE", "CREDIT_CARD", "SSN", "IP_ADDRESS"
        }
        if candidate.entity_type not in valid_types:
            return False
            
        # 4. Numeric filter: prevent year numbers (like 2013, 2024, 1956) from being redacted as DATE
        if candidate.entity_type == "DATE":
            # If it's a 4-digit number, treat it as a year, not a private date of birth
            if text_clean.isdigit() and len(text_clean) == 4:
                return False
            # If it is a generic word like September, December, etc., without specific day/year info
            generic_dates = {"september", "december", "january", "february", "march", "april", "may", "june", "july", "august", "october", "november"}
            if text_clean in generic_dates:
                return False

        # 5. Filter out generic numbers that are misclassified as ID/DATE
        if text_clean.replace(",", "").isdigit():
            # If it is a generic formatted number (like 5,587 or 13,828 or 17646), skip it unless it matches AADHAAR
            if candidate.entity_type not in ("AADHAAR", "PAN", "CIN", "GSTIN", "CREDIT_CARD", "SSN"):
                return False

        return True


class EntityResolver:
    """Reconciles candidate PII detections into consolidated canonical entities."""

    def __init__(self, config: AppSettings) -> None:
        """Initializes the entity resolver and dependencies.

        Args:
            config: Read-only AppSettings configurations.
        """
        self._config = config
        self._merger = SpanMerger()
        self._canonicalizer = EntityCanonicalizer()
        self._fuser = ConfidenceFusion()
        self._llm_resolver = LLMResolver(config)

    def resolve(self, doc_text: str, candidates: list[PIIEntity]) -> list[ResolvedPIIEntity]:
        """Performs deduplication, interval merging, canonicalization, and confidence fusion.

        Args:
            doc_text: Reconstructed full document text (for context scanning).
            candidates: Flat list of raw candidate PIIEntity spans.

        Returns:
            List of ResolvedPIIEntity containers.
        """
        logger = get_logger()
        logger.info("Starting PII entity resolution (candidates count: %d)", len(candidates))

        # 1. Evidence Collection (Log candidate evidence details for explainability)
        for cand in candidates:
            logger.debug(
                "Candidate Evidence -> Engine: %s | Text: '%s' | Type: %s | Conf: %.2f | Page: %s",
                cand.source_engine, cand.text, cand.entity_type, cand.confidence, cand.page_index
            )

        # 2. Policy Engine Decisions (filter candidates based on business policy rules)
        policy_engine = PolicyEngine()
        filtered_candidates = [cand for cand in candidates if policy_engine.should_redact(cand)]
        logger.info("Candidates accepted by Policy Engine: %d of %d", len(filtered_candidates), len(candidates))

        # 3. Merge overlapping and nested character intervals
        merged_candidates = self._merger.merge_overlapping_spans(filtered_candidates)
        logger.debug("Candidates after coordinate span merging: %d", len(merged_candidates))

        # 2. Cluster matched spans into canonical entity records
        # Group identical or variant strings using EntityCanonicalizer
        clusters: dict[str, list[PIIEntity]] = {}
        canonical_keys: dict[str, str] = {}  # Normalized text string -> canonical key
        
        person_count = 0
        company_count = 0
        address_count = 0
        date_count = 0
        id_count = 0

        for cand in merged_candidates:
            matched_type = cand.entity_type
            raw_text = cand.text
            norm_text = self._canonicalizer.canonicalize(raw_text, matched_type)
            
            if not norm_text:
                continue

            # Check if this matches an existing canonical cluster variant
            matched_key = None
            for key, registered_norm in canonical_keys.items():
                if self._canonicalizer.are_variants(raw_text, key, matched_type):
                    matched_key = key
                    break

            if matched_key:
                # Add to existing cluster
                cid = canonical_keys[matched_key]
                clusters[cid].append(cand)
            else:
                # Initialize new canonical cluster key identifier
                if matched_type == "PERSON":
                    person_count += 1
                    cid = f"person_{person_count:03d}"
                elif matched_type in ("COMPANY", "ORGANIZATION"):
                    company_count += 1
                    cid = f"company_{company_count:03d}"
                elif matched_type == "ADDRESS":
                    address_count += 1
                    cid = f"address_{address_count:03d}"
                elif matched_type == "DATE":
                    date_count += 1
                    cid = f"date_{date_count:03d}"
                else:
                    id_count += 1
                    cid = f"id_{id_count:03d}"

                canonical_keys[raw_text] = cid
                clusters[cid] = [cand]

        # 3. Apply confidence fusion on each cluster
        resolved_entities = []
        for cid, spans in clusters.items():
            # Check context: do any of the spans occur near keyword modifiers?
            # We check document context for proximity keywords (simplified window check)
            # The context score is added directly inside the fuser
            has_context = False
            first_span = spans[0]
            entity_type = first_span.entity_type
            
            # Simple full text proximity search
            # Scan text near occurrences of target string
            for occurrence in re.finditer(re.escape(first_span.text), doc_text):
                idx = occurrence.start()
                scan_start = max(0, idx - 60)
                window = doc_text[scan_start:idx].lower()
                
                # Check keywords matching entity category
                keywords = {
                    "PAN": ["pan", "permanent account number"],
                    "AADHAAR": ["aadhaar", "adhar", "uid"],
                    "DIN": ["din", "director identification number"],
                    "PERSON": ["director", "promoter", "mr.", "mrs.", "shri"]
                }.get(entity_type, [])
                
                if any(kw in window for kw in keywords):
                    has_context = True
                    break

            fused_score = self._fuser.fuse(spans, has_context, self._config)

            resolved_entities.append(ResolvedPIIEntity(
                canonical_id=cid,
                entity_type=entity_type,
                text=first_span.text,
                normalized_text=self._canonicalizer.canonicalize(first_span.text, entity_type),
                confidence=fused_score,
                spans=tuple(spans)
            ))

        # 4. Invoke LLM Resolver for ambiguous or low-confidence targets
        final_resolved = self._llm_resolver.resolve_ambiguous_entities(resolved_entities)

        logger.info("PII entity resolution complete. Total resolved entities: %d", len(final_resolved))
        return final_resolved
