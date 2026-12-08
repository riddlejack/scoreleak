"""Build deterministic coach briefs and fact tokens from the SQLite store.

The model receives the full brief in its prompt and needs no tools. Every
statistic in a coach note must be referenced as a `{{token}}` from `tokens`
and substituted by code — never typed as raw digits by the model.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from scoreleak.analytics import compute_dashboard
from scoreleak.exams import ExamPack
from scoreleak.store import Store

OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["run_id", "diagnoses", "note"],
    "additionalProperties": False,
    "properties": {
        "run_id": {"type": "string"},
        "diagnoses": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["attempt_id", "cause", "stage", "severity", "evidence", "fix"],
                "additionalProperties": False,
                "properties": {
                    "attempt_id": {"type": "string"},
                    "cause": {"type": "string"},
                    "secondary_cause": {"type": ["string", "null"]},
                    "stage": {"type": "string"},
                    "severity": {"type": "string", "enum": ["slip", "skill_gap", "hard_item"]},
                    "evidence": {"type": "string", "maxLength": 360},
                    "fix": {"type": "string", "maxLength": 220},
                    "why_correct": {"type": ["string", "null"], "maxLength": 280},
                    "why_given_wrong": {"type": ["string", "null"], "maxLength": 280},
                },
            },
        },
        "note": {
            "type": ["object", "null"],
            "required": ["day", "summary", "do_next"],
            "additionalProperties": False,
            "properties": {
                "day": {"type": "string"},
                "summary": {"type": "string", "maxLength": 700},
                "do_next": {"type": "string", "maxLength": 240},
            },
        },
    },
}


def build_coach_brief(
    store: Store,
    pack: ExamPack,
    max_misses: int = 12,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Assemble the complete, self-contained brief for one coach run."""
    profile = store.get_profile() or {"exam_id": pack.id, "timezone": "UTC"}
    attempts = store.fetch_attempts(pack.id)
    dash = compute_dashboard(attempts, pack, profile, store.fetch_coach_notes(), now=now)

    # Select undiagnosed misses (most recent first, capped at max_misses).
    pending = [
        a for a in reversed(attempts)
        if a["correct"] is False and not a.get("cause") and not a.get("aided") and a.get("mode") != "replay"
    ][:max_misses]

    misses_payload = []
    for a in pending:
        misses_payload.append(
            {
                "attempt_id": a["id"],
                "question_id": a["question_id"],
                "session_id": a["session_id"],
                "section": a["section"],
                "qtype": a["qtype"],
                "difficulty": a["difficulty"],
                "given": a["given"],
                "answer_key": a["answer_key"],
                "seconds": a["seconds"],
                "budget_seconds": pack.section_budget_seconds(a["section"]),
                "clock": a["clock"],
                "eliminated": a["eliminated"],
                "prompt": a.get("prompt"),
                "choices": a.get("choices") or [],
                "explanation": a.get("explanation"),
            }
        )

    # Build deterministic fact tokens for digit-free coach notes.
    tokens: dict[str, str] = {
        "EXAM.name": pack.name,
        "TOTAL.answered": str(dash["headline"]["total_answered"]),
        "TOTAL.missed": str(dash["headline"]["total_missed"]),
        "TOTAL.accuracy_pct": (
            f"{round(dash['headline']['accuracy'] * 100)}%"
            if dash["headline"]["accuracy"] is not None
            else "n/a"
        ),
        "TIMED.answered": str(dash["headline"]["timed_answered"]),
        "PROJECTED.misses": (
            str(dash["headline"]["projected_misses_per_test"])
            if dash["headline"]["projected_misses_per_test"] is not None
            else "n/a"
        ),
    }

    latest_day = dash["days"][0] if dash["days"] else None
    if latest_day:
        tokens["DAY.date"] = latest_day["day"]
        tokens["DAY.answered"] = str(latest_day["answered"])
        tokens["DAY.right"] = str(latest_day["right"])
        tokens["DAY.missed"] = str(latest_day["missed"])
        for idx, sess in enumerate(latest_day["sessions"][:4], start=1):
            tokens[f"S{idx}.right"] = str(sess["right"])
            tokens[f"S{idx}.answered"] = str(sess["answered"])
            tokens[f"S{idx}.missed"] = str(sess["missed"])
            tokens[f"S{idx}.section"] = sess["section"]

    if dash["top_leak"]:
        tl = dash["top_leak"]
        tokens["TOP.label"] = tl["label"]
        tokens["TOP.misses_per_test"] = str(tl["misses_per_test"])
        tokens["TOP.n"] = str(tl["answers"])
        tokens["TOP.state"] = tl["state"]

    if dash["top_cause"]:
        tc = dash["top_cause"]
        tokens["CAUSE.label"] = tc["label"]
        tokens["CAUSE.misses"] = str(tc["misses"])
        tokens["CAUSE.misses_per_test"] = str(tc["misses_per_test"])

    stamina = dash["sittings"]["stamina"]
    if stamina["fresh_accuracy"] is not None:
        tokens["STAMINA.fresh_pct"] = f"{round(stamina['fresh_accuracy'] * 100)}%"
    if stamina["back_to_back_accuracy"] is not None:
        tokens["STAMINA.b2b_pct"] = f"{round(stamina['back_to_back_accuracy'] * 100)}%"
    tokens["STAMINA.max_sections"] = str(dash["sittings"]["max_consecutive_sections"])

    sig = hashlib.sha256(
        json.dumps(
            {
                "exam": pack.id,
                "attempt_count": len(attempts),
                "pending_ids": [m["attempt_id"] for m in misses_payload],
                "latest_day": latest_day["day"] if latest_day else None,
            },
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()[:12]

    return {
        "run_id": f"run-{pack.id}-{sig}",
        "exam_id": pack.id,
        "latest_day": latest_day["day"] if latest_day else None,
        "attempt_count_snapshot": len(attempts),
        "allowed_causes": [
            {"id": c["id"], "label": c["label"], "stage": c["stage"], "sections": c["sections"], "description": c["description"]}
            for c in pack.causes
        ],
        "allowed_stages": list(pack.stages),
        "tokens": tokens,
        "pending_misses": misses_payload,
        "schema": OUTPUT_SCHEMA,
    }


def render_coach_prompt(brief: dict[str, Any]) -> str:
    """Render a concise, copy-paste-ready or API-ready system+user prompt."""
    return (
        "You are ScoreLeak's diagnostic analyst. Return ONLY valid JSON matching the schema below.\n\n"
        "STRICT VERIFICATION RULES (output failing any rule is rejected by code):\n"
        "1. `run_id` MUST equal the exact `run_id` in the brief.\n"
        "2. Each diagnosis must target an `attempt_id` in `pending_misses`, using a `cause` from `allowed_causes` "
        "valid for that item's section, and a `stage` from `allowed_stages`.\n"
        "3. In `evidence` and `fix`, every number you write MUST come from the question prompt, choices, answer, "
        "time, section budget, or an exact arithmetic equation (e.g. `64 - 50 = 14`). Never invent statistics.\n"
        "4. In `note.summary` and `note.do_next`, NEVER type digits or spelled-out number words (no '2', 'five', "
        "'percent'). Reference every figure exclusively via `{{TOKEN}}` placeholders from `tokens`.\n"
        "5. Word inference carefully ('likely', 'consistent with', 'suggests'); never claim what is not in the record.\n\n"
        f"BRIEF:\n{json.dumps(brief, indent=2)}\n"
    )
