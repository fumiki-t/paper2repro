"""Synthetic annotations and a real temporary Git commit exercise release boundaries."""

import hashlib
import json
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import pytest
from pydantic import ValidationError
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject

from paper2repro.retrieval.annotation_export import prepare_export
from paper2repro.retrieval.annotation_review import render_review
from paper2repro.retrieval.annotation_v2 import AnnotationSet
from paper2repro.retrieval.evaluation import evaluate_retrieval


ROOT = Path(__file__).parents[1]
SOCCER = ROOT / "evals/annotation_v2/soccermaster_claims_v2.json"
CLI = ROOT / "scripts/convert_annotations.py"


@pytest.fixture
def sample(tmp_path):
    repo = tmp_path / "checkout"
    repo.mkdir()
    files = {
        "config.yaml": "score: 42\nmode: comet\n",
        "run.py": 'print("comet")\n',
        "notes.md": "A fictional benchmark.\n",
    }
    for name, content in files.items():
        (repo / name).write_text(content)

    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()

    git("init", "-q")
    git("add", ".")
    git(
        "-c",
        "user.name=fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "-c",
        "commit.gpgSign=false",
        "commit",
        "-qm",
        "fixture",
    )
    pdf = tmp_path / "fiction.pdf"
    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=100)
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 10 Tf 10 50 Td (Comet score 42) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    writer.write(pdf)
    sha = hashlib.sha256(pdf.read_bytes()).hexdigest()
    doc = {
        "schema_version": 2,
        "dataset_id": "fiction",
        "dataset_purpose": "test",
        "provenance": {},
        "annotation_policy": {},
        "sources": {
            "papers": [
                {
                    "source_id": "p",
                    "title": "Comet",
                    "original_url": "example",
                    "local_filename": pdf.name,
                    "pdf_sha256": sha,
                    "pdf_page_count": 1,
                    "page_numbering": "1-based",
                    "version_note": "test",
                }
            ],
            "repositories": [
                {
                    "source_id": "r",
                    "url": "local",
                    "commit_sha": git("rev-parse", "HEAD"),
                    "indexing_revision_status": "pinned",
                    "codebase_scope_note": "root",
                }
            ],
        },
    }
    citation = {
        "evidence_id": "e1",
        "source_id": "p",
        "kind": "table_cell",
        "locator": {
            "pdf_page_1_based": 1,
            "table_label": "Table A",
            "row_label": "Comet",
            "column_label": "score",
        },
        "source_value": "42",
        "verbatim_excerpt": None,
        "legacy_locator": None,
        "verification": {
            "location_checked": True,
            "value_seen_on_page": True,
            "exact_excerpt_matched": None,
            "semantic_support_human_reviewed": True,
        },
    }
    quote = deepcopy(citation)
    quote.update(evidence_id="e2", kind="text_quote", verbatim_excerpt="Comet score 42")
    quote["verification"]["exact_excerpt_matched"] = True
    candidates = [
        {
            "path": name,
            "roles": ["configuration"] if name.endswith("yaml") else ["other"],
            "relevance": "context" if name == "notes.md" else "direct",
            "justification": "Comet setup",
            "review_state": "approved",
            "reviewer": "test reviewer",
            "evidence_spans": [
                {
                    "start_line": i,
                    "end_line": i,
                    "source_excerpt": line,
                    "verification_status": "exact_match",
                }
                for i, line in enumerate(content.splitlines(), 1)
            ],
        }
        for name, content in files.items()
    ]
    doc["claims"] = [
        {
            "claim_id": "C1",
            "statement": "Comet reports 42.",
            "dataset": "Comet",
            "metric": "score",
            "reported_value": "42",
            "category": "fixture",
            "conditions": "test",
            "comparison": None,
            "provenance": {},
            "paper_evidence": [citation, quote],
            "repository_source_id": "r",
            "repository_evidence": candidates,
            "evidence_groups": [
                {
                    "group_id": logic,
                    "logic": logic,
                    "description": "fixture",
                    "candidate_paths": ["config.yaml", "run.py"],
                }
                for logic in ("all", "any")
            ],
            "labeling": {
                "status": "complete",
                "coverage_assessment": "complete",
                "completeness_reviewed": True,
                "reviewer": "test reviewer",
                "reviewed_at": "2026-01-01",
            },
        }
    ]
    return doc, repo, pdf


def export(sample, mode="gold"):
    doc, repo, pdf = sample
    return prepare_export(AnnotationSet.model_validate(doc), {"r": repo}, {"p": pdf}, mode)


