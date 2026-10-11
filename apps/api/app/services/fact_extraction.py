import hashlib
import json
import re
import time
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import (
    DEFAULT_PROFILE_ID,
    CareerFact,
    CareerFactEvidence,
    CareerFactReviewStatus,
    CareerFactSourceType,
    CareerFactType,
    Evidence,
    EvidenceKind,
    ExtractionConfidence,
    ExtractionRunStatus,
    FactEvidenceSupportType,
    FactExtractionRun,
    Material,
    MaterialKind,
    MaterialVersion,
)
from app.providers.moonshot import (
    PROMPT_VERSION,
    SCHEMA_VERSION,
    ExtractedEvidenceLink,
    ExtractedFact,
    ProviderError,
    extract_candidate_facts,
)
from app.schemas.career_facts import FactEvidenceInput
from app.services.career_facts import create_candidate_fact

MAX_EVIDENCE_PER_BATCH = 10
MAX_BATCH_CHARS = 8_000
_BULLET_PREFIX = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)")
_CONFIDENCE_ORDER = {
    ExtractionConfidence.LOW: 0,
    ExtractionConfidence.MEDIUM: 1,
    ExtractionConfidence.HIGH: 2,
}


class MaterialVersionNotFoundError(Exception):
    pass


def _batches(evidence: list[Evidence], *, material_kind: MaterialKind) -> list[list[dict]]:
    result: list[list[dict]] = []
    current: list[dict] = []
    size = 0
    for item in evidence:
        payload = {
            "evidence_id": str(item.id),
            "material_kind": material_kind.value,
            "kind": item.kind.value,
            "heading_path": item.locator_json.get("heading_path", []),
            "text": item.text,
        }
        if current and (
            len(current) >= MAX_EVIDENCE_PER_BATCH or size + len(item.text) > MAX_BATCH_CHARS
        ):
            result.append(current)
            current, size = [], 0
        current.append(payload)
        size += len(item.text)
    if current:
        result.append(current)
    return result


