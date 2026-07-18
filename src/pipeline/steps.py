"""
Pipeline processing steps.
Each step implements a self-contained execution boundary operating on PipelineState.
"""

from abc import ABC, abstractmethod
from pathlib import Path
from src.core.state import PipelineState
from src.config.settings import AppSettings

# Loader & Ingestion
from src.loader.loader import ILoader, LocalFileLoader
# Normalizer
from src.core.normalizer import DocumentNormalizer
# OCR Engine
from src.ocr.ocr import IOCREngine, RapidOCREngine
# Detectors
from src.detector.base import IPIIDetector
from src.detector.regex import RegexPIIDetector
from src.detector.presidio import PresidioPIIDetector
from src.detector.gliner import GlinerPIIDetector
from src.detector.context import ContextPIIDetector
from src.detector.orchestrator import DetectionOrchestrator
# Resolvers
from src.resolver.entity_resolver import EntityResolver
# Mappers
from src.mapper.mapper import Mapper
# Redactors
from src.redactor.text_redactor import TextRedactor
from src.redactor.image_redactor import ImageRedactor
# Validators
from src.validator.validator import SafetyValidator
# Renderers
from src.renderer.renderer import DocxRenderer

# System Utils
from src.utils.logging import get_logger
from src.utils.exceptions import LoaderError, ParserError, NormalizerError, OCRError, DetectorError, ResolverError, MapperError, RedactorError, ValidationError, RendererError
from src.utils.metrics_collector import track_step_performance
from src.core.models import UnifiedDocument, UnifiedPage, UnifiedBlock, BlockType, MappingTable


class IPipelineStep(ABC):
    """Abstract base class representing a single stage in the document redaction pipeline."""

    @abstractmethod
    def execute(self, state: PipelineState, config: AppSettings) -> None:
        """Executes the step logic, updating the PipelineState container in-place.

        Args:
            state: Shared PipelineState container.
            config: Read-only AppSettings configurations.
        """
        pass


class LoaderStep(IPipelineStep):
    """Pipeline step managing raw document ingestion and MIME verification."""

    def __init__(self, loader: ILoader | None = None) -> None:
        """Initializes the LoaderStep with an optional custom loader.

        Args:
            loader: Custom ILoader instance (dependency injection).
        """
        self._loader = loader

    def execute(self, state: PipelineState, config: AppSettings) -> None:
        """Runs the file ingestion step.

        Args:
            state: PipelineState container.
            config: AppSettings configurations.
        """
        loader = self._loader or LocalFileLoader(config.allowed_extensions)
        with track_step_performance(state, "loader"):
            state.raw_source = loader.load(state.input_path)


class ParserStep(IPipelineStep):
    """Pipeline step managing layout parsing of ingested raw sources."""

    def __init__(self, parser: Any = None) -> None:
        """Initializes the ParserStep with an optional custom parser.

        Args:
            parser: Custom IDocumentParser instance (dependency injection).
        """
        self._parser = parser

    def execute(self, state: PipelineState, config: AppSettings) -> None:
        """Runs layout parsing on the loaded source document.

        Args:
            state: PipelineState container.
            config: AppSettings configurations.
        """
        if state.raw_source is None:
            raise ParserError("Loader step must run before Parser step. raw_source is missing.")

        # Delay import to avoid initial circular import dependency errors
        from src.parser.parser import DoclingParser
        parser = self._parser or DoclingParser()

        with track_step_performance(state, "parser"):
            import inspect
            try:
                sig = inspect.signature(parser.parse)
                has_state_param = "state" in sig.parameters
            except Exception:
                has_state_param = False

            if has_state_param:
                state.document = parser.parse(state.raw_source, state=state)
            else:
                state.document = parser.parse(state.raw_source)


