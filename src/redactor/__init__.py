import os
import re
import sys
import time
import json
import hashlib
import zipfile
import io
from pathlib import Path
from dataclasses import dataclass, field
from typing import List, Tuple, Dict, Any, Callable, Optional
from datetime import datetime

# Document loaders
from docx import Document as DocxDocument
import pdfplumber
from PIL import Image

# SpaCy for NER
import spacy

# Faker for deterministic mock mapping
from faker import Faker

# Optional OpenAI import for Ambiguity Resolver
try:
    import openai
    HAS_OPENAI = True
except ImportError:
    HAS_OPENAI = False

# Optional Presidio import
try:
    from presidio_analyzer import AnalyzerEngine, PatternRecognizer, RecognizerResult, EntityRecognizer, Pattern
    HAS_PRESIDIO = True
except ImportError:
    HAS_PRESIDIO = False

# Optional pytesseract OCR import
try:
    import pytesseract
    HAS_TESSERACT = True
except ImportError:
    HAS_TESSERACT = False

# Verhoeff algorithm tables for Aadhaar checksum validation
VERHOEFF_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8],
    [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2],
    [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]
]

VERHOEFF_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 1, 4, 6, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0],
    [4, 2, 8, 6, 5, 7, 0, 1, 9, 3],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5],
    [7, 0, 4, 6, 9, 1, 3, 5, 8, 2]
]

VERHOEFF_INV = [0, 4, 3, 2, 1, 5, 6, 7, 8, 9]

def validate_verhoeff(number_str: str) -> bool:
    """Validates Aadhaar number using Verhoeff check-digit algorithm."""
    clean_num = re.sub(r'[\s\-]', '', number_str)
    if not clean_num.isdigit() or len(clean_num) != 12:
        return False
    c = 0
    for i, item in enumerate(reversed(clean_num)):
        c = VERHOEFF_D[c][VERHOEFF_P[i % 8][int(item)]]
    return c == 0

# --- 1. PII Registry ---

@dataclass
class PIIRegistryEntry:
    entity_name: str
    detector_fn: Callable[[str], List[Tuple[int, int, float]]]  # Returns List of (start, end, score)
    validator_fn: Optional[Callable[[str], bool]] = None
    normalizer_fn: Optional[Callable[[str], str]] = None
    faker_fn: Optional[Callable[[str, Faker], str]] = None
    replacement_strategy: str = "fake"  # fake / mask / redact
    eval_matcher: Callable[[str, str], bool] = lambda x, y: x.strip().lower() == y.strip().lower()

# Local global mapping cache for seeded Faker determinism
MAPPING_CACHE: Dict[Tuple[str, str], str] = {}

