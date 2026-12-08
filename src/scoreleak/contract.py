"""Strict data contract for ScoreLeak records.

Every question, attempt, sitting, and diagnosis is validated against the
student's active ExamPack before touching SQLite. Unknown exams, sections,
question types, or cause codes raise ContractError and are never silently
coerced.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from scoreleak.exams import ExamPack, ExamPackError

VALID_CLOCKS = {"section", "untimed"}
VALID_MODES = {"drill", "section", "full_test", "replay"}
VALID_CONFIDENCE = {None, "sure", "unsure", "guess"}
VALID_SEVERITY = {"slip", "skill_gap", "hard_item"}


class ContractError(ValueError):
    """Raised when an incoming row violates the ScoreLeak data contract."""


def parse_iso(ts: str | None) -> datetime:
    if not ts or not isinstance(ts, str):
        raise ContractError("Timestamp must be a non-empty ISO-8601 string")
    raw = ts.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise ContractError(f"Invalid ISO timestamp {ts!r}: {exc}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True)
class QuestionRow:
    id: str
    exam_id: str
    section: str
    qtype: str
    difficulty: int
    source: str
    source_url: str | None = None
    prompt: str | None = None
    choices: list[str] = field(default_factory=list)
    answer_key: str | None = None
    explanation: str | None = None
    multi_part: bool = False
    p_takers: float | None = None


@dataclass(frozen=True)
class AttemptRow:
    id: str
    question_id: str
    exam_id: str
    session_id: str
    answered_at: str
    given: str | None
    correct: bool | None  # None = blank/unanswered (excluded from accuracy unless timed blank)
    seconds: int | None
    clock: str
    mode: str
    source: str
    confidence: str | None = None
    aided: bool = False
    eliminated: list[str] = field(default_factory=list)
    parts: dict[str, str] = field(default_factory=dict)
    section_position: int | None = None
    platform_test_id: str | None = None
    session_started_at: str | None = None
    session_ended_at: str | None = None


@dataclass(frozen=True)
class DiagnosisRow:
    attempt_id: str
    cause: str
    secondary_cause: str | None
    stage: str
    severity: str
    evidence: str
    fix: str
    why_correct: str | None = None
    why_given_wrong: str | None = None
    by: str = "coach"
    student_override: bool = False
    created_at: str | None = None


def validate_question(raw: dict[str, Any], pack: ExamPack) -> QuestionRow:
    if not isinstance(raw, dict):
        raise ContractError("Question must be a dict")
    qid = str(raw.get("id") or "").strip()
    if not qid:
        raise ContractError("Question missing 'id'")
    exam_id = str(raw.get("exam_id") or pack.id).strip().lower()
    if exam_id != pack.id:
        raise ContractError(f"Question {qid!r} exam_id {exam_id!r} does not match pack {pack.id!r}")
    section = str(raw.get("section") or "").strip()
    qtype = str(raw.get("qtype") or "").strip()
    try:
        pack.require_section(section)
        qt = pack.require_type(qtype, section_id=section)
    except ExamPackError as exc:
        raise ContractError(f"Question {qid!r}: {exc}") from exc

    diff_raw = raw.get("difficulty")
    try:
        diff = int(diff_raw)
    except (TypeError, ValueError) as exc:
        raise ContractError(f"Question {qid!r}: difficulty must be an integer, got {diff_raw!r}") from exc
    if diff not in pack.difficulty_levels:
        raise ContractError(
            f"Question {qid!r}: difficulty {diff} not in allowed levels {list(pack.difficulty_levels)}"
        )

    p_takers = raw.get("p_takers")
    if p_takers is not None:
        try:
            p_val = float(p_takers)
        except (TypeError, ValueError) as exc:
            raise ContractError(f"Question {qid!r}: p_takers must be a float") from exc
        if p_val > 1.0:
            p_val = p_val / 100.0
        if not (0.0 <= p_val <= 1.0):
            raise ContractError(f"Question {qid!r}: p_takers {p_takers!r} out of [0, 1]")
        p_takers = round(p_val, 4)

    choices = raw.get("choices") or []
    if not isinstance(choices, list):
        raise ContractError(f"Question {qid!r}: choices must be a list")

    return QuestionRow(
        id=qid,
        exam_id=pack.id,
        section=section,
        qtype=qtype,
        difficulty=diff,
        source=str(raw.get("source") or "manual").strip() or "manual",
        source_url=str(raw["source_url"]).strip() if raw.get("source_url") else None,
        prompt=str(raw["prompt"]).strip() if raw.get("prompt") else None,
        choices=[str(c) for c in choices],
        answer_key=str(raw["answer_key"]).strip() if raw.get("answer_key") is not None else None,
        explanation=str(raw["explanation"]).strip() if raw.get("explanation") else None,
        multi_part=bool(raw.get("multi_part", qt.get("multi_part", False))),
        p_takers=p_takers,
    )


def validate_attempt(raw: dict[str, Any], pack: ExamPack) -> AttemptRow:
    if not isinstance(raw, dict):
        raise ContractError("Attempt must be a dict")
    aid = str(raw.get("id") or "").strip()
    qid = str(raw.get("question_id") or "").strip()
    sid = str(raw.get("session_id") or "").strip()
    if not aid or not qid or not sid:
        raise ContractError("Attempt requires non-empty 'id', 'question_id', and 'session_id'")
    exam_id = str(raw.get("exam_id") or pack.id).strip().lower()
    if exam_id != pack.id:
        raise ContractError(f"Attempt {aid!r} exam_id {exam_id!r} does not match pack {pack.id!r}")

    at_iso = iso_utc(parse_iso(raw.get("answered_at")))
    s_start = iso_utc(parse_iso(raw["session_started_at"])) if raw.get("session_started_at") else None
    s_end = iso_utc(parse_iso(raw["session_ended_at"])) if raw.get("session_ended_at") else None

    clock = str(raw.get("clock") or "untimed").strip().lower()
    if clock not in VALID_CLOCKS:
        raise ContractError(f"Attempt {aid!r}: invalid clock {clock!r} (expected {sorted(VALID_CLOCKS)})")

    mode = str(raw.get("mode") or ("section" if clock == "section" else "drill")).strip().lower()
    if mode not in VALID_MODES:
        raise ContractError(f"Attempt {aid!r}: invalid mode {mode!r} (expected {sorted(VALID_MODES)})")

    conf = raw.get("confidence")
    conf = str(conf).strip().lower() if conf not in (None, "") else None
    if conf not in VALID_CONFIDENCE:
        raise ContractError(f"Attempt {aid!r}: invalid confidence {conf!r}")

    correct_raw = raw.get("correct")
    if correct_raw is None or correct_raw == "":
        correct = None
    elif isinstance(correct_raw, bool):
        correct = correct_raw
    elif isinstance(correct_raw, int) and correct_raw in (0, 1):
        correct = bool(correct_raw)
    elif isinstance(correct_raw, str) and correct_raw.strip().lower() in ("true", "1", "yes", "right", "correct"):
        correct = True
    elif isinstance(correct_raw, str) and correct_raw.strip().lower() in ("false", "0", "no", "wrong", "miss", "incorrect"):
        correct = False
    else:
        raise ContractError(f"Attempt {aid!r}: invalid correct value {correct_raw!r}")

    seconds_raw = raw.get("seconds")
    seconds: int | None
    if seconds_raw is None or seconds_raw == "":
        seconds = None
    else:
        try:
            seconds = int(round(float(seconds_raw)))
        except (TypeError, ValueError) as exc:
            raise ContractError(f"Attempt {aid!r}: invalid seconds {seconds_raw!r}") from exc
        if seconds < 0 or seconds > 7200:
            raise ContractError(f"Attempt {aid!r}: seconds {seconds} out of [0, 7200]")

    elim = raw.get("eliminated") or []
    if isinstance(elim, str):
        elim = [x.strip() for x in elim.split(",") if x.strip()]
    if not isinstance(elim, list):
        raise ContractError(f"Attempt {aid!r}: eliminated must be a list")

    parts = raw.get("parts") or {}
    if not isinstance(parts, dict):
        raise ContractError(f"Attempt {aid!r}: parts must be an object")

    given = raw.get("given")
    given = str(given).strip() if given not in (None, "") else None

    pos_raw = raw.get("section_position")
    pos = int(pos_raw) if pos_raw not in (None, "") else None

    return AttemptRow(
        id=aid,
        question_id=qid,
        exam_id=pack.id,
        session_id=sid,
        answered_at=at_iso,
        given=given,
        correct=correct,
        seconds=seconds,
        clock=clock,
        mode=mode,
        source=str(raw.get("source") or "manual").strip() or "manual",
        confidence=conf,
        aided=bool(raw.get("aided", False)),
        eliminated=[str(x) for x in elim],
        parts={str(k): str(v) for k, v in parts.items()},
        section_position=pos,
        platform_test_id=str(raw["platform_test_id"]).strip() if raw.get("platform_test_id") else None,
        session_started_at=s_start,
        session_ended_at=s_end,
    )


def validate_diagnosis(raw: dict[str, Any], pack: ExamPack, section_id: str | None = None) -> DiagnosisRow:
    if not isinstance(raw, dict):
        raise ContractError("Diagnosis must be a dict")
    aid = str(raw.get("attempt_id") or "").strip()
    if not aid:
        raise ContractError("Diagnosis missing 'attempt_id'")
    cause = str(raw.get("cause") or "").strip()
    sec_cause = str(raw.get("secondary_cause") or "").strip() or None
    try:
        cause_meta = pack.require_cause(cause, section_id=section_id)
        if sec_cause:
            pack.require_cause(sec_cause, section_id=section_id)
    except ExamPackError as exc:
        raise ContractError(f"Diagnosis {aid!r}: {exc}") from exc

    stage = str(raw.get("stage") or cause_meta.get("stage") or "").strip()
    if stage not in pack.stages:
        raise ContractError(f"Diagnosis {aid!r}: invalid stage {stage!r} (valid: {list(pack.stages)})")

    severity = str(raw.get("severity") or "skill_gap").strip()
    if severity not in VALID_SEVERITY:
        raise ContractError(f"Diagnosis {aid!r}: invalid severity {severity!r}")

    evidence = str(raw.get("evidence") or "").strip()
    fix = str(raw.get("fix") or "").strip()
    if not evidence or not fix:
        raise ContractError(f"Diagnosis {aid!r}: evidence and fix are required")

    return DiagnosisRow(
        attempt_id=aid,
        cause=cause,
        secondary_cause=sec_cause,
        stage=stage,
        severity=severity,
        evidence=evidence,
        fix=fix,
        why_correct=str(raw["why_correct"]).strip() if raw.get("why_correct") else None,
        why_given_wrong=str(raw["why_given_wrong"]).strip() if raw.get("why_given_wrong") else None,
        by=str(raw.get("by") or "coach").strip(),
        student_override=bool(raw.get("student_override", False)),
        created_at=iso_utc(parse_iso(raw["created_at"])) if raw.get("created_at") else None,
    )
