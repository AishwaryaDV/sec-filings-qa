"""Merge the drafted questions into eval/questions.yaml and assign the tune/holdout split once.

    python -m eval.build_questions          # build, check, and write eval/questions.yaml
    python -m eval.build_questions --check  # only run the mechanical checks on questions.yaml

The split is stratified by type with a fixed seed (SPLIT_SEED), so it never changes once written:
rebuilding keeps each id's existing split and the owner's ``verified`` flags.
"""

from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

import yaml

from eval.questions import (
    QUESTIONS_PATH,
    SPLIT_COUNTS,
    SPLIT_SEED,
    Question,
    check,
    load_questions,
)

DRAFTS_DIR = Path(__file__).resolve().parent / "drafts"
DRAFT_ORDER = ["tech", "beverages", "retail", "autos", "apparel", "refuse"]


def assign_splits(questions: list[Question], existing: dict[str, Question]) -> None:
    rng = random.Random(SPLIT_SEED)
    for qtype, (tune, _) in SPLIT_COUNTS.items():
        group = [q for q in questions if q.type == qtype]
        order = sorted(q.id for q in group)
        rng.shuffle(order)
        for q in group:
            q.split = "tune" if order.index(q.id) < tune else "holdout"
    for q in questions:  # never move a question once its split is written
        if q.id in existing:
            q.split = existing[q.id].split
            q.verified = existing[q.id].verified


def build() -> list[Question]:
    questions = []
    for name in DRAFT_ORDER:
        data = yaml.safe_load((DRAFTS_DIR / f"{name}.yaml").read_text(encoding="utf-8"))
        questions += [Question(**q) for q in data["questions"]]
    existing = {q.id: q for q in load_questions()} if QUESTIONS_PATH.exists() else {}
    assign_splits(questions, existing)
    return questions


def write(questions: list[Question], path: Path = QUESTIONS_PATH) -> None:
    header = (
        "# 60 eval questions (brief: Question set). Built by `python -m eval.build_questions`.\n"
        "# Each question counts in reported metrics only once the owner sets verified: true after\n"
        "# checking its evidence quote against the filing.\n"
    )
    body = {"questions": [q.model_dump(exclude_none=True) for q in questions]}
    path.write_text(
        header + yaml.safe_dump(body, sort_keys=False, allow_unicode=True, width=100),
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="check questions.yaml only")
    args = parser.parse_args(argv)
    questions = load_questions() if args.check else build()
    problems = check(questions)
    for p in problems:
        print("PROBLEM", p)
    tune = sum(q.split == "tune" for q in questions)
    verified = sum(q.verified for q in questions)
    print(
        f"{len(questions)} questions ({tune} tune, {len(questions) - tune} holdout); "
        f"{verified} verified; {len(problems)} problems"
    )
    if not args.check and not problems:
        write(questions)
        print(f"wrote {QUESTIONS_PATH}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