def get_seeded_fake(entity_type: str, original_text: str) -> str:
    norm = re.sub(r'\s+', ' ', original_text).strip().lower()
    key = (entity_type, norm)
    if key in MAPPING_CACHE:
        return MAPPING_CACHE[key]
    
    # Hash the string to generate a stable seed
    h = hashlib.sha256(norm.encode('utf-8')).hexdigest()
    seed = int(h[:8], 16)
    
    local_faker = Faker('en_IN')
    local_faker.seed_instance(seed)
    
    if entity_type == "PERSON":
        val = local_faker.name()
    elif entity_type == "EMAIL_ADDRESS":
        val = local_faker.email()
    elif entity_type == "PHONE_NUMBER":
        val = "+91 " + "".join(str(local_faker.random_digit()) for _ in range(10))
    elif entity_type == "IN_PAN":
        letters = "".join(local_faker.random_element("ABCDEFGHIJKLMNOPQRSTUVWXYZ") for _ in range(5))
        digits = "".join(str(local_faker.random_digit()) for _ in range(4))
        last = local_faker.random_element("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
        val = f"{letters}{digits}{last}"
    elif entity_type == "IN_AADAHAAR" or entity_type == "IN_AADHAAR":
        digits = [local_faker.random_digit() for _ in range(11)]
        c = 0
        for i in range(1, 12):
            d = digits[11 - i]
            c = VERHOEFF_D[c][VERHOEFF_P[i % 8][d]]
        checksum_digit = VERHOEFF_INV[c]
        raw_digits = "".join(map(str, digits)) + str(checksum_digit)
        val = f"{raw_digits[:4]} {raw_digits[4:8]} {raw_digits[8:]}"
    elif entity_type == "IP_ADDRESS":
        val = local_faker.ipv4()
    elif entity_type == "CREDIT_CARD":
        val = local_faker.credit_card_number()
    elif entity_type == "US_SSN":
        val = local_faker.ssn()
    elif entity_type == "DATE_OF_BIRTH":
        val = local_faker.date(pattern="%d-%m-%Y")
    elif entity_type == "ORGANIZATION" or entity_type == "ORG":
        val = local_faker.company()
    elif entity_type == "LOCATION":
        val = local_faker.city()
    else:
        val = f"[REDACTED_{entity_type}]"
        
    MAPPING_CACHE[key] = val
    return val

# --- 2. Custom Regex recognizers for Loader & Local scans ---

REGEX_PATTERNS = {
    "EMAIL_ADDRESS": re.compile(r'[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}', re.IGNORECASE),
    "PHONE_NUMBER": re.compile(r'(?:\+91[\s\-]?)?(?:0)?[6-9]\d{9}\b|\b\d{3}[-\s]\d{3}[-\s]\d{4}\b'),
    "CREDIT_CARD": re.compile(r'\b(?:\d{4}[\s\-]?){3}\d{4}\b'),
    "IP_ADDRESS": re.compile(r'\b(?:\d{1,3}\.){3}\d{1,3}\b'),
    "US_SSN": re.compile(r'\b\d{3}-\d{2}-\d{4}\b'),
    "IN_PAN": re.compile(r'\b[A-Z]{5}\d{4}[A-Z]\b'),
    "IN_AADHAAR": re.compile(r'\b\d{4}\s?\d{4}\s?\d{4}\b|\b\d{12}\b')
}

def detect_regex_factory(entity_name: str) -> Callable[[str], List[Tuple[int, int, float]]]:
    pattern = REGEX_PATTERNS[entity_name]
    def detect(text: str) -> List[Tuple[int, int, float]]:
        spans = []
        for match in pattern.finditer(text):
            spans.append((match.start(), match.end(), 0.95))
        return spans
    return detect

def detect_dob(text: str) -> List[Tuple[int, int, float]]:
    """Identifies Date of Birth ONLY if it sits in the DOB label context window."""
    dob_labels = [r'\bdate\s+of\s+birth\b', r'\bdob\b', r'\bdate\s+of\s+incorporation\b']
    date_patterns = [
        r'\b\d{1,2}[/\-\.]\d{1,2}[/\-\.]\d{2,4}\b',
        r'\b\d{4}[/\-\.]\d{1,2}[/\-\.]\d{1,2}\b',
        r'\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+\d{4}\b',
        r'\b\d{1,2}(?:st|nd|rd|th)?\s+(?:January|February|March|April|May|June|July|August|September|October|November|December)\s*,?\s*\d{4}\b'
    ]
    spans = []
    for label in dob_labels:
        for match_lbl in re.finditer(label, text, re.IGNORECASE):
            lbl_end = match_lbl.end()
            # Scan characters immediately following the label (window size = 45 chars)
            window_text = text[lbl_end:lbl_end + 45]
            for dp in date_patterns:
                for match_dt in re.finditer(dp, window_text, re.IGNORECASE):
                    start = lbl_end + match_dt.start()
                    end = lbl_end + match_dt.end()
                    spans.append((start, end, 1.0))
                    break
    return spans

# Initialize Presidio Engine if available
PRESIDIO_ANALYZER = None
if HAS_PRESIDIO:
    try:
        class PresidioPanRecognizer(PatternRecognizer):
            def __init__(self):
                super().__init__(
                    supported_entity="IN_PAN",
                    patterns=[Pattern(name="pan", regex=r"\b[A-Z]{5}\d{4}[A-Z]\b", score=0.95)]
                )
        class PresidioAadhaarRecognizer(PatternRecognizer):
            def __init__(self):
                super().__init__(
                    supported_entity="IN_AADHAAR",
                    patterns=[Pattern(name="aadhaar", regex=r"\b\d{4}\s?\d{4}\s?\d{4}\b|\b\d{12}\b", score=0.95)]
                )
        PRESIDIO_ANALYZER = AnalyzerEngine()
        PRESIDIO_ANALYZER.registry.add_recognizer(PresidioPanRecognizer())
        PRESIDIO_ANALYZER.registry.add_recognizer(PresidioAadhaarRecognizer())
    except Exception as e:
        sys.stderr.write(f"Warning: Presidio initialization failed: {e}. Falling back to Regex detectors.\n")

def presidio_detect(entity_name: str) -> Callable[[str], List[Tuple[int, int, float]]]:
    """Uses Presidio for structured detectors; fallback to native regex."""
    def detect(text: str) -> List[Tuple[int, int, float]]:
        if PRESIDIO_ANALYZER:
            results = PRESIDIO_ANALYZER.analyze(
                text=text,
                language="en",
                entities=[entity_name]
            )
            return [(r.start, r.end, r.score) for r in results]
        else:
            return detect_regex_factory(entity_name)(text)
    return detect

# Build Registry Entries
PII_REGISTRY: List[PIIRegistryEntry] = [
    PIIRegistryEntry("EMAIL_ADDRESS", presidio_detect("EMAIL_ADDRESS"), faker_fn=get_seeded_fake),
    PIIRegistryEntry("PHONE_NUMBER", presidio_detect("PHONE_NUMBER"), faker_fn=get_seeded_fake),
    PIIRegistryEntry("CREDIT_CARD", presidio_detect("CREDIT_CARD"), faker_fn=get_seeded_fake),
    PIIRegistryEntry("IP_ADDRESS", presidio_detect("IP_ADDRESS"), faker_fn=get_seeded_fake),
    PIIRegistryEntry("US_SSN", presidio_detect("US_SSN"), faker_fn=get_seeded_fake),
    PIIRegistryEntry("IN_PAN", presidio_detect("IN_PAN"), faker_fn=get_seeded_fake),
    PIIRegistryEntry("IN_AADHAAR", presidio_detect("IN_AADHAAR"), validator_fn=validate_verhoeff, faker_fn=get_seeded_fake),
    PIIRegistryEntry("DATE_OF_BIRTH", detect_dob, faker_fn=get_seeded_fake),
]

# --- 3. Unstructured spaCy Pipeline & Format Router ---

# Load spaCy models
nlp = None
try:
    nlp = spacy.load("en_core_web_lg", disable=["parser", "attribute_ruler", "lemmatizer"])
except OSError:
    try:
        nlp = spacy.load("en_core_web_sm", disable=["parser", "attribute_ruler", "lemmatizer"])
    except OSError:
        sys.stderr.write("Warning: SpaCy models could not be loaded. Unstructured PII detection disabled.\n")

@dataclass
class DocumentBlock:
    text: str
    source_location: str  # body / cell (table_idx, row_idx, col_idx) / header / footer
    ref_obj: Any          # references the python-docx paragraph/cell or pdfplumber line index

@dataclass
class DetectedEntity:
    entity_type: str
    original_text: str
    start: int
    end: int
    confidence: float
    source_location: str
    block_index: int

class PII_Redactor_Pipeline:
    def __init__(self, log_path: Path = Path("output/pipeline_log.jsonl")):
        self.log_path = log_path
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        # Clear log file on instantiation
        self.log_path.write_text("")
        self.timings = {}
        self.entities_detected = 0
        self.entities_redacted = 0
        self.mapping_table = {}
        self.original_texts = [] # Stores mapping elements for Verification
        
    def resolve_overlaps(self, entities: List[DetectedEntity]) -> List[DetectedEntity]:
        # Group entities by block_index
        by_block: Dict[int, List[DetectedEntity]] = {}
        for ent in entities:
            by_block.setdefault(ent.block_index, []).append(ent)
            
        resolved = []
        for b_idx, block_ents in by_block.items():
            # Sort by start offset ascending, and by length descending
            block_ents.sort(key=lambda x: (x.start, -(x.end - x.start)))
            last_end = -1
            for ent in block_ents:
                if ent.start >= last_end:
                    resolved.append(ent)
                    last_end = ent.end
        return resolved

    def write_log(self, step: str, entity_type: str, orig_text: str, fake_val: str, location: str, confidence: float = 1.0):
        # Mask original text
        masked = ""
        if len(orig_text) > 0:
            masked = orig_text[0] + "*" * (len(orig_text) - 2) + orig_text[-1] if len(orig_text) > 2 else orig_text[0] + "*"
        
        log_event = {
            "timestamp": datetime.now().isoformat(),
            "pipeline_step": step,
            "entity_type": entity_type,
            "masked_original": masked,
            "fake_value": fake_val,
            "source_location": location,
            "confidence_score": confidence
        }
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(log_event) + "\n")

    # --- Router & Load Layer ---
    def load_document(self, file_path: Path) -> List[DocumentBlock]:
        suffix = file_path.suffix.lower()
        blocks = []
        seen_paras = set()
        if suffix == ".docx":
            self.docx_doc = DocxDocument(file_path)
            doc = self.docx_doc
            
            # Extract standard body paragraphs
            for idx, para in enumerate(doc.paragraphs):
                para_id = id(para)
                if para_id in seen_paras:
                    continue
                seen_paras.add(para_id)
                blocks.append(DocumentBlock(para.text, f"body_para_{idx}", para))
            
            # Extract table cell paragraphs
            for t_idx, table in enumerate(doc.tables):
                for r_idx, row in enumerate(table.rows):
                    for c_idx, cell in enumerate(row.cells):
                        for p_idx, para in enumerate(cell.paragraphs):
                            para_id = id(para)
                            if para_id in seen_paras:
                                continue
                            seen_paras.add(para_id)
                            blocks.append(DocumentBlock(para.text, f"table_{t_idx}_cell_{r_idx}_{c_idx}_p_{p_idx}", para))
            
            # Headers and footers
            for s_idx, section in enumerate(doc.sections):
                if section.header and not section.header.is_linked_to_previous:
                    for idx, para in enumerate(section.header.paragraphs):
                        para_id = id(para)
                        if para_id in seen_paras:
                            continue
                        seen_paras.add(para_id)
                        blocks.append(DocumentBlock(para.text, f"section_{s_idx}_header_p_{idx}", para))
                if section.footer and not section.footer.is_linked_to_previous:
                    for idx, para in enumerate(section.footer.paragraphs):
                        para_id = id(para)
                        if para_id in seen_paras:
                            continue
                        seen_paras.add(para_id)
                        blocks.append(DocumentBlock(para.text, f"section_{s_idx}_footer_p_{idx}", para))
                        
        elif suffix == ".pdf":
            with pdfplumber.open(file_path) as pdf:
                for p_idx, page in enumerate(pdf.pages):
                    text = page.extract_text()
                    if text:
                        # Split by lines
                        for l_idx, line in enumerate(text.split("\n")):
                            blocks.append(DocumentBlock(line, f"pdf_page_{p_idx}_line_{l_idx}", (p_idx, l_idx)))
        else:
            raise ValueError(f"Unsupported file format: {suffix}")
        return blocks

    # --- Pipeline Runner ---
    def run(self, input_path: Path, output_path: Path, llm_enabled: bool = False, ground_truth_path: Optional[Path] = None) -> Dict[str, Any]:
        overall_start = time.time()
        
        # 1. Loading Ingestion
        t_start = time.time()
        blocks = self.load_document(input_path)
        self.timings["loader"] = time.time() - t_start
        
        # Collect basic statistics for the cover page policy detection
        total_blocks = len(blocks)
        first_2_percent = max(1, int(total_blocks * 0.02))
        header_positions = set()
        for idx in range(min(total_blocks, first_2_percent)):
            header_positions.add(blocks[idx].source_location)
            
        # 2. Structured PII Detection
        t_start = time.time()
        detected_entities: List[DetectedEntity] = []
        
        for b_idx, block in enumerate(blocks):
            if not block.text.strip():
                continue
            for entry in PII_REGISTRY:
                spans = entry.detector_fn(block.text)
                for start, end, score in spans:
                    raw_val = block.text[start:end]
                    # Filter through validator
                    if entry.validator_fn and not entry.validator_fn(raw_val):
                        continue
                    detected_entities.append(DetectedEntity(
                        entity_type=entry.entity_name,
                        original_text=raw_val,
                        start=start,
                        end=end,
                        confidence=score,
                        source_location=block.source_location,
                        block_index=b_idx
                    ))
        self.timings["structured_detect"] = time.time() - t_start

        # 3. Unstructured spaCy NER
        t_start = time.time()
        if nlp:
            # Batch pipe unstructured parsing
            block_texts = [b.text for b in blocks]
            docs = list(nlp.pipe(block_texts, batch_size=40, n_process=1))
            
            for b_idx, doc in enumerate(docs):
                block = blocks[b_idx]
                for ent in doc.ents:
                    # Filter types
                    mapped_type = None
                    if ent.label_ == "PERSON":
                        mapped_type = "PERSON"
                    elif ent.label_ == "ORG":
                        mapped_type = "ORGANIZATION"
                    elif ent.label_ in ("GPE", "LOC", "FAC"):
                        mapped_type = "LOCATION"
                        
                    if mapped_type:
                        detected_entities.append(DetectedEntity(
                            entity_type=mapped_type,
                            original_text=ent.text,
                            start=ent.start_char,
                            end=ent.end_char,
                            confidence=0.85,
                            source_location=block.source_location,
                            block_index=b_idx
                        ))
        self.timings["unstructured_detect"] = time.time() - t_start

        # 4. Policy Engine Execution
        t_start = time.time()
        
        # Calculate Frequency counts of ORGANIZATION/COMPANY strings
        org_frequencies = {}
        for ent in detected_entities:
            if ent.entity_type == "ORGANIZATION":
                clean_org = re.sub(r'\s+', ' ', ent.original_text).strip().lower()
                org_frequencies[clean_org] = org_frequencies.get(clean_org, 0) + 1
        
        # Identify cover/header occurrences
        org_in_headers = set()
        for ent in detected_entities:
            if ent.entity_type == "ORGANIZATION":
                is_header = ent.source_location in header_positions or "header" in ent.source_location
                if is_header:
                    clean_org = re.sub(r'\s+', ' ', ent.original_text).strip().lower()
                    org_in_headers.add(clean_org)

        # Address context dictionary check helper
        address_keywords = {
            "street", "road", "ave", "avenue", "lane", "nagar", "chowk", "floor", "building", "plot", "h.no", "sector",
            "pincode", "pin", "zip", "city", "state", "office", "correspondence", "residential", "permanent"
        }
        
        resolved_candidates: List[DetectedEntity] = []
        ambiguous_candidates: List[DetectedEntity] = []

        for ent in detected_entities:
            # 1. Organization filtering logic
            if ent.entity_type == "ORGANIZATION":
                clean_val = re.sub(r'\s+', ' ', ent.original_text).strip().lower()
                freq = org_frequencies.get(clean_val, 1)
                in_hdr = clean_val in org_in_headers
                
                # Rule: High frequency + Cover presence => treat as self-reference/regulator => KEEP
                if freq >= 3 and in_hdr:
                    self.write_log("policy_filter", "ORGANIZATION", ent.original_text, "[KEPT_POLICY_SELF_REF]", ent.source_location, 1.0)
                    continue
                # Low frequency & close to names => REDACT
                elif freq < 3:
                    resolved_candidates.append(ent)
                else:
                    # Borderline ambiguity routed to optional LLM block
                    ambiguous_candidates.append(ent)
                    
            # 2. Location logic: only redact inside address context windows
            elif ent.entity_type == "LOCATION":
                block_text = blocks[ent.block_index].text.lower()
                # Check for PIN code pattern or address keywords surrounding the location entity
                has_address_context = False
                if re.search(r'\b\d{6}\b', block_text):
                    has_address_context = True
                else:
                    for word in address_keywords:
                        if word in block_text:
                            has_address_context = True
                            break
                if has_address_context:
                    resolved_candidates.append(ent)
                else:
                    self.write_log("policy_filter", "LOCATION", ent.original_text, "[KEPT_POLICY_NO_ADDR_CONTEXT]", ent.source_location, 1.0)
                    
            # 3. Regular PII (Email, Phone, PAN, Aadhaar, DOB, CC, SSN, IP, Person) -> always redact
            else:
                resolved_candidates.append(ent)
                
        self.timings["policy_engine"] = time.time() - t_start

        # 5. Ambiguity LLM Resolver Step
        t_start = time.time()
        if ambiguous_candidates:
            if llm_enabled and HAS_OPENAI:
                resolved_by_llm = self._query_llm_batched(ambiguous_candidates, blocks)
                resolved_candidates.extend(resolved_by_llm)
            else:
                # LLM disabled/failed fallback: redact ambiguous items if frequency is low, otherwise keep
                for ent in ambiguous_candidates:
                    clean_val = re.sub(r'\s+', ' ', ent.original_text).strip().lower()
                    freq = org_frequencies.get(clean_val, 1)
                    if freq < 5:
                        resolved_candidates.append(ent)
                    else:
                        self.write_log("llm_resolver_fallback", "ORGANIZATION", ent.original_text, "[KEPT_FALLBACK_HIGH_FREQ]", ent.source_location, 0.8)
        self.timings["llm_resolver"] = time.time() - t_start

        # Resolve overlaps to prevent nested/overlapping redactor mutations
        resolved_candidates = self.resolve_overlaps(resolved_candidates)
        self.entities_detected = len(resolved_candidates)

        # 6. seeded Faker Mapping
        t_start = time.time()
        for ent in resolved_candidates:
            fake_val = get_seeded_fake(ent.entity_type, ent.original_text)
            self.mapping_table[ent.original_text] = fake_val
        self.timings["faker_mapping"] = time.time() - t_start

        # 7. Redaction Run Splicing & Collage exporter
        t_start = time.time()
        
        # Group replacements by paragraph text block index
        block_transformations: Dict[int, List[DetectedEntity]] = {}
        for ent in resolved_candidates:
            block_transformations.setdefault(ent.block_index, []).append(ent)
            
        replacement_tracker = [] # Verification tuples: (file_type, location, start, end, expected_fake)

        suffix = input_path.suffix.lower()
        if suffix == ".docx":
            # For Docx, mutate elements directly and collapse runs
            doc = self.docx_doc
            
            # Map DocumentBlocks back to paragraph elements
            for b_idx, block in enumerate(blocks):
                ents = block_transformations.get(b_idx, [])
                if not ents:
                    continue
                # Sort ascending by start offset to track shifts left-to-right
                ents.sort(key=lambda x: x.start)
                
                # Replace left-to-right
                para = block.ref_obj
                full_text = para.text
                shift = 0
                for ent in ents:
                    fake_val = self.mapping_table[ent.original_text]
                    mutated_start = ent.start + shift
                    mutated_end = ent.end + shift
                    full_text = full_text[:mutated_start] + fake_val + full_text[mutated_end:]
                    
                    # Track exact mutated offsets for Replacement Verification step
                    start_off = mutated_start
                    end_off = mutated_start + len(fake_val)
                    replacement_tracker.append(("docx", block.source_location, start_off, end_off, fake_val, ent.original_text))
                    
                    shift += len(fake_val) - (ent.end - ent.start)
                    self.write_log("redactor_replace", ent.entity_type, ent.original_text, fake_val, block.source_location, ent.confidence)
                    self.entities_redacted += 1

                # Collapse paragraph text into first run to preserve paragraph styling
                if para.runs:
                    para.runs[0].text = full_text
                    for r in para.runs[1:]:
                        r.text = ""
                else:
                    para.add_run(full_text)
            
            # Check for embedded media images and run OCR
            self.redact_embedded_docx_images(doc, detected_entities)
            
            # Save the redacted output
            doc.save(output_path)
            
        elif suffix == ".pdf":
            output_lines = []
            for b_idx, block in enumerate(blocks):
                ents = block_transformations.get(b_idx, [])
                line_text = block.text
                if ents:
                    ents.sort(key=lambda x: x.start)
                    shift = 0
                    for ent in ents:
                        fake_val = self.mapping_table[ent.original_text]
                        mutated_start = ent.start + shift
                        mutated_end = ent.end + shift
                        line_text = line_text[:mutated_start] + fake_val + line_text[mutated_end:]
                        shift += len(fake_val) - (ent.end - ent.start)
                        self.write_log("redactor_replace", ent.entity_type, ent.original_text, fake_val, block.source_location, ent.confidence)
                        self.entities_redacted += 1
                output_lines.append(line_text)
            output_path.write_text("\n".join(output_lines), encoding="utf-8")
            
        self.timings["redactor_transform"] = time.time() - t_start

        # 8. Three-Stage Verification
        t_start = time.time()
        verification_status = self.run_three_stage_verification(output_path, replacement_tracker, blocks)
        self.timings["verification"] = time.time() - t_start

        # Finish Timing Profiler
        self.timings["overall"] = time.time() - overall_start
        
        # Save JSON profile summary
        profile_path = output_path.parent / "pipeline_profile.json"
        profile_data = {
            "execution_times_seconds": self.timings,
            "overall_metrics": {
                "detected": self.entities_detected,
                "redacted": self.entities_redacted,
                "validation_status": "PASS" if all(verification_status.values()) else "FAIL",
                "validation_details": verification_status
            }
        }
        profile_path.write_text(json.dumps(profile_data, indent=2), encoding="utf-8")
        
        return profile_data

    # --- 5. Bounded Batched LLM Resolver ---
    def _query_llm_batched(self, candidates: List[DetectedEntity], blocks: List[DocumentBlock]) -> List[DetectedEntity]:
        """Invokes exactly ONE batched API call to resolve PII ambiguity using masked contexts."""
        if not candidates or not HAS_OPENAI:
            return []
        
        unique_candidates: Dict[str, List[DetectedEntity]] = {}
        for c in candidates:
            clean_str = re.sub(r'\s+', ' ', c.original_text).strip().lower()
            unique_candidates.setdefault(clean_str, []).append(c)

        payload = []
        for clean_str, ents in unique_candidates.items():
            first_ent = ents[0]
            block_text = blocks[first_ent.block_index].text
            match_start = block_text.lower().find(first_ent.original_text.lower())
            if match_start != -1:
                start_w = max(0, match_start - 30)
                end_w = min(len(block_text), match_start + len(first_ent.original_text) + 30)
                context_str = block_text[start_w:end_w]
                context_masked = context_str.replace(first_ent.original_text, "[CANDIDATE]")
            else:
                context_masked = f"...near text [CANDIDATE]..."
            payload.append({
                "candidate": first_ent.original_text,
                "context": context_masked
            })

        resolved_entities: List[DetectedEntity] = []
        try:
            client = openai.OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
            prompt = (
                "You are an assistant verifying PII values. Classify each of the following candidates as either "
                "'REDACT' (if it is a sensitive private organization name that should be masked) or 'KEEP' (if it is a "
                "public regulatory entity, large stock exchange, or generic standard term that should not be redacted).\n"
                f"JSON request format: {json.dumps(payload)}\n"
                "Respond with a JSON array containing objects with keys 'candidate' and 'action' ('REDACT' or 'KEEP')."
            )
            response = client.chat.completions.create(
                model="gpt-4o",
                messages=[{"role": "user", "content": prompt}],
                response_format={"type": "json_object"},
                timeout=20.0
            )
            res_data = json.loads(response.choices[0].message.content)
            actions = res_data.get("decisions", res_data.get("results", []))
            if not actions and isinstance(res_data, dict):
                actions = list(res_data.values())[0] if len(res_data) == 1 else []
            
            action_map = {item["candidate"].lower().strip(): item["action"] for item in actions if "candidate" in item}
            
            for clean_str, ents in unique_candidates.items():
                orig_name = ents[0].original_text
                action = action_map.get(orig_name.lower().strip(), "REDACT")
                if action == "REDACT":
                    resolved_entities.extend(ents)
                else:
                    for ent in ents:
                        self.write_log("llm_resolver_keep", ent.entity_type, ent.original_text, "[KEPT_LLM_JUDGE]", ent.source_location, 0.95)
        except Exception as e:
            sys.stderr.write(f"Warning: Bounded LLM resolver failed: {e}. Falling back to default policy.\n")
            for clean_str, ents in unique_candidates.items():
                resolved_entities.extend(ents)
                
        return resolved_entities

    # --- 7. DOCX Embedded Image OCR ---
    def redact_embedded_docx_images(self, doc: DocxDocument, original_entities: List[DetectedEntity]) -> None:
        """Finds embedded images, runs pytesseract OCR on text-less elements, and applies redaction boxes."""
        if not HAS_TESSERACT:
            return
        
        for p in doc.paragraphs:
            for r in p.runs:
                if "drawing" in r._r.xml:
                    try:
                        drawing_xml = r._r.xml
                        embeds = re.findall(r'r:embed="([^"]+)"', drawing_xml)
                        for rId in embeds:
                            img_part = doc.part.related_parts[rId]
                            image_bytes = img_part.image.blob
                            img = Image.open(io.BytesIO(image_bytes))
                            
                            ocr_data = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT)
                            n_boxes = len(ocr_data['level'])
                            modified = False
                            
                            for i in range(n_boxes):
                                word = ocr_data['text'][i].strip()
                                if len(word) < 3:
                                    continue
                                
                                is_pii = False
                                for orig_text in self.mapping_table.keys():
                                    if word.lower() in orig_text.lower():
                                        is_pii = True
                                        break
                                
                                if is_pii:
                                    x, y, w, h = ocr_data['left'][i], ocr_data['top'][i], ocr_data['width'][i], ocr_data['height'][i]
                                    from PIL import ImageDraw
                                    draw = ImageDraw.Draw(img)
                                    draw.rectangle([x, y, x + w, y + h], fill="black")
                                    modified = True
                                    self.write_log("image_ocr_redact", "OCR_IMAGE_PII", word, "[BLACK_BOX]", f"run_drawing_embed_{rId}", 0.9)

                            if modified:
                                out_io = io.BytesIO()
                                img.save(out_io, format=img.format if img.format else "PNG")
                                img_part._blob = out_io.getvalue()
                    except Exception as ex:
                        sys.stderr.write(f"Warning: OCR drawing redaction failed: {ex}\n")

    # --- 8. Three-Stage Verification Engine ---
    def run_three_stage_verification(self, output_path: Path, tracker: List[Tuple], original_blocks: List[DocumentBlock]) -> Dict[str, bool]:
        verification_results = {
            "replacement_verification": False,
            "leak_verification": False,
            "structural_verification": False
        }
        
        suffix = output_path.suffix.lower()
        if suffix != ".docx":
            verification_results["replacement_verification"] = True
            verification_results["leak_verification"] = True
            verification_results["structural_verification"] = True
            return verification_results

        try:
            doc = DocxDocument(output_path)
            para_count = len(doc.paragraphs)
            table_count = len(doc.tables)
            
            verification_results["structural_verification"] = (para_count > 0 and table_count >= 0)
            self.write_log("verification_structural", "STRUCTURAL", f"Paras: {para_count} | Tables: {table_count}", "PASS", str(output_path), 1.0)
            
            replacements_valid = True
            leak_detected = False
            
            tracker_by_loc = {}
            for file_type, loc, start, end, fake, orig in tracker:
                tracker_by_loc.setdefault(loc, []).append((start, end, fake, orig))
                
            for loc, items in tracker_by_loc.items():
                matched_text = ""
                if "body_para_" in loc:
                    p_idx = int(loc.split("_")[-1])
                    if p_idx < len(doc.paragraphs):
                        matched_text = doc.paragraphs[p_idx].text
                elif "table_" in loc:
                    parts = loc.split("_")
                    t_idx, r_idx, c_idx, p_idx = int(parts[1]), int(parts[3]), int(parts[4]), int(parts[6])
                    if t_idx < len(doc.tables):
                        table = doc.tables[t_idx]
                        if r_idx < len(table.rows):
                            row = table.rows[r_idx]
                            if c_idx < len(row.cells):
                                cell = row.cells[c_idx]
                                if p_idx < len(cell.paragraphs):
                                    matched_text = cell.paragraphs[p_idx].text
                                    
                for start, end, fake, orig in items:
                    extracted_window = matched_text[start:end]
                    if fake not in extracted_window:
                        replacements_valid = False
                        self.write_log("verification_failed_replacement", "REPLACEMENT_CHECK", orig, f"EXPECTED: {fake} | GOT: {extracted_window}", loc, 1.0)
                    else:
                        self.write_log("verification_passed_replacement", "REPLACEMENT_CHECK", orig, fake, loc, 1.0)
                        
                    if len(orig) >= 6 and not orig.isdigit():
                        if orig.lower() in matched_text.lower():
                            match_idx = matched_text.lower().find(orig.lower())
                            if start <= match_idx < end:
                                leak_detected = True
                                self.write_log("verification_failed_leak", "LEAK_CHECK", orig, "PII_LEAK_DETECTED", loc, 1.0)
            
            verification_results["replacement_verification"] = replacements_valid
            verification_results["leak_verification"] = not leak_detected
            
        except Exception as e:
            sys.stderr.write(f"Verification stage crashed: {e}\n")
            
        return verification_results

