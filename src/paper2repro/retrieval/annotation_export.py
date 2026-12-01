"""Check local sources and conditionally project reviewed file labels into evaluator v1."""

import hashlib
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from paper2repro.retrieval.annotation_v2 import (
    AnnotatedClaim,
    AnnotationSet,
    Candidate,
    Paper,
    Repository,
)
from paper2repro.retrieval.evaluation import EvaluationClaim, EvaluationQuery, EvaluationSet


def check_pdf(source: Paper, path: Path | None) -> str:
    if path is None:
        return "pdf_not_provided"
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != source.pdf_sha256:
            return "pdf_hash_mismatch"
        stream.seek(0)
        try:
            page_count = len(PdfReader(stream).pages)
        except PyPdfError:
            return "pdf_unreadable"
        if page_count != source.pdf_page_count:
            return "pdf_page_count_mismatch"
    return "verified"


def _git(root: Path, *args: str) -> bytes:
    result = subprocess.run(
        ["git", "--no-replace-objects", "-c", "core.fsmonitor=false", "-C", str(root), *args],
        capture_output=True,
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_OPTIONAL_LOCKS": "0"},
    )
    if result.returncode:
        raise ValueError(f"Git check failed at {root}: {args[0]}")
    return result.stdout


@dataclass
class Checkout:
    root: Path
    blobs: dict[str, str]


def check_repository(source: Repository, path: Path | None) -> tuple[str, Checkout | None]:
    if source.commit_sha is None:
        return "revision_unpinned", None
    if path is None:
        return "repo_not_provided", None
    root = path.resolve(strict=True)
    if Path(os.fsdecode(_git(root, "rev-parse", "--show-toplevel").rstrip(b"\n"))) != root:
        return "not_checkout_root", None
    if _git(root, "rev-parse", "HEAD").decode().strip() != source.commit_sha:
        return "revision_mismatch", None
    # v1 indexes the filesystem, including untracked and ignored files.
    if _git(
        root,
        "status",
        "--porcelain=v1",
        "--ignored",
        "--untracked-files=all",
        "--ignore-submodules=none",
    ):
        return "checkout_dirty", None
    blobs = {}
    for entry in _git(root, "ls-tree", "-rz", source.commit_sha).split(b"\0"):
        if entry:
            metadata, name = entry.split(b"\t", 1)
            mode, _, oid = metadata.split()
            if mode in {b"100644", b"100755"}:
                blobs[os.fsdecode(name)] = oid.decode()
    return "verified", Checkout(root, blobs)


def check_candidate(candidate: Candidate, checkout: Checkout) -> str:
    """Anchor excerpts in the exact tracked file, optionally within inclusive 1-based lines."""
    path = checkout.root / candidate.path
    if candidate.path not in checkout.blobs or path.resolve() != path or not path.is_file():
        return "path_not_tracked_regular_file"
    if not candidate.evidence_spans:
        return "no_spans"
    blob = _git(checkout.root, "cat-file", "blob", checkout.blobs[candidate.path])
    if path.read_bytes() != blob:
        return "worktree_blob_mismatch"
    try:
        content = blob.decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        return "non_utf8_file"
    lines = content.splitlines(keepends=True)
    for span in candidate.evidence_spans:
        excerpt = (span.source_excerpt or "").replace("\r\n", "\n")
        if not excerpt.strip():
            return "missing_excerpt"
        region = content
        if span.start_line is not None:
            if span.end_line > len(lines):
                return "span_out_of_range"
            region = "".join(lines[span.start_line - 1 : span.end_line])
        if excerpt not in region:
            return "excerpt_mismatch"
    return "anchored"


