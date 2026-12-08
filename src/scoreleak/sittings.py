"""Rebuild true study sittings from section timestamps.

Analysis rule: a prep platform's "full test" is frequently taken in pieces
across multiple days. Never infer stamina or fatigue from platform test labels;
rebuild sittings directly from section start and end times. Two timed sections
belong to the same sitting if and only if the next section begins within
`sitting_gap_minutes` (default 20) of the previous section ending.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from scoreleak.contract import parse_iso
from scoreleak.exams import ExamPack


def _section_blocks(attempts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group timed attempts by session_id into concrete section blocks with start/end times."""
    by_session: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for a in attempts:
        if a.get("clock") != "section" or a.get("mode") == "replay":
            continue
        by_session[a["session_id"]].append(a)

    blocks: list[dict[str, Any]] = []
    for sid, rows in by_session.items():
        rows_sorted = sorted(rows, key=lambda r: r["answered_at"])
        answered = [r for r in rows_sorted if r["correct"] is not None]
        if not answered:
            continue
        starts = [parse_iso(r["session_started_at"]) for r in rows_sorted if r.get("session_started_at")]
        ends = [parse_iso(r["session_ended_at"]) for r in rows_sorted if r.get("session_ended_at")]
        first_at = parse_iso(rows_sorted[0]["answered_at"])
        last_at = parse_iso(rows_sorted[-1]["answered_at"])
        dur_sec = sum(r.get("seconds") or 60 for r in rows_sorted)
        started_at = min(starts) if starts else first_at - timedelta(seconds=min(dur_sec, 3600))
        ended_at = max(ends) if ends else last_at

        right = sum(1 for r in answered if r["correct"] is True)
        sec_counts: dict[str, int] = defaultdict(int)
        for r in answered:
            sec_counts[r["section"]] += 1
        primary_section = max(sec_counts.items(), key=lambda kv: kv[1])[0]
        platform_test_id = next((r["platform_test_id"] for r in rows_sorted if r.get("platform_test_id")), None)

        blocks.append(
            {
                "session_id": sid,
                "section": primary_section,
                "platform_test_id": platform_test_id,
                "started_at": started_at,
                "ended_at": ended_at,
                "answered": len(answered),
                "right": right,
                "missed": len(answered) - right,
                "accuracy": round(right / len(answered), 4),
            }
        )

    blocks.sort(key=lambda b: (b["started_at"], b["session_id"]))
    return blocks


def rebuild_sittings(attempts: list[dict[str, Any]], pack: ExamPack) -> dict[str, Any]:
    """Rebuild chronological sittings and compute stamina/fatigue & stitched-test warnings."""
    blocks = _section_blocks(attempts)
    gap_limit = timedelta(minutes=pack.sitting_gap_minutes)

    sittings: list[dict[str, Any]] = []
    cur: list[dict[str, Any]] = []

    for blk in blocks:
        if not cur:
            cur = [blk]
            continue
        prev = cur[-1]
        gap = blk["started_at"] - prev["ended_at"]
        if gap <= gap_limit:
            cur.append(blk)
        else:
            sittings.append(_finalize_sitting(len(sittings) + 1, cur))
            cur = [blk]
    if cur:
        sittings.append(_finalize_sitting(len(sittings) + 1, cur))

    # Detect platform "full tests" that were actually split across multiple real sittings.
    pt_sittings: dict[str, set[str]] = defaultdict(set)
    pt_sections: dict[str, int] = defaultdict(int)
    for sit in sittings:
        for blk in sit["sections"]:
            pt = blk.get("platform_test_id")
            if pt:
                pt_sittings[pt].add(sit["id"])
                pt_sections[pt] += 1

    stitched_tests = [
        {
            "platform_test_id": pt,
            "sections": pt_sections[pt],
            "real_sittings": len(sids),
            "sitting_ids": sorted(sids),
        }
        for pt, sids in sorted(pt_sittings.items())
        if len(sids) > 1
    ]

    # Fresh (position 1) vs back-to-back (position 2+) stamina comparison.
    fresh_right = fresh_total = 0
    b2b_right = b2b_total = 0
    b2b_sections = 0
    fresh_sections = 0
    by_position: dict[int, dict[str, int]] = defaultdict(lambda: {"sections": 0, "answered": 0, "right": 0})

    for sit in sittings:
        for idx, blk in enumerate(sit["sections"], start=1):
            by_position[idx]["sections"] += 1
            by_position[idx]["answered"] += blk["answered"]
            by_position[idx]["right"] += blk["right"]
            if idx == 1:
                fresh_sections += 1
                fresh_right += blk["right"]
                fresh_total += blk["answered"]
            else:
                b2b_sections += 1
                b2b_right += blk["right"]
                b2b_total += blk["answered"]

    max_consecutive = max((len(s["sections"]) for s in sittings), default=0)
    full_test_sections = sum(1 for item in pack.test_day_timer if item.get("kind") == "section")

    return {
        "sitting_gap_minutes": pack.sitting_gap_minutes,
        "sittings": sittings,
        "max_consecutive_sections": max_consecutive,
        "target_test_sections": full_test_sections,
        "stitched_tests": stitched_tests,
        "stamina": {
            "fresh_sections": fresh_sections,
            "fresh_answered": fresh_total,
            "fresh_accuracy": round(fresh_right / fresh_total, 4) if fresh_total else None,
            "back_to_back_sections": b2b_sections,
            "back_to_back_answered": b2b_total,
            "back_to_back_accuracy": round(b2b_right / b2b_total, 4) if b2b_total else None,
            "drop_points": (
                round(((b2b_right / b2b_total) - (fresh_right / fresh_total)) * 100, 1)
                if fresh_total and b2b_total
                else None
            ),
            "by_position": [
                {
                    "position": pos,
                    "sections": d["sections"],
                    "answered": d["answered"],
                    "accuracy": round(d["right"] / d["answered"], 4) if d["answered"] else None,
                }
                for pos, d in sorted(by_position.items())
            ],
        },
    }


def _finalize_sitting(num: int, blocks: list[dict[str, Any]]) -> dict[str, Any]:
    total_ans = sum(b["answered"] for b in blocks)
    total_right = sum(b["right"] for b in blocks)
    sections_out = []
    for idx, b in enumerate(blocks, start=1):
        gap_min = None
        if idx > 1:
            gap_min = round((b["started_at"] - blocks[idx - 2]["ended_at"]).total_seconds() / 60.0, 1)
        sections_out.append(
            {
                "position": idx,
                "session_id": b["session_id"],
                "section": b["section"],
                "platform_test_id": b["platform_test_id"],
                "started_at": b["started_at"].isoformat(timespec="seconds"),
                "ended_at": b["ended_at"].isoformat(timespec="seconds"),
                "gap_from_prev_min": gap_min,
                "answered": b["answered"],
                "right": b["right"],
                "missed": b["missed"],
                "accuracy": b["accuracy"],
            }
        )
    return {
        "id": f"sitting-{num}",
        "date": blocks[0]["started_at"].date().isoformat(),
        "started_at": blocks[0]["started_at"].isoformat(timespec="seconds"),
        "ended_at": blocks[-1]["ended_at"].isoformat(timespec="seconds"),
        "section_count": len(blocks),
        "answered": total_ans,
        "right": total_right,
        "missed": total_ans - total_right,
        "accuracy": round(total_right / total_ans, 4) if total_ans else None,
        "sections": sections_out,
    }