def test_reviewed_projection_runs_in_v1(sample, tmp_path):
    review, dataset = export(sample)
    assert dataset.label_type == "gold"
    (query,) = dataset.queries
    assert query.relevant_paths == ["config.yaml", "run.py"]
    assert [ev.excerpt for ev in query.claim.evidence] == ["Comet score 42"]
    output = tmp_path / "input.json"
    output.write_text(dataset.model_dump_json())
    assert evaluate_retrieval(output, [1])["coverage"]["indexed_relevant_count"] == 2
    rendered = render_review(AnnotationSet.model_validate(sample[0]), review)
    for fragment in [
        "Table A",
        "Comet score 42",
        "mode: comet",
        "configuration",
        "any",
        "all",
        "anchored",
    ]:
        assert fragment in rendered
    review, silver = export(sample, "silver")
    assert silver is None
    assert review["claims"][0]["hold_reasons"] == ["gold_excluded_from_silver"]


def test_silver_explicit_and_separate_from_gold(sample):
    doc = sample[0]
    other = deepcopy(doc["claims"][0])
    other["claim_id"] = "C2"
    for ev in other["paper_evidence"]:
        ev["evidence_id"] += "-other"
        ev["verification"]["semantic_support_human_reviewed"] = False
    other["labeling"].update(
        status="in_progress",
        coverage_assessment="partial",
        completeness_reviewed=False,
        reviewer=None,
        reviewed_at=None,
    )
    other["repository_evidence"][0].update(review_state="not_reviewed", reviewer=None)
    doc["claims"].append(other)
    review, gold = export(sample)
    assert [q.query_id for q in gold.queries] == ["C1"]
    reasons = review["claims"][1]["hold_reasons"]
    assert (
        "coverage_review_incomplete" in reasons
        and "config.yaml: candidate_review_pending" in reasons
    )
    _, silver = export(sample, "silver")
    assert silver.label_type == "silver" and [q.query_id for q in silver.queries] == ["C2"]


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("pin", "revision_unpinned"),
        ("other_head", "revision_mismatch"),
        ("dirty", "checkout_dirty"),
        ("untracked", "checkout_dirty"),
        ("pdf", "p: pdf_hash_mismatch"),
        ("page_count", "p: pdf_page_count_mismatch"),
        ("path", "missing.py: path_not_tracked_regular_file"),
        ("excerpt", "config.yaml: excerpt_mismatch"),
        ("range", "config.yaml: span_out_of_range"),
        ("uncertain", "config.yaml: relevance_uncertain"),
        ("rejected", "no_direct_paths"),
        ("no_span", "config.yaml: no_spans"),
    ],
)
def test_release_blockers_apply_to_both_modes(sample, change, reason):
    doc, repo, pdf = sample
    claim = doc["claims"][0]
    revision = doc["sources"]["repositories"][0]
    candidate = claim["repository_evidence"][0]
    if change == "pin":
        revision.update(commit_sha=None, indexing_revision_status="not_pinned")
    elif change == "other_head":
        revision["commit_sha"] = "0" * 40
    elif change == "dirty":
        (repo / "run.py").write_text("edited")
    elif change == "untracked":
        (repo / "extra.md").touch()
    elif change == "pdf":
        pdf.write_bytes(b"different PDF")
    elif change == "page_count":
        doc["sources"]["papers"][0]["pdf_page_count"] += 1
    elif change == "path":
        candidate["path"] = "missing.py"
        claim["evidence_groups"] = []
    elif change == "excerpt":
        candidate["evidence_spans"][1]["source_excerpt"] = "score: 42"  # present on line 1 only
    elif change == "range":
        candidate["evidence_spans"][1]["end_line"] = 4
    elif change == "uncertain":
        candidate["relevance"] = "uncertain"
    elif change == "rejected":
        for item in claim["repository_evidence"]:
            item["review_state"] = "rejected"
    elif change == "no_span":
        candidate["evidence_spans"] = []
    for mode in ["gold", "silver"]:
        review, dataset = export(sample, mode)
        assert dataset is None and reason in review["claims"][0]["hold_reasons"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("path", "../outside.py"),
        ("path", "/tmp/absolute"),
        ("path", "notes.md"),
        ("roles", ["training", "training"]),
        ("review_state", "ok"),
        ("reviewer", None),
        ("unexpected", 1),
    ],
)
def test_invalid_candidate(sample, field, value):
    doc = sample[0]
    doc["claims"][0]["repository_evidence"][0][field] = value
    with pytest.raises(ValidationError):
        AnnotationSet.model_validate(doc)