class NormalizerStep(IPipelineStep):
    """Pipeline step applying Unicode NFKC normalization and cleanups."""

    def __init__(self, normalizer: DocumentNormalizer | None = None) -> None:
        """Initializes the NormalizerStep.

        Args:
            normalizer: Custom DocumentNormalizer instance (dependency injection).
        """
        self._normalizer = normalizer or DocumentNormalizer()

    def execute(self, state: PipelineState, config: AppSettings) -> None:
        """Runs text normalization over the parsed UDM.

        Args:
            state: PipelineState container.
            config: AppSettings configurations.
        """
        if state.document is None:
            raise NormalizerError("Parser step must run before Normalizer step.")

        with track_step_performance(state, "normalizer"):
            state.normalized_document = self._normalizer.normalize(state.document)


class OCRStep(IPipelineStep):
    """Pipeline step running lazy OCR segmentation over embedded image blocks."""

    def __init__(self, ocr_engine: IOCREngine | None = None) -> None:
        """Initializes the OCRStep.

        Args:
            ocr_engine: Custom IOCREngine instance (dependency injection).
        """
        self._ocr_engine = ocr_engine or RapidOCREngine()

    def execute(self, state: PipelineState, config: AppSettings) -> None:
        """Invokes OCR text extraction for visual layout elements.

        Args:
            state: PipelineState container.
            config: AppSettings configurations.
        """
        if state.normalized_document is None:
            raise OCRError("Normalizer step must run before OCR step.")

        doc = state.normalized_document
        updated_pages = []
        image_idx = 0

        with track_step_performance(state, "ocr"):
            for page in doc.pages:
                updated_blocks = []
                for block in page.blocks:
                    if block.type == BlockType.IMAGE and block.raw_bytes:
                        state.metrics.images_processed_count += 1
                        # Perform lazy character segmentation on picture block
                        ocr_tokens = self._ocr_engine.extract_text_tokens(block.raw_bytes, image_idx)
                        image_idx += 1
                        
                        # Add segmented tokens directly to the image block
                        updated_blocks.append(UnifiedBlock(
                            type=block.type,
                            bbox=block.bbox,
                            text=block.text,
                            tokens=ocr_tokens,
                            raw_bytes=block.raw_bytes,
                            mime_type=block.mime_type
                        ))
                    else:
                        updated_blocks.append(block)

                updated_pages.append(UnifiedPage(
                    page_index=page.page_index,
                    dimensions=page.dimensions,
                    blocks=tuple(updated_blocks)
                ))

            state.normalized_document = UnifiedDocument(
                metadata=doc.metadata,
                pages=tuple(updated_pages)
            )


class DetectionStep(IPipelineStep):
    """Pipeline step managing candidate PII extraction via multi-model scans."""

    def __init__(self, orchestrator: DetectionOrchestrator | None = None) -> None:
        """Initializes the DetectionStep.

        Args:
            orchestrator: Custom orchestrator instance (dependency injection).
        """
        self._orchestrator = orchestrator

    def execute(self, state: PipelineState, config: AppSettings) -> None:
        """Invokes detectors and pools candidate spans.

        Args:
            state: PipelineState container.
            config: AppSettings configurations.
        """
        if state.normalized_document is None:
            raise DetectorError("OCR step must run before Detection step.")

        # Lazy initialize default engines if none is injected
        if not self._orchestrator:
            detectors = [
                RegexPIIDetector(),
                PresidioPIIDetector(),
                GlinerPIIDetector(),
                ContextPIIDetector()
            ]
            self._orchestrator = DetectionOrchestrator(detectors)

        with track_step_performance(state, "detector"):
            state.detected_entities = self._orchestrator.run(state.normalized_document, config)
            state.metrics.entities_detected = len(state.detected_entities)