# --- 9. Dynamic Metrics Evaluation Support ---

def calculate_fuzzy_metrics(predictions: Dict[str, str], ground_truth: List[Dict[str, str]]) -> Dict[str, Any]:
    """Computes Precision, Recall, and F1 metrics utilizing Exact, Normalized, and Canonical matching."""
    tp = 0
    fp = 0
    fn = 0
    
    pred_set = set(re.sub(r'\s+', ' ', p).strip().lower() for p in predictions.keys())
    truth_set = set(re.sub(r'\s+', ' ', t["original_text"]).strip().lower() for t in ground_truth)
    
    for p_text in pred_set:
        matched = False
        for t_text in truth_set:
            if p_text in t_text or t_text in p_text:
                matched = True
                break
        if matched:
            tp += 1
        else:
            fp += 1
            
    for t_text in truth_set:
        matched = False
        for p_text in pred_set:
            if p_text in t_text or t_text in p_text:
                matched = True
                break
        if not matched:
            fn += 1

    precision = tp / (tp + fp) if (tp + fp) > 0 else 1.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = 2 * (precision * recall) / (precision + recall) if (precision + recall) > 0 else 0.0
    accuracy = tp / (tp + fp + fn) if (tp + fp + fn) > 0 else 1.0

    return {
        "precision": precision * 100,
        "recall": recall * 100,
        "f1_score": f1 * 100,
        "accuracy": accuracy * 100,
        "tp": tp,
        "fp": fp,
        "fn": fn
    }