def review_claim(
    claim: AnnotatedClaim, pdf_checks: dict[str, str], repo_status: str, checkout: Checkout | None
) -> dict:
    """Return common release blockers separately from human sign-off requirements."""
    blockers = []
    gold_blockers = []
    if repo_status != "verified":
        blockers.append(repo_status)
    for ev in claim.paper_evidence:
        if pdf_checks[ev.source_id] != "verified":
            blockers.append(f"{ev.source_id}: {pdf_checks[ev.source_id]}")
        verification = ev.verification
        has_value = bool((ev.source_value or "").strip())
        has_quote = bool((ev.verbatim_excerpt or "").strip())
        if not (
            verification.location_checked
            and (has_value or has_quote)
            and (not has_value or verification.value_seen_on_page)
            and (not has_quote or verification.exact_excerpt_matched is True)
        ):
            blockers.append(f"{ev.evidence_id}: paper_anchor_unconfirmed")
        if not verification.semantic_support_human_reviewed:
            gold_blockers.append(f"{ev.evidence_id}: paper_human_review_pending")

    if claim.labeling.status == "not_started":
        blockers.append("labeling_not_started")
    if not (
        claim.labeling.status == "complete"
        and claim.labeling.coverage_assessment == "complete"
        and claim.labeling.completeness_reviewed
    ):
        gold_blockers.append("coverage_review_incomplete")

    direct = []
    checks = {}
    for candidate in claim.repository_evidence:
        path = candidate.path
        status = check_candidate(candidate, checkout) if checkout else "not_checked"
        checks[path] = status
        if candidate.review_state == "rejected":
            continue
        if candidate.relevance == "uncertain":
            blockers.append(f"{path}: relevance_uncertain")
        if candidate.review_state != "approved":
            gold_blockers.append(f"{path}: candidate_review_pending")
        if checkout and status not in {"anchored", "no_spans"}:
            blockers.append(f"{path}: {status}")
        if candidate.relevance == "direct":
            direct.append(path)
            if any(span.verification_status != "exact_match" for span in candidate.evidence_spans):
                gold_blockers.append(f"{path}: span_review_pending")
            if checkout and status == "no_spans":
                blockers.append(f"{path}: no_spans")
            if not candidate.justification.strip():
                blockers.append(f"{path}: missing_justification")
    if not direct:
        blockers.append("no_direct_paths")

    label = None if blockers else ("silver" if gold_blockers else "gold")
    return {
        "claim_id": claim.claim_id,
        "eligible_label": label,
        "direct_candidates": direct,
        "candidate_checks": checks,
        "blockers": list(dict.fromkeys(blockers)),
        "gold_blockers": gold_blockers,
    }


def prepare_export(
    dataset: AnnotationSet,
    repositories: dict[str, Path],
    papers: dict[str, Path],
    label_type: Literal["gold", "silver"] = "gold",
) -> tuple[dict, EvaluationSet | None]:
    """Return a decision for every claim and at most one homogeneous, nonempty v1 set."""
    if label_type not in {"gold", "silver"}:
        raise ValueError("label_type must be gold or silver")
    repo_ids = {source.source_id for source in dataset.sources.repositories}
    pdf_ids = {source.source_id for source in dataset.sources.papers}
    unknown = (repositories.keys() - repo_ids) | (papers.keys() - pdf_ids)
    if unknown:
        raise ValueError(f"unknown source IDs: {sorted(unknown)}")
    pdf_checks = {
        p.source_id: check_pdf(p, papers.get(p.source_id)) for p in dataset.sources.papers
    }
    repos = {
        r.source_id: check_repository(r, repositories.get(r.source_id))
        for r in dataset.sources.repositories
    }
    decisions = []
    queries = []
    for claim in dataset.claims:
        status, checkout = repos[claim.repository_source_id]
        decision = review_claim(claim, pdf_checks, status, checkout)
        decision["exported"] = decision["eligible_label"] == label_type
        decision["hold_reasons"] = []
        if not decision["exported"]:
            reasons = decision["blockers"].copy()
            if label_type == "gold":
                reasons.extend(decision["gold_blockers"])
            elif decision["eligible_label"] == "gold":
                reasons.append("gold_excluded_from_silver")
            decision["hold_reasons"] = reasons
        decisions.append(decision)
        if not decision["exported"]:
            continue
        queries.append(
            EvaluationQuery(
                query_id=claim.claim_id,
                repository=str(checkout.root),
                claim=EvaluationClaim(
                    statement=claim.statement,
                    dataset=claim.dataset,
                    metric=claim.metric,
                    reported_value=claim.reported_value,
                    evidence=[
                        {"page": ev.locator.pdf_page_1_based, "excerpt": ev.verbatim_excerpt}
                        for ev in claim.paper_evidence
                        if ev.verbatim_excerpt
                    ],
                ),
                relevant_paths=decision["direct_candidates"],
            )
        )
    review = {
        "dataset_id": dataset.dataset_id,
        "requested_label": label_type,
        "paper_checks": pdf_checks,
        "paper_sha256": {p.source_id: p.pdf_sha256 for p in dataset.sources.papers},
        "repository_checks": {
            r.source_id: {"commit_sha": r.commit_sha, "status": repos[r.source_id][0]}
            for r in dataset.sources.repositories
        },
        "exported_count": len(queries),
        "held_count": len(decisions) - len(queries),
        "claims": decisions,
    }
    evaluation = (
        EvaluationSet(
            schema_version=1,
            label_type=label_type,
            queries=queries,
            description=f"File labels from {dataset.dataset_id}",
        )
        if queries
        else None
    )
    return review, evaluation