class ResolutionStep(IPipelineStep):
    """Pipeline step resolving overlapping spans and variant clusters."""

    def __init__(self, resolver: EntityResolver | None = None) -> None:
        """Initializes the ResolutionStep.

        Args:
            resolver: Custom EntityResolver instance (dependency injection).
        """
        self._resolver = resolver

    def execute(self, state: PipelineState, config: AppSettings) -> None:
        """Runs variant clustering and fusions over candidate spans.

        Args:
            state: PipelineState container.
            config: AppSettings configurations.
        """
        if state.normalized_document is None:
            raise ResolverError("Detection step must run before Resolution step.")

        resolver = self._resolver or EntityResolver(config)

        # Reconstruct full text representing document content for context scans
        texts = []
        for page in state.normalized_document.pages:
            for block in page.blocks:
                texts.append(block.text)
        doc_text = "\n".join(texts)

        with track_step_performance(state, "resolver"):
            state.resolved_entities = resolver.resolve(doc_text, state.detected_entities)


class MappingStep(IPipelineStep):
    """Pipeline step managing replacements table calculations."""

    def __init__(self, mapper: Mapper | None = None) -> None:
        """Initializes the MappingStep.

        Args:
            mapper: Custom Mapper instance (dependency injection).
        """
        self._mapper = mapper

    def execute(self, state: PipelineState, config: AppSettings) -> None:
        """Builds deterministic replacement tables.

        Args:
            state: PipelineState container.
            config: AppSettings configurations.
        """
        if not state.resolved_entities:
            # If no entities detected, construct an empty mapping table
            state.mapping_table = MappingTable()
            return

        mapper = self._mapper or Mapper(config)

        with track_step_performance(state, "mapper"):
            state.mapping_table = mapper.build_mapping_table(state.resolved_entities)


class RedactionStep(IPipelineStep):
    """Pipeline step executing UDM text and media redactions."""

    def __init__(self, text_redactor: TextRedactor | None = None, 
                 image_redactor: ImageRedactor | None = None) -> None:
        """Initializes the RedactionStep.

        Args:
            text_redactor: Custom TextRedactor (dependency injection).
            image_redactor: Custom ImageRedactor (dependency injection).
        """
        self._text_redactor = text_redactor or TextRedactor()
        self._image_redactor = image_redactor or ImageRedactor()

    def execute(self, state: PipelineState, config: AppSettings) -> None:
        """Applies replacements to text and image blocks in the UDM tree.

        Args:
            state: PipelineState container.
            config: AppSettings configurations.
        """
        if state.normalized_document is None or state.mapping_table is None:
            raise RedactorError("Mapping step must run before Redaction step.")

        with track_step_performance(state, "redactor"):
            # 1. Redact UDM text tokens using character offsets
            redacted_doc, transformations = self._text_redactor.redact(state.normalized_document, state.mapping_table)
            # 2. Redact UDM image raw bytes
            state.redacted_document = self._image_redactor.redact(redacted_doc, state.mapping_table)
            state.transformations = transformations


class ValidationStep(IPipelineStep):
    """Pipeline step running post-redaction safety checks."""

    def __init__(self, validator: SafetyValidator | None = None) -> None:
        """Initializes the ValidationStep.

        Args:
            validator: Custom SafetyValidator instance (dependency injection).
        """
        self._validator = validator or SafetyValidator()

    def execute(self, state: PipelineState, config: AppSettings) -> None:
        """Verifies redact outputs against security checks.

        Args:
            state: PipelineState container.
            config: AppSettings configurations.
        """
        if state.document is None or state.redacted_document is None or state.mapping_table is None:
            raise ValidationError("Redaction step must run before Validation step.")

        with track_step_performance(state, "validator"):
            validation_errors = self._validator.validate(
                state.document, 
                state.redacted_document, 
                state.mapping_table,
                state.transformations
            )
            # Export structured validation audit information to the output directory
            import json
            audit_file = state.output_dir / "validation_audit.json"
            state.output_dir.mkdir(parents=True, exist_ok=True)
            with open(audit_file, "w", encoding="utf-8") as f:
                json.dump({
                    "success": len(validation_errors) == 0,
                    "errors_count": len(validation_errors),
                    "errors": validation_errors
                }, f, indent=4)
                
            logger = get_logger()
            if validation_errors:
                logger.warning(
                    "SafetyValidator detected %d potential PII leaks. "
                    "Detailed audit report exported to: %s", 
                    len(validation_errors), audit_file
                )
            else:
                logger.info("SafetyValidator completed: 0 PII leaks detected.")