@pytest.mark.parametrize(
    "error",
    [
        "claim_id",
        "evidence_id",
        "source_id",
        "repo_ref",
        "paper_ref",
        "page",
        "string_page",
        "pin_status",
        "short_sha",
        "group_ref",
        "group_dup",
        "reversed_lines",
        "half_range",
        "blank_excerpt",
        "review_stamp",
        "not_started",
    ],
)
def test_invalid_metadata(sample, error):
    doc = sample[0]
    claim = doc["claims"][0]
    citation = claim["paper_evidence"][0]
    span = claim["repository_evidence"][0]["evidence_spans"][0]
    if error == "claim_id":
        doc["claims"].append(deepcopy(claim))
    elif error == "evidence_id":
        citation["evidence_id"] = "e2"
    elif error == "source_id":
        doc["sources"]["papers"][0]["source_id"] = "r"
    elif error == "repo_ref":
        claim["repository_source_id"] = "p"
    elif error == "paper_ref":
        citation["source_id"] = "r"
    elif error in {"page", "string_page"}:
        citation["locator"]["pdf_page_1_based"] = 2 if error == "page" else "1"
    elif error == "pin_status":
        doc["sources"]["repositories"][0]["indexing_revision_status"] = "not_pinned"
    elif error == "short_sha":
        doc["sources"]["repositories"][0]["commit_sha"] = "abcdef"
    elif error in {"group_ref", "group_dup"}:
        claim["evidence_groups"][0]["candidate_paths"].append(
            "bad" if error == "group_ref" else "run.py"
        )
    elif error == "reversed_lines":
        span["start_line"] = 2
    elif error == "half_range":
        span["end_line"] = None
    elif error == "blank_excerpt":
        span["source_excerpt"] = " "
    elif error == "review_stamp":
        claim["labeling"]["reviewed_at"] = None
    elif error == "not_started":
        claim["labeling"]["status"] = "not_started"
    with pytest.raises(ValidationError):
        AnnotationSet.model_validate(doc)


def test_supplied_soccer_cli_holds_all_claims(tmp_path):
    directory = tmp_path / "review"
    command = [sys.executable, str(CLI), "--annotations", str(SOCCER), "--output", str(directory)]
    subprocess.run(command, check=True)
    result = json.loads((directory / "decisions.json").read_text())
    assert result["exported_count"] == 0 and result["held_count"] == 19
    assert all("no_direct_paths" in row["hold_reasons"] for row in result["claims"])
    assert not (directory / "evaluation-set.json").exists()
    review = (directory / "review.md").read_text()
    assert "SM19" in review and "未登録" in review
    again = subprocess.run(command, capture_output=True)
    assert again.returncode == 2 and b"already exists" in again.stderr


def test_ignored_files_and_tracked_symlinks(sample):
    doc, repo, _ = sample
    (repo / "notes.md").unlink()
    (repo / "notes.md").symlink_to(repo / "config.yaml")
    subprocess.run(["git", "-C", str(repo), "add", "notes.md"], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgSign=false",
            "commit",
            "-qm",
            "symlink fixture",
        ],
        check=True,
    )
    doc["sources"]["repositories"][0]["commit_sha"] = subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], text=True
    ).strip()
    review, dataset = export(sample)
    assert dataset is None
    assert "notes.md: path_not_tracked_regular_file" in review["claims"][0]["hold_reasons"]
    (repo / ".git/info/exclude").write_text("generated.md\n")
    (repo / "generated.md").touch()
    review, dataset = export(sample)
    assert dataset is None and "checkout_dirty" in review["claims"][0]["hold_reasons"]


def test_cli_exports_only_eligible_set(sample, tmp_path):
    doc, repo, pdf = sample
    source = tmp_path / "annotations.json"
    source.write_text(json.dumps(doc))
    output = tmp_path / "export"
    command = [
        sys.executable,
        str(CLI),
        "--annotations",
        str(source),
        "--pdf",
        f"p={pdf}",
        "--repo",
        f"r={repo}",
        "--output",
        str(output),
    ]
    subprocess.run(command, check=True)
    assert evaluate_retrieval(output / "evaluation-set.json", [1])["query_count"] == 1
    run = subprocess.run([*command[:-1], str(repo / "export")], capture_output=True)
    assert run.returncode == 2 and b"outside" in run.stderr
