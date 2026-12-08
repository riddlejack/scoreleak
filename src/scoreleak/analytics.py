"""Deterministic analytics: every number computed in code, never by an LLM.

Implements the analysis rules from Hamlindigo & Study Hub:
  1. Accuracy is strictly correct / answered (blanks excluded unless timed blank).
  2. Every claim carries its sample size (n) and confidence interval.
  3. Question types are judged against what the student's own difficulty-level
     miss rate predicts (difficulty-adjusted miss analysis), stopping "weak
     type" false alarms caused merely by harder questions.
  4. Practice ranking uses "misses a test" with uncertainty bounds.
  5. Sessions stay separate on the daily view; sittings are rebuilt from timestamps.
"""
from __future__ import annotations

import math
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from scoreleak.contract import parse_iso
from scoreleak.exams import ExamPack
from scoreleak.mastery import build_mastery_ledger
from scoreleak.sittings import rebuild_sittings


def wilson_interval(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score confidence interval for a binomial proportion k/n."""
    if n <= 0:
        return 0.0, 1.0
    p = k / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    margin = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    return max(0.0, round(center - margin, 4)), min(1.0, round(center + margin, 4))


def difficulty_adjusted_types(attempts: list[dict[str, Any]], pack: ExamPack) -> list[dict[str, Any]]:
    """Compare observed misses per question type against what difficulty predicts.

    For each section and difficulty level, computes the student's own baseline
    miss rate across answered attempts, then sums expected misses across each
    type's actual difficulty mix.
    """
    answered = [a for a in attempts if a.get("correct") is not None and not a.get("aided") and a.get("mode") != "replay"]
    sec_diff_total: Counter[tuple[str, int]] = Counter()
    sec_diff_miss: Counter[tuple[str, int]] = Counter()
    by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for a in answered:
        key = (a["section"], int(a["difficulty"]))
        sec_diff_total[key] += 1
        if a["correct"] is False:
            sec_diff_miss[key] += 1
        by_type[a["qtype"]].append(a)

    sec_diff_rate = {
        k: sec_diff_miss[k] / sec_diff_total[k]
        for k in sec_diff_total
        if sec_diff_total[k] > 0
    }

    rows: list[dict[str, Any]] = []
    for qt in pack.types:
        tid = qt["id"]
        items = by_type.get(tid, [])
        n = len(items)
        if n == 0:
            continue
        obs_miss = sum(1 for a in items if a["correct"] is False)
        obs_rate = obs_miss / n
        exp_miss = sum(sec_diff_rate.get((a["section"], int(a["difficulty"])), obs_rate) for a in items)
        excess = obs_miss - exp_miss
        avg_diff = sum(int(a["difficulty"]) for a in items) / n
        lo_rate, hi_rate = wilson_interval(obs_miss, n)
        weight = float(qt["test_weight"])

        # Simple z-score approximation against binomial variance around expected miss rate.
        exp_p = min(max(exp_miss / n, 0.02), 0.98)
        sd = math.sqrt(n * exp_p * (1.0 - exp_p))
        z_excess = excess / sd if sd > 0 else 0.0

        if n < 5:
            verdict = "too_few"
        elif excess >= 1.5 and z_excess >= 1.2:
            verdict = "real_leak"
        elif obs_rate >= 0.28 and avg_diff >= 3.0 and excess < 1.0:
            verdict = "difficulty_mirage"
        elif excess <= -1.5 and z_excess <= -1.2:
            verdict = "strength"
        else:
            verdict = "as_expected"

        rows.append(
            {
                "type_id": tid,
                "section": qt["section"],
                "name": qt["name"],
                "n": n,
                "right": n - obs_miss,
                "observed_misses": obs_miss,
                "expected_misses": round(exp_miss, 2),
                "excess_misses": round(excess, 2),
                "z_excess": round(z_excess, 2),
                "accuracy": round(1.0 - obs_rate, 4),
                "avg_difficulty": round(avg_diff, 2),
                "test_weight": weight,
                "misses_per_test": round(weight * obs_rate, 2),
                "misses_per_test_range": [round(weight * lo_rate, 2), round(weight * hi_rate, 2)],
                "verdict": verdict,
            }
        )

    rows.sort(key=lambda r: (-r["excess_misses"], -r["misses_per_test"], r["name"]))
    return rows


def cause_breakdown(attempts: list[dict[str, Any]], pack: ExamPack) -> list[dict[str, Any]]:
    """Rank diagnosed miss causes by misses per full test with 95% Wilson bounds."""
    answered = [a for a in attempts if a.get("correct") is not None and not a.get("aided") and a.get("mode") != "replay"]
    total_n = len(answered)
    scored_q = float(pack.scale.get("scored_questions") or sum(s["scored_questions_per_test"] for s in pack.sections))

    by_cause: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for a in answered:
        if a["correct"] is False and a.get("cause"):
            by_cause[a["cause"]].append(a)

    out: list[dict[str, Any]] = []
    for cid, items in by_cause.items():
        meta = pack.cause_by_id.get(cid) or {"label": cid, "stage": "evaluating_choices", "description": ""}
        k = len(items)
        lo_p, hi_p = wilson_interval(k, total_n) if total_n else (0.0, 0.0)
        per_test = round((k / total_n) * scored_q, 2) if total_n else 0.0
        out.append(
            {
                "cause_id": cid,
                "label": meta["label"],
                "stage": meta["stage"],
                "description": meta["description"],
                "misses": k,
                "sample_answered": total_n,
                "share_of_misses": round(k / max(1, sum(1 for a in answered if a["correct"] is False)), 4),
                "misses_per_test": per_test,
                "misses_per_test_range": [round(lo_p * scored_q, 2), round(hi_p * scored_q, 2)],
                "question_ids": [a["question_id"] for a in items[-8:]],
                "latest_fix": next((a["fix"] for a in reversed(items) if a.get("fix")), ""),
            }
        )

    out.sort(key=lambda r: (-r["misses_per_test"], -r["misses"], r["label"]))
    return out


def pace_summary(attempts: list[dict[str, Any]], pack: ExamPack) -> list[dict[str, Any]]:
    """Compare median seconds on right vs missed items per section against section budget."""
    answered = [
        a for a in attempts
        if a.get("correct") is not None and a.get("seconds") is not None and a.get("mode") != "replay"
    ]
    out: list[dict[str, Any]] = []
    for sec in pack.sections:
        sid = sec["id"]
        sec_rows = [a for a in answered if a["section"] == sid]
        right_s = [int(a["seconds"]) for a in sec_rows if a["correct"] is True]
        miss_s = [int(a["seconds"]) for a in sec_rows if a["correct"] is False]
        out.append(
            {
                "section": sid,
                "name": sec["name"],
                "budget_seconds": sec["seconds_per_question"],
                "n_right": len(right_s),
                "n_missed": len(miss_s),
                "median_right_seconds": round(statistics.median(right_s), 1) if right_s else None,
                "median_missed_seconds": round(statistics.median(miss_s), 1) if miss_s else None,
                "over_budget_misses": sum(1 for s in miss_s if s > 1.5 * sec["seconds_per_question"]),
                "rushed_misses": sum(1 for s in miss_s if s < 0.45 * sec["seconds_per_question"]),
            }
        )
    return out


def sessions_by_day(attempts: list[dict[str, Any]], tz_name: str = "UTC") -> list[dict[str, Any]]:
    """Keep every study session separate, grouped under its local calendar date."""
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = timezone.utc

    by_sess: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for a in attempts:
        if a.get("correct") is not None:
            by_sess[a["session_id"]].append(a)

    days_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for sid, rows in by_sess.items():
        rows_sorted = sorted(rows, key=lambda r: r["answered_at"])
        first_dt = parse_iso(rows_sorted[0]["answered_at"]).astimezone(tz)
        day_str = first_dt.date().isoformat()
        right = sum(1 for r in rows_sorted if r["correct"] is True)
        missed_rows = [r for r in rows_sorted if r["correct"] is False]
        secs = [r["seconds"] for r in rows_sorted if r.get("seconds") is not None]
        causes = Counter(r["cause"] for r in missed_rows if r.get("cause"))
        sections = Counter(r["section"] for r in rows_sorted)
        primary_sec = sections.most_common(1)[0][0]
        days_map[day_str].append(
            {
                "session_id": sid,
                "day": day_str,
                "started_at": first_dt.isoformat(timespec="seconds"),
                "time_label": first_dt.strftime("%I:%M %p").lstrip("0"),
                "section": primary_sec,
                "mode": rows_sorted[0]["mode"],
                "clock": rows_sorted[0]["clock"],
                "answered": len(rows_sorted),
                "right": right,
                "missed": len(missed_rows),
                "accuracy": round(right / len(rows_sorted), 4),
                "median_seconds": round(statistics.median(secs), 1) if secs else None,
                "undiagnosed": sum(1 for r in missed_rows if not r.get("cause")),
                "causes": dict(causes),
                "items": [
                    {
                        "attempt_id": r["id"],
                        "question_id": r["question_id"],
                        "section": r["section"],
                        "qtype": r["qtype"],
                        "difficulty": r["difficulty"],
                        "correct": r["correct"],
                        "given": r["given"],
                        "seconds": r["seconds"],
                        "cause": r.get("cause"),
                        "evidence": r.get("evidence"),
                        "fix": r.get("fix"),
                        "student_override": r.get("student_override", False),
                    }
                    for r in rows_sorted
                ],
            }
        )

    out = []
    for day_str in sorted(days_map.keys(), reverse=True):
        sess_list = sorted(days_map[day_str], key=lambda s: s["started_at"])
        tot_ans = sum(s["answered"] for s in sess_list)
        tot_right = sum(s["right"] for s in sess_list)
        out.append(
            {
                "day": day_str,
                "answered": tot_ans,
                "right": tot_right,
                "missed": tot_ans - tot_right,
                "accuracy": round(tot_right / tot_ans, 4) if tot_ans else None,
                "sessions": sess_list,
            }
        )
    return out


def difficulty_breakdown(attempts: list[dict[str, Any]], pack: ExamPack) -> list[dict[str, Any]]:
    """Miss share and accuracy by difficulty level."""
    answered = [a for a in attempts if a.get("correct") is not None and not a.get("aided") and a.get("mode") != "replay"]
    total_misses = sum(1 for a in answered if a["correct"] is False)
    out = []
    for lvl in pack.difficulty_levels:
        rows = [a for a in answered if int(a["difficulty"]) == lvl]
        n = len(rows)
        miss = sum(1 for a in rows if a["correct"] is False)
        out.append(
            {
                "difficulty": lvl,
                "answered": n,
                "right": n - miss,
                "missed": miss,
                "accuracy": round((n - miss) / n, 4) if n else None,
                "share_of_misses": round(miss / total_misses, 4) if total_misses else 0.0,
            }
        )
    return out


def compute_dashboard(
    attempts: list[dict[str, Any]],
    pack: ExamPack,
    profile: dict[str, Any],
    coach_notes: list[dict[str, Any]] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build the complete code-verified dashboard payload for UI, CLI, and MCP."""
    tz_name = profile.get("timezone") or "UTC"
    answered = [a for a in attempts if a.get("correct") is not None and not a.get("aided") and a.get("mode") != "replay"]
    total_answered = len(answered)
    total_right = sum(1 for a in answered if a["correct"] is True)
    total_missed = total_answered - total_right
    undiagnosed = sum(1 for a in answered if a["correct"] is False and not a.get("cause"))

    timed = [a for a in answered if a["clock"] == "section"]
    timed_right = sum(1 for a in timed if a["correct"] is True)
    scored_q = float(pack.scale.get("scored_questions") or sum(s["scored_questions_per_test"] for s in pack.sections))

    if timed:
        t_miss = len(timed) - timed_right
        lo_p, hi_p = wilson_interval(t_miss, len(timed))
        projected_misses = round((t_miss / len(timed)) * scored_q, 1)
        projected_range = [round(lo_p * scored_q, 1), round(hi_p * scored_q, 1)]
    else:
        projected_misses = None
        projected_range = None

    ledger = build_mastery_ledger(attempts, pack, now=now, tz_name=tz_name)
    diff_types = difficulty_adjusted_types(attempts, pack)
    causes = cause_breakdown(attempts, pack)
    sittings = rebuild_sittings(attempts, pack)
    days = sessions_by_day(attempts, tz_name=tz_name)
    pace = pace_summary(attempts, pack)
    diff_levels = difficulty_breakdown(attempts, pack)

    # Top open action for Today: highest-stake non-secure type or top cause.
    open_types = [t for t in ledger["types"] if t["state"] in ("shaky", "learning", "due") and t["answers"] > 0]
    top_leak = open_types[0] if open_types else (ledger["types"][0] if ledger["types"] else None)
    top_cause = causes[0] if causes else None

    return {
        "profile": profile,
        "exam": pack.to_public_dict(),
        "headline": {
            "total_answered": total_answered,
            "total_right": total_right,
            "total_missed": total_missed,
            "accuracy": round(total_right / total_answered, 4) if total_answered else None,
            "timed_answered": len(timed),
            "timed_accuracy": round(timed_right / len(timed), 4) if timed else None,
            "projected_misses_per_test": projected_misses,
            "projected_misses_range": projected_range,
            "scored_questions_per_test": int(scored_q),
            "undiagnosed_misses": undiagnosed,
            "too_few_data": total_answered < 15,
        },
        "top_leak": top_leak,
        "top_cause": top_cause,
        "mastery": ledger,
        "difficulty_adjusted_types": diff_types,
        "causes": causes,
        "difficulty_levels": diff_levels,
        "sittings": sittings,
        "pace": pace,
        "days": days,
        "coach_notes": coach_notes or [],
    }