class ExportStep(IPipelineStep):
    """Pipeline step rendering redacted documents into output files."""

    def __init__(self, renderer: DocxRenderer | None = None) -> None:
        """Initializes the ExportStep.

        Args:
            renderer: Custom DocxRenderer instance (dependency injection).
        """
        self._renderer = renderer or DocxRenderer()

    def execute(self, state: PipelineState, config: AppSettings) -> None:
        """Saves output format targets to filesystem.

        Args:
            state: PipelineState container.
            config: AppSettings configurations.
        """
        if state.redacted_document is None or state.mapping_table is None:
            raise RendererError("Validation step must run before Export step.")

        with track_step_performance(state, "exporter"):
            # Ensure output file is always a valid .docx document as requested
            out_filename = state.input_path.stem + "_redacted.docx"
            dst_path = state.output_dir / out_filename
            
            if state.input_path.suffix.lower() == ".docx":
                self._renderer.render(
                    original_path=state.input_path,
                    output_path=dst_path,
                    redacted_udm=state.redacted_document,
                    mapping_table=state.mapping_table,
                    transformations=state.transformations
                )
            else:
                # Render a new valid DOCX document from UDM block elements
                from docx import Document as DocxDocument
                doc = DocxDocument()
                doc.add_heading(f"Redacted Document - {state.input_path.name}", 0)
                for page in state.redacted_document.pages:
                    for block in page.blocks:
                        if block.text and block.text.strip() and block.text != "[IMAGE]":
                            doc.add_paragraph(block.text)
                dst_path.parent.mkdir(parents=True, exist_ok=True)
                doc.save(dst_path)
            
            # Map metric total counts
            state.metrics.entities_redacted = len(state.mapping_table.entries)