def _hash(batches: list[list[dict]]) -> str:
    raw = json.dumps(batches, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _normalize_extracted_facts(
    batch: list[dict], facts: list[ExtractedFact]
) -> list[ExtractedFact]:
    """Keep a resume bullet as one complete CareerFact.

    Resume bullets are mandatory facts: this layer both merges provider fragments
    and recovers omitted bullets from their exact source text. For other material
    kinds, the provider still decides whether a bullet contains a career fact.
    Paragraph facts keep the model-selected semantic granularity.
    """
    source_by_id = {item["evidence_id"]: item for item in batch}
    bullet_facts: dict[str, list[ExtractedFact]] = {}
    paragraph_facts: list[ExtractedFact] = []

    for fact in facts:
        bullet_ids = [
            link.evidence_id
            for link in fact.evidence
            if source_by_id.get(link.evidence_id, {}).get("kind") == EvidenceKind.BULLET.value
        ]
        if bullet_ids:
            for evidence_id in dict.fromkeys(bullet_ids):
                bullet_facts.setdefault(evidence_id, []).append(fact)
            continue
        paragraph_facts.append(fact)

    normalized: list[ExtractedFact] = []
    for source in batch:
        evidence_id = source["evidence_id"]
        candidates = bullet_facts.get(evidence_id)
        is_resume_bullet = (
            source.get("material_kind") == MaterialKind.RESUME.value
            and source.get("kind") == EvidenceKind.BULLET.value
        )
        if not candidates and not is_resume_bullet:
            continue
        if candidates:
            fact_type = candidates[0].fact_type
            confidence = min(
                (item.extraction_confidence for item in candidates),
                key=_CONFIDENCE_ORDER.__getitem__,
            )
        else:
            fact_type = _fallback_resume_fact_type(source)
            confidence = ExtractionConfidence.MEDIUM
        statement = _BULLET_PREFIX.sub("", source["text"], count=1).strip()
        if not statement:
            continue
        normalized.append(
            ExtractedFact(
                fact_type=fact_type,
                statement=statement,
                evidence=[
                    ExtractedEvidenceLink(
                        evidence_id=evidence_id,
                        support_type=FactEvidenceSupportType.DIRECT,
                    )
                ],
                extraction_confidence=confidence,
            )
        )

    normalized.extend(paragraph_facts)
    return normalized


def _fallback_resume_fact_type(source: dict) -> CareerFactType:
    context = " ".join(source.get("heading_path", []))
    text = _BULLET_PREFIX.sub("", source.get("text", ""), count=1).strip()
    if any(word in context for word in ("技能", "能力", "技术")) or text.startswith(
        ("熟悉", "掌握", "了解")
    ):
        return CareerFactType.SKILL
    if any(word in context for word in ("教育", "学历")):
        return CareerFactType.EDUCATION
    if "项目" in context:
        return CareerFactType.PROJECT
    if any(word in context for word in ("工作", "实习", "经历")):
        return CareerFactType.EXPERIENCE
    if any(word in context for word in ("证书", "认证")):
        return CareerFactType.CERTIFICATION
    if any(word in context for word in ("论文", "发表")):
        return CareerFactType.PUBLICATION
    return CareerFactType.PROJECT


def _confirmed_fact_keys(session: Session, *, material_version_id: UUID) -> set[tuple[str, str]]:
    rows = session.execute(
        select(CareerFact.statement, CareerFactEvidence.evidence_id)
        .join(
            CareerFactEvidence,
            CareerFactEvidence.career_fact_id == CareerFact.id,
        )
        .join(Evidence, Evidence.id == CareerFactEvidence.evidence_id)
        .where(
            Evidence.material_version_id == material_version_id,
            CareerFact.review_status.in_(
                (
                    CareerFactReviewStatus.CONFIRMED,
                    CareerFactReviewStatus.EDITED_CONFIRMED,
                )
            ),
            CareerFact.enabled.is_(True),
        )
    )
    return {(str(evidence_id), statement.strip()) for statement, evidence_id in rows}


def _supersede_prior_candidates(
    session: Session, *, material_version_id: UUID, current_run_id: UUID
) -> None:
    """Hide only unreviewed candidates produced by older extraction versions."""
    prior = list(
        session.scalars(
            select(CareerFact)
            .join(
                CareerFactEvidence,
                CareerFactEvidence.career_fact_id == CareerFact.id,
            )
            .join(Evidence, Evidence.id == CareerFactEvidence.evidence_id)
            .where(
                Evidence.material_version_id == material_version_id,
                CareerFact.extraction_run_id.is_not(None),
                CareerFact.extraction_run_id != current_run_id,
                CareerFact.source_type == CareerFactSourceType.MATERIAL_EXTRACTION,
                CareerFact.review_status == CareerFactReviewStatus.CANDIDATE,
                CareerFact.enabled.is_(True),
            )
            .distinct()
        )
    )
    for fact in prior:
        fact.enabled = False
        fact.revision += 1
        fact.attributes_json = {
            **fact.attributes_json,
            "superseded_by_extraction_run_id": str(current_run_id),
        }


def _run_candidates(session: Session, run: FactExtractionRun) -> list[CareerFact]:
    return list(session.scalars(select(CareerFact).where(CareerFact.extraction_run_id == run.id)))


def extract_for_material_version(
    session: Session, material_version_id: UUID
) -> tuple[FactExtractionRun, list[CareerFact]]:
    version = session.scalar(
        select(MaterialVersion).where(
            MaterialVersion.id == material_version_id,
            MaterialVersion.profile_id == DEFAULT_PROFILE_ID,
        )
    )
    if version is None:
        raise MaterialVersionNotFoundError
    material = session.scalar(
        select(Material).where(
            Material.id == version.material_id,
            Material.profile_id == DEFAULT_PROFILE_ID,
        )
    )
    if material is None:
        raise MaterialVersionNotFoundError
    evidence = list(
        session.scalars(
            select(Evidence)
            .where(
                Evidence.profile_id == DEFAULT_PROFILE_ID,
                Evidence.material_version_id == version.id,
                Evidence.enabled.is_(True),
            )
            .order_by(Evidence.created_at, Evidence.id)
        )
    )
    batches = _batches(evidence, material_kind=material.kind)
    if not batches:
        raise ValueError("该材料版本没有已启用的证据片段。")
    input_hash = _hash(batches)
    run = session.scalar(
        select(FactExtractionRun).where(
            FactExtractionRun.material_version_id == version.id,
            FactExtractionRun.input_hash == input_hash,
            FactExtractionRun.provider == settings.llm_provider,
            FactExtractionRun.model == settings.moonshot_model,
            FactExtractionRun.prompt_version == PROMPT_VERSION,
            FactExtractionRun.schema_version == SCHEMA_VERSION,
        )
    )
    if run is None:
        run = FactExtractionRun(
            id=uuid4(),
            profile_id=DEFAULT_PROFILE_ID,
            material_version_id=version.id,
            input_hash=input_hash,
            provider=settings.llm_provider,
            model=settings.moonshot_model,
            prompt_version=PROMPT_VERSION,
            schema_version=SCHEMA_VERSION,
            evidence_batches_json=batches,
            completed_batch_indexes=[],
            status=ExtractionRunStatus.RUNNING,
        )
        session.add(run)
        session.flush()
    if run.status == ExtractionRunStatus.SUCCEEDED:
        return run, _run_candidates(session, run)

    completed = set(run.completed_batch_indexes)
    confirmed_keys = _confirmed_fact_keys(
        session,
        material_version_id=version.id,
    )
    started = time.perf_counter()
    for index, batch in enumerate(run.evidence_batches_json):
        if index in completed:
            continue
        try:
            result = extract_candidate_facts(batch)
        except ProviderError as exc:
            run.status = (
                ExtractionRunStatus.PARTIAL_FAILED if completed else ExtractionRunStatus.FAILED
            )
            run.error_code = exc.code
            run.latency_ms = round((time.perf_counter() - started) * 1000)
            session.flush()
            return run, _run_candidates(session, run)
        allowed_ids = {item["evidence_id"] for item in batch}
        seen: set[tuple[str, str]] = set()
        normalized_facts = _normalize_extracted_facts(batch, result.output.facts)
        bullet_ids = {
            item["evidence_id"] for item in batch if item["kind"] == EvidenceKind.BULLET.value
        }
        for fact in normalized_facts:
            links = [
                FactEvidenceInput(evidence_id=link.evidence_id, support_type=link.support_type)
                for link in fact.evidence
            ]
            if any(str(link.evidence_id) not in allowed_ids for link in links):
                continue
            dedupe_key = (fact.fact_type.value, fact.statement.strip())
            if dedupe_key in seen:
                continue
            if any(
                (link.evidence_id, fact.statement.strip()) in confirmed_keys
                for link in fact.evidence
            ):
                continue
            seen.add(dedupe_key)
            create_candidate_fact(
                session,
                fact_type=fact.fact_type,
                statement=fact.statement,
                attributes_json={
                    "extraction_granularity": (
                        "source_bullet"
                        if any(link.evidence_id in bullet_ids for link in fact.evidence)
                        else "semantic_fact"
                    )
                },
                links=links,
                extraction_run_id=run.id,
                extraction_confidence=fact.extraction_confidence,
            )
        completed.add(index)
        run.completed_batch_indexes = sorted(completed)
        run.input_tokens = (run.input_tokens or 0) + (result.input_tokens or 0)
        run.output_tokens = (run.output_tokens or 0) + (result.output_tokens or 0)
        session.flush()
    run.status = ExtractionRunStatus.SUCCEEDED
    run.error_code = None
    run.latency_ms = round((time.perf_counter() - started) * 1000)
    run.completed_at = datetime.now(UTC)
    _supersede_prior_candidates(
        session,
        material_version_id=version.id,
        current_run_id=run.id,
    )
    session.flush()
    return run, _run_candidates(session, run)
