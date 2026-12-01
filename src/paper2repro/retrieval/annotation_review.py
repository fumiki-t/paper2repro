"""Japanese review sheet for v2 annotations and observed release checks."""

import json
from html import escape

from paper2repro.retrieval.annotation_v2 import AnnotationSet


def _text(value: object) -> str:
    """Display annotation content literally, including multiline excerpts."""
    if value is None:
        return "—"
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False)
    literal = escape(value).translate({ord(c): f"&#{ord(c)};" for c in "[]*_`\\"})
    return "<code>" + literal.replace("\n", "<br>") + "</code>"


def _reason(reason: str) -> str:
    labels = {
        "revision_unpinned": "リポジトリのcommitが未固定",
        "labeling_not_started": "ファイルのラベル付けが未着手",
        "no_direct_paths": "採用できる直接根拠が0件",
        "coverage_review_incomplete": "正解集合の網羅性が未確認",
        "paper_human_review_pending": "論文根拠の意味的な人手確認が未完了",
    }
    source, _, code = reason.rpartition(": ")
    return _text(labels.get(code, code) + (f" ({source})" if source else ""))


def render_review(dataset: AnnotationSet, review: dict) -> str:
    lines = [
        "# ファイル関連度アノテーションのレビュー",
        "",
        f"データセット {_text(dataset.dataset_id)} ／ 出力区分 {_text(review['requested_label'])} ／ "
        f"書き出し {review['exported_count']} 件 ／ 保留 {review['held_count']} 件",
        "",
        "PDFの照合はファイルの識別とページ数を確認します。論文根拠の確認状態は入力者の申告です。" "コードの抜粋は指定commitのファイル本文と照合します。",
        "",
        "## 入力ソース",
        "",
    ]
    for paper in dataset.sources.papers:
        lines.append(
            f"- PDF {_text(paper.source_id)} ／ SHA-256 {_text(paper.pdf_sha256)} ／ "
            f"{paper.pdf_page_count} ページ ／ {_text(review['paper_checks'][paper.source_id])}"
        )
    for repo in dataset.sources.repositories:
        lines.append(
            f"- Repo {_text(repo.source_id)} ／ commit {_text(repo.commit_sha)} ／ "
            f"{_text(review['repository_checks'][repo.source_id]['status'])}"
        )
    for claim, decision in zip(dataset.claims, review["claims"], strict=True):
        result = "書き出し" if decision["exported"] else "保留"
        label = claim.labeling
        lines.extend(
            [
                "",
                f"## {_text(claim.claim_id)} · {result}",
                "",
                _text(claim.statement),
                "",
                f"- 区分 {_text(claim.category)} ／ データセット {_text(claim.dataset)} ／ "
                f"指標 {_text(claim.metric)} ／ 報告値 {_text(claim.reported_value)}",
                f"- 実験条件 {_text(claim.conditions)} ／ 比較対象 {_text(claim.comparison)}",
                f"- Repo {_text(claim.repository_source_id)} ／ 作業状態 {_text(label.status)} ／ "
                f"網羅性 {_text(label.coverage_assessment)} ／ 網羅性レビュー {_text(label.completeness_reviewed)}",
                f"- 確認者 {_text(label.reviewer)} ／ 確認日時 {_text(label.reviewed_at)}",
                "- 保留理由 " + ("、".join(map(_reason, decision["hold_reasons"])) or "—"),
                "",
                "### 論文根拠",
                "",
            ]
        )
        for ev in claim.paper_evidence:
            loc = ev.locator
            lines.extend(
                [
                    f"- {_text(ev.evidence_id)} · {_text(ev.source_id)} · p.{loc.pdf_page_1_based} "
                    f"· {_text(ev.kind)} ／ 表 {_text(loc.table_label)} ／ 行 {_text(loc.row_label)} ／ 列 {_text(loc.column_label)}",
                    f"  - セル値 {_text(ev.source_value)} ／ 原文 {_text(ev.verbatim_excerpt)}",
                    f"  - 確認状態 {_text(ev.verification.model_dump())}",
                ]
            )
        lines.extend(["", "### リポジトリ側の根拠候補", ""])
        if not claim.repository_evidence:
            lines.append("候補は未登録です。関連ファイルの有無は未判定です。")
        for item in claim.repository_evidence:
            lines.extend(
                [
                    f"- {_text(item.path)} · {_text(item.relevance)} ／ 役割 {_text(item.roles)} ／ "
                    f"レビュー {_text(item.review_state)} ／ 今回の照合 {_text(decision['candidate_checks'][item.path])}",
                    f"  - 根拠 {_text(item.justification)} ／ 作成者 {_text(item.annotator)} ／ 確認者 {_text(item.reviewer)}",
                ]
            )
            for span in item.evidence_spans:
                lines.append(
                    f"  - 行 {_text(span.start_line)}–{_text(span.end_line)} ／ "
                    f"{_text(span.source_excerpt)} ／ 申告状態 {_text(span.verification_status)}"
                )
        for group in claim.evidence_groups:
            lines.append(
                f"- グループ {_text(group.group_id)} · {_text(group.logic)} ／ "
                f"{_text(group.candidate_paths)} ／ {_text(group.description)}"
            )
    return "\n".join(lines) + "\n"
