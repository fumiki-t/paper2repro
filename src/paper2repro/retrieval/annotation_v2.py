"""Detailed, offline annotations. Field names follow the supplied v2 schema."""

from collections.abc import Iterable
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, PositiveInt, model_validator

from paper2repro.retrieval.evaluation import EvaluationQuery


def unique(values: Iterable[str], field: str) -> None:
    seen = set()
    for value in values:
        if value in seen:
            raise ValueError(f"duplicate {field}: {value!r}")
        seen.add(value)


Identifier = Annotated[str, AfterValidator(EvaluationQuery.validate_text)]
Sha = Annotated[str, Field(pattern=r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")]


class Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Paper(Record):
    source_id: Identifier
    title: str
    original_url: str
    local_filename: str
    pdf_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    pdf_page_count: PositiveInt
    page_numbering: str
    version_note: str


class Repository(Record):
    source_id: Identifier
    url: str
    commit_sha: Sha | None
    indexing_revision_status: Literal["not_pinned", "pinned"]
    codebase_scope_note: str

    @model_validator(mode="after")
    def check_pin(self) -> Self:
        if (self.commit_sha is None) != (self.indexing_revision_status == "not_pinned"):
            raise ValueError("commit_sha and indexing_revision_status disagree")
        return self


class Sources(Record):
    papers: list[Paper] = Field(min_length=1)
    repositories: list[Repository] = Field(min_length=1)


class Locator(Record):
    pdf_page_1_based: PositiveInt
    table_label: str | None
    row_label: str | None
    column_label: str | None


class Verification(Record):
    location_checked: bool
    value_seen_on_page: bool
    exact_excerpt_matched: bool | None
    semantic_support_human_reviewed: bool


class PaperCitation(Record):
    evidence_id: Identifier
    source_id: Identifier
    kind: Literal["table_cell", "text_quote", "figure", "appendix", "other"]
    locator: Locator
    source_value: str | None
    verbatim_excerpt: str | None
    verification: Verification
    legacy_locator: dict | None

    @model_validator(mode="after")
    def check_verification(self) -> Self:
        if self.verification.exact_excerpt_matched and not (self.verbatim_excerpt or "").strip():
            raise ValueError("exact_excerpt_matched requires a verbatim excerpt")
        return self


class Span(Record):
    source_excerpt: str | None
    start_line: PositiveInt | None
    end_line: PositiveInt | None
    verification_status: Literal["pending", "exact_match", "unverified", "not_applicable"]

    @model_validator(mode="after")
    def check_span(self) -> Self:
        if (self.start_line is None) != (self.end_line is None):
            raise ValueError("provide both line numbers or neither")
        if self.start_line is not None and self.end_line < self.start_line:
            raise ValueError("end_line precedes start_line")
        if self.verification_status == "exact_match" and not (self.source_excerpt or "").strip():
            raise ValueError("exact_match requires a nonblank source_excerpt")
        return self


Role = Literal[
    "model",
    "dataset",
    "preprocessing",
    "configuration",
    "training",
    "inference",
    "evaluation",
    "checkpoint",
    "environment",
    "documentation",
    "other",
]


class Candidate(Record):
    path: str
    relevance: Literal["direct", "context", "irrelevant", "uncertain"]
    roles: list[Role]
    justification: str
    evidence_spans: list[Span]
    review_state: Literal["not_reviewed", "approved", "rejected", "needs_review"]
    annotator: str | None = None
    reviewer: str | None = None
    notes: str = ""

    @model_validator(mode="after")
    def check_candidate(self) -> Self:
        unique(self.roles, "role")
        if self.review_state in {"approved", "rejected"} and not (self.reviewer or "").strip():
            raise ValueError("decided candidate needs a reviewer")
        return self


class EvidenceGroup(Record):
    group_id: Identifier
    description: str
    logic: Literal["all", "any"]
    candidate_paths: list[str] = Field(min_length=1)


class Labeling(Record):
    status: Literal["not_started", "in_progress", "needs_review", "complete"]
    coverage_assessment: Literal["unassessed", "partial", "complete", "uncertain"]
    completeness_reviewed: bool
    reviewer: str | None
    reviewed_at: str | None

    @model_validator(mode="after")
    def check_review(self) -> Self:
        if self.completeness_reviewed and not (
            (self.reviewer or "").strip() and (self.reviewed_at or "").strip()
        ):
            raise ValueError("completeness review needs reviewer and reviewed_at")
        if self.status == "not_started" and (
            self.completeness_reviewed or self.coverage_assessment != "unassessed"
        ):
            raise ValueError("not_started conflicts with coverage review")
        return self


class AnnotatedClaim(Record):
    claim_id: Identifier
    statement: Annotated[str, Field(min_length=1)]
    dataset: str | None
    metric: str
    reported_value: str
    category: str
    conditions: str | None
    comparison: dict | None
    paper_evidence: list[PaperCitation] = Field(min_length=1)
    repository_source_id: Identifier
    repository_evidence: list[Candidate]
    evidence_groups: list[EvidenceGroup]
    labeling: Labeling
    provenance: dict

    @model_validator(mode="after")
    def check_candidates(self) -> Self:
        paths = [item.path for item in self.repository_evidence]
        EvaluationQuery.validate_relevant_paths(paths)
        if self.labeling.status == "not_started" and paths:
            raise ValueError("not_started claim already has candidates")
        unique((group.group_id for group in self.evidence_groups), "group_id")
        for group in self.evidence_groups:
            unique(group.candidate_paths, "group path")
            if set(group.candidate_paths).difference(paths):
                raise ValueError(f"{group.group_id} refers to an unknown candidate")
        return self


class AnnotationSet(Record):
    schema_version: Literal[2]
    dataset_id: Identifier
    dataset_purpose: str
    provenance: dict
    sources: Sources
    annotation_policy: dict
    claims: list[AnnotatedClaim] = Field(min_length=1)

    @model_validator(mode="after")
    def check_references(self) -> Self:
        unique(
            (src.source_id for src in [*self.sources.papers, *self.sources.repositories]),
            "source_id",
        )
        unique((claim.claim_id for claim in self.claims), "claim_id")
        unique(
            (ev.evidence_id for claim in self.claims for ev in claim.paper_evidence), "evidence_id"
        )
        page_counts = {p.source_id: p.pdf_page_count for p in self.sources.papers}
        repositories = {repo.source_id for repo in self.sources.repositories}
        for claim in self.claims:
            if claim.repository_source_id not in repositories:
                raise ValueError(f"{claim.claim_id}: unknown repository_source_id")
            for ev in claim.paper_evidence:
                if ev.source_id not in page_counts:
                    raise ValueError(f"{ev.evidence_id}: unknown paper source_id")
                if ev.locator.pdf_page_1_based > page_counts[ev.source_id]:
                    raise ValueError(f"{ev.evidence_id}: page exceeds source PDF page count")
        return self
