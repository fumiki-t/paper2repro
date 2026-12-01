"""Review v2 locally and export eligible claims for the existing retrieval evaluator."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from paper2repro.retrieval.annotation_export import prepare_export
from paper2repro.retrieval.annotation_review import render_review
from paper2repro.retrieval.annotation_v2 import AnnotationSet


def bindings(values: list[str]) -> dict[str, Path]:
    paths = {}
    for raw in values:
        key, sep, path = raw.partition("=")
        if not sep or not key or not path or key in paths:
            raise ValueError("use a unique SOURCE_ID=LOCAL_PATH for each source")
        paths[key] = Path(path)
    return paths


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--annotations", required=True, type=Path)
    parser.add_argument("--repo", action="append", default=[], metavar="SOURCE_ID=LOCAL_PATH")
    parser.add_argument("--pdf", action="append", default=[], metavar="SOURCE_ID=LOCAL_PATH")
    parser.add_argument("--label-type", choices=["gold", "silver"], default="gold")
    parser.add_argument(
        "--output", required=True, type=Path, help="new directory outside the evaluated checkout"
    )
    args = parser.parse_args()
    try:
        dataset = AnnotationSet.model_validate_json(args.annotations.read_bytes())
        repos = bindings(args.repo)
        output = args.output.resolve()
        if output.exists():
            raise ValueError("output directory already exists; choose a new path")
        if any(output.is_relative_to(root.resolve()) for root in repos.values()):
            raise ValueError("output must be outside the evaluated repository")
        review, evaluation = prepare_export(dataset, repos, bindings(args.pdf), args.label_type)
        markdown = render_review(dataset, review)
        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=output.parent) as temp:
            staged = Path(temp) / "reports"
            staged.mkdir()
            (staged / "decisions.json").write_text(
                json.dumps(review, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            (staged / "review.md").write_text(markdown, encoding="utf-8")
            if evaluation:
                (staged / "evaluation-set.json").write_text(
                    evaluation.model_dump_json(indent=2) + "\n", encoding="utf-8"
                )
            staged.rename(output)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(
        f"Exported {review['exported_count']} ({args.label_type}); held {review['held_count']}. {output}"
    )


if __name__ == "__main__":
    main()
