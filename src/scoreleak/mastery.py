"""Strict mastery closing rule: never -> shaky -> learning -> secure -> due.

Every threshold lives in RULE with its provenance or "judgment" note.
Nothing here is written by an AI model.

Core principle:
  - A right answer earns a counted point ONLY on a first-sight (`fresh`),
    unaided question (`sure` = 1.0, `unsure` = 0.5, `guess` = 0.0).
  - Redoing a question you already missed NEVER earns a point and NEVER closes
    an open miss.
  - An open miss closes ONLY when you answer a DIFFERENT first-sight question
    correctly, unaided, on a LATER calendar day.
  - A cell reaches `secure` only when its shrunk estimate >= 80%, you have
    counted right answers on 3+ separate days spanning 3+ days, at least 1
    counted right answer under a section clock in a mixed set within 1.5x pace,
    hard-item proof (when hard items exist), and zero open misses.
  - A `secure` cell turns `due` after 7 days without a counted right answer.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from scoreleak.contract import parse_iso
from scoreleak.exams import ExamPack

RULE: dict[str, Any] = {
    "id": "scoreleak-mastery-v1",
    "window_days": 45,              # judgment: recent evidence window; older attempts only shift the prior
    "prior_rate": 0.75,             # judgment: starting prior before student's own timed rate blends in
    "prior_weight": 4,              # judgment: Bayesian pseudo-count weight (4 assumed answers)
    "prior_blend": 30,              # judgment: blend student's own timed first-sight rate smoothly
    "point_sure": 1.0,              # exact: full credit on first-sight unaided right answer
    "point_unsure": 0.5,            # judgment: half credit when marked unsure
    "point_guess": 0.0,             # exact: a lucky guess proves nothing
    "never_events": 2,              # judgment: fewer than 2 answers in window -> never
    "shaky_estimate": 0.60,         # judgment: open miss + estimate below 60% -> shaky
    "shaky_recent": 4,              # judgment: recent burst check window
    "shaky_recent_misses": 2,       # judgment: 2+ misses in last 4 answers -> shaky
    "secure_estimate": 0.80,        # judgment: target accuracy threshold for mastery
    "secure_days": 3,               # spaced-repetition principle: retrieval across 3 separate days
    "secure_span_days": 3,          # spaced-repetition principle: at least 3 days from first to last
    "timed_points": 1,              # test-day transfer: at least 1 fresh right answer under clock in mixed set
    "budget_factor": 1.5,           # judgment: within 1.5x section seconds-per-question budget
    "hard_points": 2,               # judgment: 2 fresh right answers on hard questions (if hard items exist)
    "due_days": 7,                  # spaced-repetition decay: re-verify secure cells after 7 days
    "mixed_types": 2,               # a session is mixed when it spans 2+ distinct question types
    "cause_close_points": 2,        # judgment: named error cause closes after 2 fresh right answers ...
    "cause_close_days": 2,          # ... on 2 separate calendar days ...
    "cause_close_gap_days": 2,      # ... at least 2 days apart after the last miss of that cause
}

STATE_ORDER = {"shaky": 0, "never": 1, "learning": 2, "due": 3, "secure": 4}

STATE_DESCRIPTIONS = {
    "never": "Not enough recent evidence yet (fewer than 2 answers in the last 45 days).",
    "shaky": "Open miss with estimate under 60%, or 2+ misses in the last 4 answers.",
    "learning": "Progressing, but missing one or more test-day closure requirements.",
    "secure": "Estimate >= 80%, fresh right answers across 3+ days, timed mixed-set proof, hard-item proof, and no open miss.",
    "due": "Was secure, but last counted right answer is over 7 days old — re-verify on one new timed question.",
}


def point_of(event: dict[str, Any], rule: dict[str, Any] = RULE) -> tuple[float, int]:
    """Return (points, misses) earned by one event."""
    if event.get("aided"):
        return 0.0, 0
    if event.get("correct") is not True:
        return 0.0, 1
    if not event.get("fresh"):
        # Redoing an already-seen question never earns a mastery point.
        return 0.0, 0
    conf = event.get("confidence")
    if conf == "guess":
        return float(rule["point_guess"]), 0
    if conf == "unsure":
        return float(rule["point_unsure"]), 0
    return float(rule["point_sure"]), 0


def estimate_of(
    points: float,
    misses: int,
    old_points: float = 0.0,
    old_misses: int = 0,
    prior_rate: float | None = None,
    rule: dict[str, Any] = RULE,
) -> float:
    w = float(rule["prior_weight"])
    base = float(rule["prior_rate"] if prior_rate is None else prior_rate)
    m = (old_points + base * w) / (old_points + old_misses + w)
    return (points + m * w) / (points + misses + w)


def prepare_events(
    attempts: list[dict[str, Any]],
    pack: ExamPack,
    tz_name: str = "UTC",
    rule: dict[str, Any] = RULE,
) -> list[dict[str, Any]]:
    """Enrich attempts chronologically with fresh, in_time, mixed, hard, and local day flags."""
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = timezone.utc

    # Determine which sessions are mixed (2+ distinct question types).
    session_types: dict[str, set[str]] = defaultdict(set)
    for a in attempts:
        if a.get("correct") is not None:
            session_types[a["session_id"]].add(a["qtype"])

    ordered = sorted(
        [a for a in attempts if a.get("correct") is not None],
        key=lambda a: (parse_iso(a["answered_at"]), a["id"]),
    )

    seen_questions: set[str] = set()
    enriched: list[dict[str, Any]] = []
    for a in ordered:
        dt = parse_iso(a["answered_at"])
        qid = a["question_id"]
        fresh = qid not in seen_questions
        seen_questions.add(qid)

        budget = pack.section_budget_seconds(a["section"])
        sec = a.get("seconds")
        in_time = bool(sec is not None and sec <= rule["budget_factor"] * budget)
        mixed = len(session_types[a["session_id"]]) >= rule["mixed_types"]
        hard = bool(
            (a.get("difficulty") or 0) >= pack.hard_level_min
            or (a.get("p_takers") is not None and float(a["p_takers"]) <= 0.50)
        )

        ev = dict(a)
        ev["dt"] = dt
        ev["day"] = dt.astimezone(tz).date()
        ev["fresh"] = fresh
        ev["in_time"] = in_time
        ev["mixed"] = mixed
        ev["hard"] = hard
        enriched.append(ev)

    return enriched


def judge_type_cell(
    events: list[dict[str, Any]],
    now: datetime,
    prior_rate: float | None = None,
    has_hard: bool = True,
    rule: dict[str, Any] = RULE,
) -> tuple[str, dict[str, Any]]:
    """Evaluate one question-type cell under the strict mastery closing rule."""
    cutoff = now - timedelta(days=rule["window_days"])
    unaided = [e for e in events if not e.get("aided")]
    old = [e for e in unaided if e["dt"] < cutoff]
    win = [e for e in unaided if e["dt"] >= cutoff]

    old_pts = sum(point_of(e, rule)[0] for e in old)
    old_mis = sum(point_of(e, rule)[1] for e in old)

    scored: list[tuple[dict[str, Any], float, int]] = []
    for e in win:
        p, m = point_of(e, rule)
        scored.append((e, p, m))

    pts = sum(p for _, p, _ in scored)
    mis = sum(m for _, _, m in scored)
    est = estimate_of(pts, mis, old_pts, old_mis, prior_rate=prior_rate, rule=rule)

    point_days = sorted({e["day"] for e, p, _ in scored if p > 0})
    span_days = (point_days[-1] - point_days[0]).days if len(point_days) >= 2 else 0

    # Open miss: a miss NOT followed by a counted point on a DIFFERENT question on a LATER calendar day.
    open_miss = None
    for idx, (e, _, m) in enumerate(scored):
        if not m:
            continue
        closed_by_later = any(
            later_p > 0 and later_e["question_id"] != e["question_id"] and later_e["day"] > e["day"]
            for later_e, later_p, _ in scored[idx + 1 :]
        )
        if not closed_by_later:
            open_miss = e

    timed_pts = [
        e for e, p, _ in scored
        if p > 0 and e.get("clock") == "section" and e.get("mixed") and e.get("in_time")
    ]
    hard_pts = [e for e, p, _ in scored if p > 0 and e.get("hard")]
    last_point_dt = max((e["dt"] for e, p, _ in scored if p > 0), default=None)
    recent = scored[-rule["shaky_recent"] :]
    recent_misses = sum(m for _, _, m in recent)

    facts: dict[str, Any] = {
        "answers": len(win),
        "right": sum(1 for e in win if e["correct"] is True),
        "missed": sum(1 for e in win if e["correct"] is False),
        "fresh_answers": sum(1 for e in win if e["fresh"]),
        "points": round(pts, 2),
        "misses": mis,
        "estimate": round(est, 4),
        "point_days": len(point_days),
        "span_days": span_days,
        "timed_points": len(timed_pts),
        "hard_points": len(hard_pts),
        "open_miss_id": open_miss["id"] if open_miss else None,
        "open_miss_question": open_miss["question_id"] if open_miss else None,
        "last_point_at": last_point_dt.isoformat(timespec="seconds") if last_point_dt else None,
        "missing": [],
    }

    if len(win) < rule["never_events"]:
        facts["missing"] = [f"{len(win)} of {rule['never_events']} answers in the last {rule['window_days']} days"]
        return "never", facts

    if (open_miss and est < rule["shaky_estimate"]) or recent_misses >= rule["shaky_recent_misses"]:
        if open_miss:
            facts["missing"] = ["1 new first-sight right answer on a later day to close open miss"]
        else:
            facts["missing"] = [f"{recent_misses} misses in last {len(recent)} answers"]
        return "shaky", facts

    missing: list[str] = []
    if est < rule["secure_estimate"]:
        missing.append(f"estimate {round(est * 100)}% (need {round(rule['secure_estimate'] * 100)}%)")
    if len(point_days) < rule["secure_days"]:
        missing.append(f"counted right answers on {len(point_days)} of {rule['secure_days']} days")
    elif span_days < rule["secure_span_days"]:
        missing.append(f"first to last right answer spans {span_days} of {rule['secure_span_days']} days")
    if len(timed_pts) < rule["timed_points"]:
        missing.append("1 first-sight right answer under a section clock in a mixed set, inside pace")
    if has_hard and len(hard_pts) < rule["hard_points"]:
        missing.append(f"{len(hard_pts)} of {rule['hard_points']} first-sight right answers on hard items")
    if open_miss:
        missing.append("1 new first-sight right answer on a different question on a later day since last miss")

    facts["missing"] = missing
    if missing:
        return "learning", facts

    if last_point_dt and (now - last_point_dt) > timedelta(days=rule["due_days"]):
        facts["missing"] = [f"1 new timed question to re-verify (last counted point > {rule['due_days']} days ago)"]
        return "due", facts

    return "secure", facts


def judge_cause_cell(
    cause_id: str,
    all_events: list[dict[str, Any]],
    now: datetime,
    rule: dict[str, Any] = RULE,
) -> tuple[str, dict[str, Any]]:
    """Judge closure state of a diagnosed error cause.

    A cause closes only after `cause_close_points` (2) fresh, unaided, on-pace
    right answers on affected question types across `cause_close_days` (2)
    calendar days at least `cause_close_gap_days` (2) apart AFTER the last miss
    carrying that cause.
    """
    cause_misses = [
        e for e in all_events
        if e["correct"] is False
        and not e.get("aided")
        and (e.get("cause") == cause_id or e.get("secondary_cause") == cause_id)
    ]
    if not cause_misses:
        return "never", {
            "misses": 0,
            "points_since": 0,
            "point_days": 0,
            "span_days": 0,
            "last_miss_at": None,
            "missing": ["no misses diagnosed with this cause"],
        }

    last_miss = max(cause_misses, key=lambda e: e["dt"])
    affected_types = {e["qtype"] for e in cause_misses}
    missed_qids = {e["question_id"] for e in cause_misses}

    after_right = [
        e for e in all_events
        if e["correct"] is True
        and e["fresh"]
        and not e.get("aided")
        and e["qtype"] in affected_types
        and e["question_id"] not in missed_qids
        and e["day"] > last_miss["day"]
        and (e["in_time"] or e["seconds"] is None)
    ]
    days = sorted({e["day"] for e in after_right})
    span = (days[-1] - days[0]).days if len(days) >= 2 else 0

    facts: dict[str, Any] = {
        "misses": len(cause_misses),
        "affected_types": sorted(affected_types),
        "points_since": len(after_right),
        "point_days": len(days),
        "span_days": span,
        "last_miss_at": last_miss["dt"].isoformat(timespec="seconds"),
        "missing": [],
    }

    need_pts = rule["cause_close_points"]
    need_days = rule["cause_close_days"]
    need_gap = rule["cause_close_gap_days"]

    if len(after_right) >= need_pts and len(days) >= need_days and span >= need_gap:
        last_pt = max(e["dt"] for e in after_right)
        if (now - last_pt) > timedelta(days=rule["due_days"]):
            facts["missing"] = ["1 new question to confirm fix stays closed (> 7 days old)"]
            return "due", facts
        return "secure", facts

    if not after_right:
        facts["missing"] = [
            f"0 of {need_pts} new first-sight right answers on affected types after {last_miss['day'].isoformat()}"
        ]
        return "shaky", facts

    if len(after_right) < need_pts:
        facts["missing"].append(f"{len(after_right)} of {need_pts} new first-sight right answers since last miss")
    if len(days) < need_days:
        facts["missing"].append(f"right answers on {len(days)} of {need_days} separate days")
    elif span < need_gap:
        facts["missing"].append(f"days span {span} of {need_gap} days apart")
    return "learning", facts


def build_mastery_ledger(
    attempts: list[dict[str, Any]],
    pack: ExamPack,
    now: datetime | None = None,
    tz_name: str = "UTC",
    rule: dict[str, Any] = RULE,
) -> dict[str, Any]:
    """Compute mastery state and 'misses a test' stake for every question type and diagnosed cause."""
    events = prepare_events(attempts, pack, tz_name=tz_name, rule=rule)
    ref_now = now or (max((e["dt"] for e in events), default=datetime.now(timezone.utc)))

    # Student's own timed first-sight section rates blended with prior_rate.
    sec_right: Counter[str] = Counter()
    sec_total: Counter[str] = Counter()
    for e in events:
        if e["fresh"] and not e["aided"] and e["clock"] == "section":
            sec_total[e["section"]] += 1
            if e["correct"]:
                sec_right[e["section"]] += 1

    k = float(rule["prior_blend"])
    base = float(rule["prior_rate"])
    section_priors = {
        s["id"]: (sec_right[s["id"]] + k * base) / (sec_total[s["id"]] + k)
        for s in pack.sections
    }

    by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
    hard_in_type: Counter[str] = Counter()
    for e in events:
        by_type[e["qtype"]].append(e)
        if e["hard"]:
            hard_in_type[e["qtype"]] += 1

    type_cells: list[dict[str, Any]] = []
    for qt in pack.types:
        tid = qt["id"]
        evs = by_type.get(tid, [])
        prior = section_priors.get(qt["section"], base)
        state, facts = judge_type_cell(evs, ref_now, prior_rate=prior, has_hard=hard_in_type[tid] > 0, rule=rule)
        weight = float(qt["test_weight"])
        misses_per_test = round(weight * (1.0 - facts["estimate"]), 2)
        type_cells.append(
            {
                "id": f"type:{tid}",
                "kind": "type",
                "type_id": tid,
                "section": qt["section"],
                "label": qt["name"],
                "state": state,
                "test_weight": weight,
                "misses_per_test": misses_per_test,
                **facts,
            }
        )

    type_cells.sort(key=lambda c: (-c["misses_per_test"], STATE_ORDER[c["state"]], c["label"]))

    cause_cells: list[dict[str, Any]] = []
    total_answered = sum(1 for e in events if not e["aided"])
    scored_q = float(pack.scale.get("scored_questions") or sum(s["scored_questions_per_test"] for s in pack.sections))
    for c in pack.causes:
        cid = c["id"]
        state, facts = judge_cause_cell(cid, events, ref_now, rule=rule)
        rate = (facts["misses"] / total_answered) if total_answered else 0.0
        est_misses_per_test = round(rate * scored_q, 2) if state not in ("secure",) else 0.0
        cause_cells.append(
            {
                "id": f"cause:{cid}",
                "kind": "cause",
                "cause_id": cid,
                "label": c["label"],
                "stage": c["stage"],
                "description": c["description"],
                "state": state,
                "misses_per_test": est_misses_per_test,
                **facts,
            }
        )

    cause_cells.sort(key=lambda c: (-c["misses_per_test"], -c["misses"], c["label"]))

    summary_counts = Counter(c["state"] for c in type_cells)
    return {
        "rule": RULE,
        "state_descriptions": STATE_DESCRIPTIONS,
        "as_of": ref_now.isoformat(timespec="seconds"),
        "summary": {s: summary_counts.get(s, 0) for s in ("shaky", "learning", "due", "secure", "never")},
        "types": type_cells,
        "causes": cause_cells,
    }