class EvaluationStep(IPipelineStep):
    """Pipeline step computing precision, recall, and audit metrics against ground truth."""

    def _get_llm_ground_truth(self, doc_text: str, api_key: str, model: str) -> list[tuple[str, str]]:
        """Uses LLM as a judge to extract baseline PII ground truth from custom documents."""
        logger = get_logger()
        logger.info("Querying OpenAI for dynamic evaluation ground-truth baseline")
        
        # Limit text length to optimize token usage and prevent timeouts
        sample_text = doc_text[:12000]
        
        system_msg = (
            "You are an expert data privacy auditor.\n"
            "Given the text of a document, identify all sensitive PII values present in the text.\n"
            "For each sensitive PII, classify its correct type as one of:\n"
            "'PERSON', 'EMAIL', 'PHONE', 'ADDRESS', 'COMPANY', 'DATE', 'PAN', 'AADHAAR', 'DIN', 'CIN', 'GSTIN', 'SSN'.\n"
            "Do not include generic titles (like 'Director', 'B.Tech', 'Student'), common dictionary words, or layout headers.\n"
            "Only return actual sensitive occurrences of names, company titles, dates of birth, emails, or IDs.\n"
            "Respond strictly in JSON format:\n"
            "{\n"
            "  \"entities\": [\n"
            "    {\"type\": \"<type>\", \"text\": \"<exact_text_value>\"}\n"
            "  ]\n"
            "}"
        )
        
        try:
            import requests
            import json
            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}"
            }
            payload = {
                "model": model,
                "messages": [
                    {"role": "system", "content": system_msg},
                    {"role": "user", "content": sample_text}
                ],
                "response_format": {"type": "json_object"},
                "temperature": 0.0
            }
            response = requests.post(
                "https://api.openai.com/v1/chat/completions",
                headers=headers,
                json=payload,
                timeout=60.0
            )
            response.raise_for_status()
            data = response.json()
            content = data["choices"][0]["message"]["content"] or ""
            parsed = json.loads(content)
            entities = parsed.get("entities", [])
            return [(item.get("type", "").upper(), item.get("text", "")) for item in entities]
        except Exception as e:
            logger.error("Failed to query OpenAI for dynamic ground-truth: %s", e)
            return []

    def execute(self, state: PipelineState, config: AppSettings) -> None:
        """Runs the evaluation calculations and writes the metrics report."""
        import os
        import json
        from src.evaluation.metrics import Evaluator
        from src.core.models import PIIEntity
        
        logger = get_logger()
        logger.info("Running evaluation engine step")
        
        # 1. Convert resolved entities to flat prediction spans
        predictions = []
        if state.resolved_entities:
            for item in state.resolved_entities:
                for span in item.spans:
                    predictions.append(span)
                    
        # 2. Determine ground truth dynamically
        gt_data = []

        # Path A: Inline annotations parsed by parser and stored on state
        if hasattr(state, "ground_truth") and state.ground_truth:
            gt_data = state.ground_truth
            logger.info("Evaluation: Using %d inline annotations as ground truth", len(gt_data))

        # Path B: Sidecar JSON file (e.g. document_name_gt.json)
        if not gt_data:
            input_path = Path(state.input_path)
            sidecar_gt_file = input_path.parent / f"{input_path.stem}_gt.json"
            if sidecar_gt_file.exists():
                logger.info("Evaluation: Loading sidecar ground truth file %s", sidecar_gt_file)
                try:
                    loaded = json.loads(sidecar_gt_file.read_text(encoding="utf-8"))
                    # Support both list of lists and {"entities": [{"type": "...", "text": "..."}]}
                    if isinstance(loaded, dict) and "entities" in loaded:
                        for entry in loaded["entities"]:
                            if "type" in entry and "text" in entry:
                                gt_data.append((entry["type"].upper(), entry["text"]))
                    elif isinstance(loaded, list):
                        for entry in loaded:
                            if isinstance(entry, (list, tuple)) and len(entry) >= 2:
                                gt_data.append((entry[0].upper(), entry[1]))
                except Exception as ex:
                    logger.error("Failed to load sidecar ground truth: %s", ex)

        # Path C: Standard prospectus hardcoded fallback
        if not gt_data:
            filename = state.input_path.name.lower()
            is_prospectus = "prospectus" in filename or "herring" in filename
            if is_prospectus:
                logger.info("Evaluation: Loading default Red Herring Prospectus ground-truth baseline")
                gt_data = [
                    # Emails
                    ("EMAIL", "cs.connect@kshinternational.com"),
                    ("EMAIL", "ksh.ipo@nuvama.com"),
                    ("EMAIL", "prakash.boricha@nuvama.com"),
                    ("EMAIL", "siddharth.jadhav@hdfcbank.com"),
                    ("EMAIL", "eric.bacha@hdfcbank.com"),
                    ("EMAIL", "tushar.gavankar@hdfcbank.com"),
                    # Names
                    ("PERSON", "Kushal Hegde"),
                    ("PERSON", "Mugdha Hegde"),
                    ("PERSON", "Avni Zacharia"),
                    ("PERSON", "Aryan Saini"),
                    ("PERSON", "Tristan Bhagat"),
                    ("PERSON", "Ridhi Swaminathan"),
                    ("PERSON", "Dalbir Chandran"),
                    ("PERSON", "Bhavika Sawhney"),
                    ("PERSON", "Jalsa Varkey"),
                    ("PERSON", "Zansi Kara"),
                    ("PERSON", "Irya Bali"),
                    ("PERSON", "Zansi Krishnan"),
                    ("PERSON", "Gopal Dutt"),
                    ("PERSON", "Arya Madan"),
                    ("PERSON", "Anoop Hegde"),
                    ("PERSON", "Pooja Hegde"),
                    ("PERSON", "Sharada Hegde"),
                    ("PERSON", "Prashant Hegde"),
                    # IDs / PANs
                    ("PAN", "BLEKZ9917O"),
                    ("PAN", "EUDLF3303Y"),
                    ("PAN", "MRAZA9458L"),
                    ("PAN", "WRVYZ3730F"),
                    ("PAN", "FFAKQ5831T"),
                    ("PAN", "VIOLL3669G"),
                    ("PAN", "QPKEM7280A"),
                    ("PAN", "ZJLFB3376N"),
                    # Locations
                    ("ADDRESS", "Baner"),
                    ("ADDRESS", "Prabhadevi"),
                    ("ADDRESS", "Ahmednagar"),
                    ("ADDRESS", "Churchgate"),
                    ("ADDRESS", "Taloja"),
                    ("ADDRESS", "Birdewadi"),
                    ("ADDRESS", "Khalumbre"),
                    ("ADDRESS", "Chakan"),
                    ("ADDRESS", "Supa"),
                    ("ADDRESS", "Ahilyanagar"),
                    ("ADDRESS", "Panchvati"),
                    ("ADDRESS", "Pashan"),
                    ("ADDRESS", "Shivajinagar"),
                    ("ADDRESS", "Govindpura"),
                    ("ADDRESS", "Pushpakamal")
                ]

        # Path D: LLM-as-a-judge query
        if not gt_data:
            api_key = config.llm.api_key or os.environ.get("OPENAI_API_KEY")
            if api_key:
                texts = []
                for page in state.normalized_document.pages:
                    for block in page.blocks:
                        texts.append(block.text)
                doc_text = "\n".join(texts)
                gt_data = self._get_llm_ground_truth(doc_text, api_key, config.llm.model)

                
        # If no ground truth available, write N/A report
        if not gt_data:
            logger.info("No ground truth baseline available. Writing N/A report.")
            out_file = state.output_dir / "evaluation_report.md"
            out_file.write_text(
                "# PII Redaction Platform — Evaluation Metrics Report\n\n"
                "## Accuracy & Evaluation Report\n"
                "- **Precision**: N/A\n"
                "- **Recall**: N/A\n"
                "- **F1-Score**: N/A\n\n"
                "> [!NOTE]\n"
                "> No ground truth could be resolved. Configure OPENAI_API_KEY in `.env` for dynamic evaluation.\n",
                encoding="utf-8"
            )
            profile_data = {
                "execution_times_seconds": state.metrics.execution_times,
                "peak_memory_mb": state.metrics.memory_usage_mb,
                "overall_metrics": {
                    "precision": None, "recall": None, "f1_score": None,
                    "consistency_errors": 0, "validation_status": "PASS"
                }
            }
            (state.output_dir / "pipeline_profile.json").write_text(
                json.dumps(profile_data, indent=2), encoding="utf-8")
            return

        # 3. Build ground truth PIIEntity list (simple text-based, no coordinates needed)
        ground_truth = []
        for cat, val in gt_data:
            ground_truth.append(PIIEntity(
                entity_type=cat,
                text=val,
                start_offset=0,
                end_offset=len(val),
                confidence=1.0,
                source_engine="ground_truth",
                page_index=0,
                block_index=0
            ))
            
        # 4. Run text-based evaluation
        evaluator = Evaluator()
        report = evaluator.evaluate(predictions, ground_truth)
        md_text = evaluator.generate_markdown_report(report)
        
        # 5. Append performance, memory, and validation metrics
        time_details = "\n".join(
            f"| Step '{step_name}' | {t_val:.4f} seconds |" 
            for step_name, t_val in state.metrics.execution_times.items()
        )
        mem_details = "\n".join(
            f"| Step '{step_name}' | {m_val:.2f} MB |" 
            for step_name, m_val in state.metrics.memory_usage_mb.items()
        )
        
        # Check mapping consistency
        mapped_names = {}
        consistency_errors = 0
        if state.mapping_table:
            for entry in state.mapping_table.entries:
                if entry.original_text in mapped_names:
                    if mapped_names[entry.original_text] != entry.fake_text:
                        consistency_errors += 1
                else:
                    mapped_names[entry.original_text] = entry.fake_text
                    
        verification_status = "PASS" if not state.errors else "FAIL"
            
        extra_metrics = f"""
## Replacement Consistency Audit
- **Deterministic Consistency**: {"SUCCESS" if consistency_errors == 0 else "FAILED"}
- **Inconsistent Mappings Count**: {consistency_errors}

## Verification Status
- **Post-Redaction Validation Check**: {verification_status}

## Execution Latency Profile
| Pipeline Step Stage | Elapsed Duration |
|:---|:---|
{time_details}

## Memory Usage Profile
| Pipeline Step Stage | Peak RSS Memory |
|:---|:---|
{mem_details}
"""
        full_report_md = md_text + "\n" + extra_metrics
        
        out_file = state.output_dir / "evaluation_report.md"
        out_file.write_text(full_report_md, encoding="utf-8")
        
        # 6. Export pipeline_profile.json
        profile_data = {
            "execution_times_seconds": state.metrics.execution_times,
            "peak_memory_mb": state.metrics.memory_usage_mb,
            "overall_metrics": {
                "precision": report.overall_micro.precision * 100,
                "recall": report.overall_micro.recall * 100,
                "f1_score": report.overall_micro.f1 * 100,
                "consistency_errors": consistency_errors,
                "validation_status": verification_status
            },
            "candidate_lifecycle": {
                "detected": len(state.detected_entities) if state.detected_entities else 0,
                "resolved": len(state.resolved_entities) if state.resolved_entities else 0,
                "mapped_entries": len(state.mapping_table.entries) if state.mapping_table else 0,
                "transformations_applied": len(state.transformations) if state.transformations else 0
            }
        }
        profile_file = state.output_dir / "pipeline_profile.json"
        profile_file.write_text(json.dumps(profile_data, indent=2), encoding="utf-8")
        
        # 7. Export audit log
        audit_lines = [
            "=== PII Redaction Pipeline Audit Log ===",
            f"Input Source: {state.input_path}",
            f"Output Dir: {state.output_dir}",
            f"Validation Status: {verification_status}",
            f"Overall Micro F1 Score: {report.overall_micro.f1 * 100:.2f}%",
            "",
            "--- Execution Timings & Memory ---"
        ]
        for step_name, t_val in state.metrics.execution_times.items():
            m_val = state.metrics.memory_usage_mb.get(step_name, 0.0)
            audit_lines.append(f"Step '{step_name}': Duration = {t_val:.4f}s | Peak Memory = {m_val:.2f} MB")
            
        audit_lines.extend(["", "--- Resolved Entity Candidates & Replacements ---"])
        if state.mapping_table:
            for entry in state.mapping_table.entries:
                audit_lines.append(
                    f"Type: {entry.entity_type} | Original: '{entry.original_text}' -> Fake: '{entry.fake_text}'")
                
        if state.errors:
            audit_lines.extend(["", "--- Verification Warnings ---"])
            for err in state.errors:
                audit_lines.append(f"[WARNING] {err}")
                
        audit_file = state.output_dir / "pipeline_audit.log"
        audit_file.write_text("\n".join(audit_lines), encoding="utf-8")
        
        logger.info(
            "Evaluation Complete -> Precision: %.2f%% | Recall: %.2f%% | F1: %.2f%%",
            report.overall_micro.precision * 100, 
            report.overall_micro.recall * 100, 
            report.overall_micro.f1 * 100
        )


from typing import Any

