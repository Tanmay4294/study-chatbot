"""Prepare a blinded worksheet or score a completed human review."""

import argparse, csv, json
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--score", type=Path, help="Completed reviewer CSV")
args = parser.parse_args()
root = Path(__file__).resolve().parent / "results"
if args.score:
    with args.score.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    for field in ("supports_claim", "answers_question"):
        values = [r[field].lower().strip() for r in rows]
        if len(values) < 15 or set(values) - {"yes", "no"}:
            raise SystemExit(
                "Complete at least 15 rows with yes/no in both verdict columns."
            )
        print(field, values.count("yes"), "/", len(values))
else:
    data = json.loads((root / "benchmark.json").read_text())
    with (root / "citation-review.csv").open(
        "w", encoding="utf-8", newline=""
    ) as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "id",
                "question",
                "claim",
                "document",
                "page",
                "excerpt",
                "supports_claim",
                "answers_question",
            ]
        )
        for d in data["details"]:
            if d["split"] == "test" and d["mode"] == "reranked":
                for claim in d["claims"]:
                    for ref in claim["sources"]:
                        writer.writerow(
                            [
                                d["id"],
                                d["question"],
                                claim["text"],
                                ref["title"],
                                ref["locator"]["page"],
                                ref["excerpt"].strip(),
                                "",
                                "",
                            ]
                        )
