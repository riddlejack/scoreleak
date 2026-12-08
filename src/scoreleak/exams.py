"""Exam pack loader and strict validator.

An exam pack is pure data (no code):
  - exam.json    sections, counts, minutes, breaks, scale, hard threshold
  - types.json   question types with section binding and per-test weights
  - causes.json  structured miss cause codes by stage and section
  - sources.md   official test-maker references behind every figure

Unknown exams, sections, types, or causes raise ExamPackError; nothing ever
defaults silently.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BUILTIN_EXAMS_DIR = Path(__file__).resolve().parent / "data" / "exams"


class ExamPackError(ValueError):
    """Raised when an exam pack is missing, malformed, or referenced with an unknown id."""


@dataclass(frozen=True)
class ExamPack:
    id: str
    name: str
    full_name: str
    scale: dict[str, Any]
    sections: tuple[dict[str, Any], ...]
    types: tuple[dict[str, Any], ...]
    causes: tuple[dict[str, Any], ...]
    stages: tuple[str, ...]
    test_day_timer: tuple[dict[str, Any], ...]
    difficulty_levels: tuple[int, ...]
    hard_level_min: int
    sitting_gap_minutes: int
    sources_md: str
    path: Path

    @property
    def section_by_id(self) -> dict[str, dict[str, Any]]:
        return {s["id"]: s for s in self.sections}

    @property
    def type_by_id(self) -> dict[str, dict[str, Any]]:
        return {t["id"]: t for t in self.types}

    @property
    def cause_by_id(self) -> dict[str, dict[str, Any]]:
        return {c["id"]: c for c in self.causes}

    def section_budget_seconds(self, section_id: str) -> float:
        sec = self.section_by_id.get(section_id)
        if not sec:
            raise ExamPackError(f"Unknown section {section_id!r} for exam {self.id!r}")
        return float(sec["seconds_per_question"])

    def require_section(self, section_id: str) -> dict[str, Any]:
        sec = self.section_by_id.get(section_id)
        if not sec:
            valid = ", ".join(sorted(self.section_by_id))
            raise ExamPackError(
                f"Unknown section {section_id!r} for exam {self.id!r} (valid: {valid})"
            )
        return sec

    def require_type(self, type_id: str, section_id: str | None = None) -> dict[str, Any]:
        qt = self.type_by_id.get(type_id)
        if not qt:
            valid = ", ".join(sorted(self.type_by_id))
            raise ExamPackError(
                f"Unknown question type {type_id!r} for exam {self.id!r} (valid: {valid})"
            )
        if section_id is not None and qt["section"] != section_id:
            raise ExamPackError(
                f"Question type {type_id!r} belongs to section {qt['section']!r}, not {section_id!r}"
            )
        return qt

    def require_cause(self, cause_id: str, section_id: str | None = None) -> dict[str, Any]:
        if cause_id.startswith("OTHER:"):
            label = cause_id.split(":", 1)[1].strip()
            if not label:
                raise ExamPackError("OTHER: cause requires a short label")
            return {"id": cause_id, "label": label, "stage": "evaluating_choices", "sections": list(self.section_by_id)}
        c = self.cause_by_id.get(cause_id)
        if not c:
            valid = ", ".join(sorted(self.cause_by_id))
            raise ExamPackError(
                f"Unknown cause {cause_id!r} for exam {self.id!r} (valid: {valid})"
            )
        if section_id is not None and section_id not in c["sections"]:
            raise ExamPackError(
                f"Cause {cause_id!r} does not apply to section {section_id!r} in exam {self.id!r}"
            )
        return c

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "full_name": self.full_name,
            "scale": self.scale,
            "sections": list(self.sections),
            "types": list(self.types),
            "causes": list(self.causes),
            "stages": list(self.stages),
            "test_day_timer": list(self.test_day_timer),
            "difficulty_levels": list(self.difficulty_levels),
            "hard_level_min": self.hard_level_min,
            "sitting_gap_minutes": self.sitting_gap_minutes,
        }


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise ExamPackError(f"Missing required exam pack file: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ExamPackError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ExamPackError(f"Expected JSON object in {path}")
    return data


def validate_exam_dir(pack_dir: Path) -> ExamPack:
    """Load and validate an exam pack directory."""
    if not pack_dir.is_dir():
        raise ExamPackError(f"Exam pack directory not found: {pack_dir}")

    exam = _read_json(pack_dir / "exam.json")
    types_obj = _read_json(pack_dir / "types.json")
    causes_obj = _read_json(pack_dir / "causes.json")
    sources_path = pack_dir / "sources.md"
    if not sources_path.exists() or not sources_path.read_text(encoding="utf-8").strip():
        raise ExamPackError(f"Missing or empty sources.md in {pack_dir}")
    sources_md = sources_path.read_text(encoding="utf-8")

    for req in ("id", "name", "full_name", "scale", "sections", "test_day_timer"):
        if req not in exam:
            raise ExamPackError(f"{pack_dir / 'exam.json'} missing required key {req!r}")

    exam_id = str(exam["id"]).strip().lower()
    if exam_id != pack_dir.name.lower():
        raise ExamPackError(f"Exam id {exam_id!r} must match directory name {pack_dir.name!r}")

    sections = exam["sections"]
    if not isinstance(sections, list) or not sections:
        raise ExamPackError(f"{exam_id}: sections must be a non-empty list")
    sec_ids: set[str] = set()
    for s in sections:
        for k in ("id", "name", "short", "scored_questions_per_test", "minutes", "seconds_per_question"):
            if k not in s:
                raise ExamPackError(f"{exam_id}: section missing key {k!r}")
        if s["id"] in sec_ids:
            raise ExamPackError(f"{exam_id}: duplicate section id {s['id']!r}")
        sec_ids.add(s["id"])

    types_list = types_obj.get("types")
    if not isinstance(types_list, list) or not types_list:
        raise ExamPackError(f"{exam_id}: types.json must contain a non-empty 'types' list")
    type_ids: set[str] = set()
    for t in types_list:
        for k in ("id", "section", "name", "test_weight"):
            if k not in t:
                raise ExamPackError(f"{exam_id}: question type missing key {k!r}")
        if t["section"] not in sec_ids:
            raise ExamPackError(f"{exam_id}: type {t['id']!r} references unknown section {t['section']!r}")
        if float(t["test_weight"]) <= 0:
            raise ExamPackError(f"{exam_id}: type {t['id']!r} test_weight must be > 0")
        if t["id"] in type_ids:
            raise ExamPackError(f"{exam_id}: duplicate type id {t['id']!r}")
        type_ids.add(t["id"])

    stages = causes_obj.get("stages")
    causes_list = causes_obj.get("causes")
    if not isinstance(stages, list) or not stages:
        raise ExamPackError(f"{exam_id}: causes.json must contain a non-empty 'stages' list")
    if not isinstance(causes_list, list) or not causes_list:
        raise ExamPackError(f"{exam_id}: causes.json must contain a non-empty 'causes' list")
    stage_set = set(stages)
    cause_ids: set[str] = set()
    for c in causes_list:
        for k in ("id", "label", "stage", "sections", "description"):
            if k not in c:
                raise ExamPackError(f"{exam_id}: cause missing key {k!r}")
        if c["stage"] not in stage_set:
            raise ExamPackError(f"{exam_id}: cause {c['id']!r} uses unknown stage {c['stage']!r}")
        for sec in c["sections"]:
            if sec not in sec_ids:
                raise ExamPackError(f"{exam_id}: cause {c['id']!r} references unknown section {sec!r}")
        if c["id"] in cause_ids:
            raise ExamPackError(f"{exam_id}: duplicate cause id {c['id']!r}")
        cause_ids.add(c["id"])

    # Every section must have at least one type and one cause.
    for sid in sec_ids:
        if not any(t["section"] == sid for t in types_list):
            raise ExamPackError(f"{exam_id}: section {sid!r} has no question types")
        if not any(sid in c["sections"] for c in causes_list):
            raise ExamPackError(f"{exam_id}: section {sid!r} has no miss causes")

    return ExamPack(
        id=exam_id,
        name=str(exam["name"]),
        full_name=str(exam["full_name"]),
        scale=dict(exam["scale"]),
        sections=tuple(sections),
        types=tuple(types_list),
        causes=tuple(causes_list),
        stages=tuple(stages),
        test_day_timer=tuple(exam["test_day_timer"]),
        difficulty_levels=tuple(int(x) for x in exam.get("difficulty_levels", [1, 2, 3, 4])),
        hard_level_min=int(exam.get("hard_level_min", 4)),
        sitting_gap_minutes=int(exam.get("sitting_gap_minutes", 20)),
        sources_md=sources_md,
        path=pack_dir,
    )


def exam_search_dirs(extra_dir: Path | None = None) -> list[Path]:
    dirs: list[Path] = []
    if extra_dir and extra_dir.is_dir():
        dirs.append(extra_dir)
    if BUILTIN_EXAMS_DIR.is_dir():
        dirs.append(BUILTIN_EXAMS_DIR)
    return dirs


def list_exams(extra_dir: Path | None = None) -> list[str]:
    found: set[str] = set()
    for base in exam_search_dirs(extra_dir):
        for child in sorted(base.iterdir()):
            if child.is_dir() and (child / "exam.json").exists():
                found.add(child.name.lower())
    return sorted(found)


def load_exam(exam_id: str, extra_dir: Path | None = None) -> ExamPack:
    clean = str(exam_id or "").strip().lower()
    if not clean:
        raise ExamPackError("Exam id is required")
    for base in exam_search_dirs(extra_dir):
        cand = base / clean
        if cand.is_dir() and (cand / "exam.json").exists():
            return validate_exam_dir(cand)
    available = ", ".join(list_exams(extra_dir))
    raise ExamPackError(f"Unknown exam {exam_id!r} (available: {available})")
