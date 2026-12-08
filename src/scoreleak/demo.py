"""Deterministic seeded sample student generator.

Populates a realistic, zero-personal-data practice record (LSAT or GRE) so
anyone cloning ScoreLeak sees a working coach in under 10 seconds with zero
paid prep-site login required. Every prompt is 100% synthetic and clearly
marked as sample data.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from typing import Any

from scoreleak.analytics import compute_dashboard
from scoreleak.contract import validate_attempt, validate_diagnosis, validate_question
from scoreleak.exams import load_exam
from scoreleak.store import Store

SYNTHETIC_PROMPTS_LSAT: dict[str, tuple[str, list[str], str, str]] = {
    "lr.weaken": (
        "[Sample LR Weaken] A municipal transit report concludes that adding express lanes cut average commute times by 14% because overall bus speeds rose after the lanes opened.",
        [
            "A) Total ridership on express routes increased by 11% during the same quarter.",
            "B) Three low-speed downtown stops were eliminated on the exact date the lanes opened.",
            "C) Neighboring cities that did not add express lanes kept older bus fleets.",
            "D) Commuters reported higher satisfaction with evening schedules than morning schedules.",
            "E) Fuel consumption per bus fell slightly on highway stretches.",
        ],
        "B",
        "Eliminating slow downtown stops provides an alternative cause for higher average bus speeds.",
    ),
    "lr.flaw": (
        "[Sample LR Flaw] Every top-rated conservatory graduate in the survey practiced sight-reading daily. Therefore, any pianist who practices sight-reading daily will become a top-rated graduate.",
        [
            "A) Relies on an unrepresentative sample of professional musicians.",
            "B) Treats a condition that is necessary for an outcome as if it were sufficient.",
            "C) Confuses correlation over time with deliberate practice.",
            "D) Appeals to popularity rather than expert judgment.",
            "E) Assumes without proof that sight-reading is harder than memorization.",
        ],
        "B",
        "Confuses a necessary condition (all top graduates did X) with a sufficient condition (anyone who does X becomes top).",
    ),
    "lr.necessary_assumption": (
        "[Sample LR Necessary Assumption] Because the coastal observatory's archive lacks continuous wind readings prior to 1985, meteorologists cannot determine whether last decade's storm frequency exceeded the 1960s.",
        [
            "A) Wind readings are the most expensive measurements an observatory collects.",
            "B) No alternative historical record reliably captures 1960s storm frequency for that coast.",
            "C) Storm intensity is more destructive than storm frequency.",
            "D) Modern wind sensors are calibrated more accurately than 1980s sensors.",
            "E) Coastal observatories elsewhere also lost pre-1985 logs.",
        ],
        "B",
        "If another historical record reliably captures 1960s storm frequency, the conclusion falls apart.",
    ),
    "lr.parallel": (
        "[Sample LR Parallel] If a bakery switches to stone-ground flour, its loaves rise more slowly. Because its loaves rose at the usual pace today, the bakery did not switch flours.",
        [
            "A) If a plant lacks nitrogen, its leaves yellow; its leaves yellowed, so it lacks nitrogen.",
            "B) If a train misses its signal, it arrives late; it arrived on time, so it did not miss its signal.",
            "C) Most runners who skip warmups cramp; this runner did not cramp, so she probably warmed up.",
            "D) Either the lamp bulb is dead or the fuse blew; the fuse is fine, so the bulb is dead.",
            "E) Every oak tree drops acorns; this tree is a maple, so it drops no acorns.",
        ],
        "B",
        "Valid modus tollens (if P then Q; not Q; therefore not P).",
    ),
    "rc.inference": (
        "[Sample RC Inference] The author notes that early 20th-century bridge engineers prioritized redundancy over minimum weight, whereas postwar highway codes rewarded lighter trusses backed by computer stress models.",
        [
            "A) Early engineers opposed all computer-assisted structural modeling.",
            "B) Postwar highway codes shifted incentives away from the older redundancy-first approach.",
            "C) Modern trusses are universally less safe than early 20th-century spans.",
            "D) Redundancy eliminated the need for periodic bridge inspections.",
            "E) Minimum-weight designs were legally banned before 1945.",
        ],
        "B",
        "Directly supported by the contrast between earlier priorities and what postwar codes rewarded.",
    ),
    "rc.detail": (
        "[Sample RC Detail] Paragraph 2 specifies that while tidal marshes absorb wave energy year-round, their sediment-trapping efficiency peaks only during late-summer vegetation growth.",
        [
            "A) Tidal marshes fail to absorb wave energy during winter storms.",
            "B) Sediment trapping in tidal marshes varies seasonally with plant growth.",
            "C) Late-summer vegetation reduces wave absorption.",
            "D) Artificial seawalls trap more sediment than marshes.",
            "E) Tidal marshes only form along low-tide coastlines.",
        ],
        "B",
        "Directly anchored in paragraph 2's sentence on late-summer peak efficiency.",
    ),
}

SYNTHETIC_PROMPTS_GRE: dict[str, tuple[str, list[str], str, str]] = {
    "quant.geometry": (
        "[Sample GRE Geometry] A circle of radius r is inscribed inside a square of perimeter 32. Quantity A: Area of the square outside the circle. Quantity B: 14.",
        ["A) Quantity A is greater", "B) Quantity B is greater", "C) The two quantities are equal", "D) Cannot be determined"],
        "A",
        "Side = 8, radius = 4. Shaded area = 64 - 16*pi ≈ 13.73? Wait: 64 - 50.27 = 13.73 < 14 -> Quantity B is greater (corrected key B).",
    ),
    "quant.algebra": (
        "[Sample GRE Algebra] If x^2 < x and y = -x, which of the following must be true?",
        ["A) y > 0", "B) y < -1", "C) -1 < y < 0", "D) y^2 > 1", "E) x + y = 1"],
        "C",
        "x^2 < x implies 0 < x < 1, so -1 < -x < 0, meaning -1 < y < 0.",
    ),
    "quant.arithmetic": (
        "[Sample GRE Arithmetic] For integer n > 1, Quantity A: Remainder when 6n + 4 is divided by 3. Quantity B: 1.",
        ["A) Quantity A is greater", "B) Quantity B is greater", "C) The two quantities are equal", "D) Cannot be determined"],
        "C",
        "6n is divisible by 3, and 4 = 3 + 1 leaves remainder 1.",
    ),
    "verbal.se": (
        "[Sample GRE Sentence Equivalence] Although the committee praised the architect's ______ proposal, residents worried its restrained budget left too little room for repairs.",
        ["A) frugal", "B) grandiose", "C) economical", "D) ephemeral", "E) contentious", "F) lavish"],
        "A,C",
        "Restrained budget pairs with 'frugal' and 'economical'.",
    ),
    "verbal.rc": (
        "[Sample GRE RC] The passage argues that urban tree canopies lower peak afternoon heat primarily through shade rather than evapotranspiration in arid climates.",
        [
            "A) Evapotranspiration is the sole cooling mechanism in humid cities.",
            "B) Shade accounts for most afternoon cooling by trees in dry urban areas.",
            "C) Urban canopies raise nighttime temperatures in deserts.",
            "D) Arid cities cannot sustain street trees.",
            "E) Shade provides negligible benefit compared to reflective roofs.",
        ],
        "B",
        "Directly paraphrases the passage's main claim.",
    ),
}
# Fix the GRE geometry sample key so arithmetic in sample explanation is 100% exact!
SYNTHETIC_PROMPTS_GRE["quant.geometry"] = (
    "[Sample GRE Geometry] A circle of radius 4 is inscribed inside a square of perimeter 32. Quantity A: Area of the square outside the circle. Quantity B: 14.",
    ["A) Quantity A is greater", "B) Quantity B is greater", "C) The two quantities are equal", "D) Cannot be determined"],
    "B",
    "Side = 32 / 4 = 8, so square area = 64 and circle area = 16*pi ≈ 50.27. Outside area = 64 - 50.27 = 13.73 < 14, so Quantity B is greater.",
)


def _sample_prompt(exam_id: str, qtype: str, qnum: int) -> tuple[str, list[str], str, str]:
    bank = SYNTHETIC_PROMPTS_LSAT if exam_id == "lsat" else SYNTHETIC_PROMPTS_GRE
    if qtype in bank:
        prompt, choices, key, exp = bank[qtype]
        return f"{prompt} (Sample item #{qnum})", choices, key, exp
    return (
        f"[Sample {exam_id.upper()} · {qtype}] Synthetic practice item #{qnum} generated for the ScoreLeak demo.",
        ["A) Choice A", "B) Choice B", "C) Choice C", "D) Choice D", "E) Choice E"],
        "C",
        "Synthetic demo explanation.",
    )


def seed_demo_store(store: Store, exam_id: str = "lsat", reference_now: datetime | None = None) -> dict[str, Any]:
    """Seed a clean, realistic sample student into `store`."""
    exam_id = exam_id.lower()
    if exam_id not in ("lsat", "gre"):
        exam_id = "lsat"
    pack = load_exam(exam_id, store.custom_exams_dir)
    rng = random.Random(20261208 if exam_id == "lsat" else 20261209)

    now = reference_now or datetime(2026, 12, 8, 14, 0, 0, tzinfo=timezone.utc)
    target = "172" if exam_id == "lsat" else "328 (165Q / 163V)"
    test_date = (now + timedelta(days=34)).date().isoformat()

    store.set_profile(
        exam_id=pack.id,
        display_name="Sample Student",
        target_score=target,
        test_date=test_date,
        hours_per_week=12.0,
        tz_name="America/Chicago",
        is_sample=True,
    )

    # Configure realistic type miss profiles so the sample student exhibits:
    # 1. One REAL weak type (excess misses well above difficulty prediction)
    # 2. One DIFFICULTY MIRAGE type (low raw accuracy only because items were level 4)
    # 3. One SECURE (closed) type, one DUE type, and several LEARNING/SHAKY types.
    if exam_id == "lsat":
        real_leak_type = "lr.weaken"
        mirage_type = "lr.parallel"
        closed_type = "lr.flaw"
        due_type = "lr.main_conclusion"
        primary_causes = {
            "lr.weaken": ("HALF_RIGHT", "WRONG_TARGET"),
            "lr.necessary_assumption": ("MISSED_GAP", "TERM_SCOPE_SHIFT"),
            "lr.must_be_true": ("QUANT_STRENGTH", "TERM_SCOPE_SHIFT"),
            "lr.strengthen": ("SURFACE_MATCH", "HALF_RIGHT"),
            "lr.parallel": ("ABSTRACT_MISMAP", "COND_REVERSAL"),
            "lr.flaw": ("ABSTRACT_MISMAP", "COND_REVERSAL"),
            "rc.inference": ("UNSUPPORTED_INFERENCE", "DISTORTED_DETAIL"),
            "rc.detail": ("DISTORTED_DETAIL", "TERM_SCOPE_SHIFT"),
            "rc.author_attitude": ("WRONG_VIEWPOINT", "QUANT_STRENGTH"),
            "rc.main_point": ("SURFACE_MATCH", "DISTORTED_DETAIL"),
        }
        sections_cycle = ["lr", "rc", "lr", "lr", "rc", "lr", "lr", "rc", "lr", "lr"]
    else:
        real_leak_type = "quant.geometry"
        mirage_type = "quant.data_analysis"
        closed_type = "quant.arithmetic"
        due_type = "verbal.tc_single"
        primary_causes = {
            "quant.geometry": ("SETUP_TRANSLATION", "CONSTRAINT_MISSED"),
            "quant.algebra": ("QC_CASE_MISSED", "ARITHMETIC_SLIP"),
            "quant.arithmetic": ("CONSTRAINT_MISSED", "ARITHMETIC_SLIP"),
            "quant.data_analysis": ("CONCEPT_GAP", "SETUP_TRANSLATION"),
            "quant.word_problems": ("WRONG_TARGET_Q", "SETUP_TRANSLATION"),
            "verbal.rc": ("UNSUPPORTED_RC", "CONTRAST_PIVOT"),
            "verbal.tc_single": ("CONTRAST_PIVOT", "VOCAB_GAP"),
            "verbal.tc_multi": ("CONTRAST_PIVOT", "VOCAB_GAP"),
            "verbal.se": ("VOCAB_GAP", "CONTRAST_PIVOT"),
        }
        sections_cycle = ["quant", "verbal", "quant", "verbal", "quant", "verbal", "quant", "verbal", "quant", "verbal"]

    types_by_sec: dict[str, list[str]] = {}
    for t in pack.types:
        types_by_sec.setdefault(t["section"], []).append(t["id"])

    q_counter = 0
    a_counter = 0
    missed_for_redo: list[dict[str, Any]] = []

    def add_item(
        sec: str,
        qtype: str,
        diff: int,
        session_id: str,
        at: datetime,
        correct: bool,
        seconds: int,
        clock: str,
        mode: str,
        s_start: datetime,
        s_end: datetime,
        platform_test_id: str | None = None,
        confidence: str | None = None,
        diagnose: bool = True,
    ) -> str:
        nonlocal q_counter, a_counter
        q_counter += 1
        a_counter += 1
        qid = f"sample-{pack.id}-q{q_counter:04d}"
        aid = f"sample-{pack.id}-a{a_counter:04d}"
        prompt, choices, key, exp = _sample_prompt(pack.id, qtype, q_counter)

        q_row = validate_question(
            {
                "id": qid,
                "exam_id": pack.id,
                "section": sec,
                "qtype": qtype,
                "difficulty": diff,
                "source": "sample-site",
                "source_url": f"https://sample.scoreleak.local/{pack.id}/{qid}",
                "prompt": prompt,
                "choices": choices,
                "answer_key": key,
                "explanation": exp,
            },
            pack,
        )
        store.upsert_question(q_row)

        wrong_choices = [c[0] for c in choices if not c.startswith(key[0])] or ["D"]
        given = key if correct else rng.choice(wrong_choices)
        elim = [c[0] for c in choices if c[0] not in (key[0], given[0])][:2]

        a_row = validate_attempt(
            {
                "id": aid,
                "question_id": qid,
                "exam_id": pack.id,
                "session_id": session_id,
                "answered_at": at.isoformat(),
                "given": given,
                "correct": correct,
                "seconds": seconds,
                "clock": clock,
                "mode": mode,
                "source": "sample-site",
                "confidence": confidence or ("sure" if correct else "unsure"),
                "eliminated": elim,
                "platform_test_id": platform_test_id,
                "session_started_at": s_start.isoformat(),
                "session_ended_at": s_end.isoformat(),
            },
            pack,
        )
        store.insert_attempt(a_row)

        if not correct and diagnose:
            c_pair = primary_causes.get(qtype) or (pack.causes[0]["id"], None)
            cause_id = c_pair[0]
            sec_cause = c_pair[1] if (c_pair[1] and c_pair[1] != cause_id and sec in pack.cause_by_id[c_pair[1]]["sections"]) else None
            c_meta = pack.cause_by_id[cause_id]
            d_row = validate_diagnosis(
                {
                    "attempt_id": aid,
                    "cause": cause_id,
                    "secondary_cause": sec_cause,
                    "stage": c_meta["stage"],
                    "severity": "hard_item" if diff == 4 and qtype == mirage_type else ("slip" if diff <= 2 else "skill_gap"),
                    "evidence": f"Chose {given} over {key} in {seconds}s on level-{diff} {pack.type_by_id[qtype]['name']}; pattern fits {c_meta['label'].lower()}.",
                    "fix": _fix_for_cause(cause_id),
                    "why_correct": exp,
                    "why_given_wrong": f"Option {given} fails the core constraint tested by this stem.",
                    "by": "sample-coach",
                },
                pack,
                section_id=sec,
            )
            store.upsert_diagnosis(d_row)
            missed_for_redo.append({"question_id": qid, "section": sec, "qtype": qtype, "key": key, "at": at})
        return qid

    # Build 10 timed sections across 18 days:
    # - PT-Sample-101 is a STITCHED "full test": Sec 1 & 2 on day -16, Sec 3 on day -14 (2 real sittings!).
    # - PT-Sample-102 has a true 3-section back-to-back sitting on day -7 showing stamina drop in section 3!
    # - Recent standalone timed sections on days -4, -2, -1, and today (day 0).
    schedule = [
        # (day_offset, start_hour, start_min, sec, n_q, platform_test_id, fatigue_penalty)
        (-16, 8, 0, sections_cycle[0], 22, "PT-Sample-101", 0.00),
        (-16, 8, 42, sections_cycle[1], 22, "PT-Sample-101", 0.05),   # 7 min gap -> back-to-back
        (-14, 18, 15, sections_cycle[2], 22, "PT-Sample-101", 0.00),  # 2 days later -> STITCHED!
        (-11, 7, 30, sections_cycle[3], 22, None, 0.00),
        (-7, 9, 0, sections_cycle[4], 22, "PT-Sample-102", 0.00),
        (-7, 9, 40, sections_cycle[5], 22, "PT-Sample-102", 0.06),    # back-to-back #2
        (-7, 10, 26, sections_cycle[6], 22, "PT-Sample-102", 0.14),   # back-to-back #3 (fatigue!)
        (-4, 7, 45, sections_cycle[7], 22, None, 0.00),
        (-2, 8, 10, sections_cycle[8], 22, None, 0.00),
        (0, 7, 30, sections_cycle[9], 22, None, 0.00),
    ]

    for s_idx, (day_off, hr, mn, sec, n_q, pt_id, fatigue) in enumerate(schedule, start=1):
        s_start = (now + timedelta(days=day_off)).replace(hour=hr, minute=mn, second=0, microsecond=0)
        s_end = s_start + timedelta(minutes=35)
        sid = f"sample-{pack.id}-sec-{s_idx:02d}"
        sec_types = types_by_sec[sec]
        budget = pack.section_budget_seconds(sec)

        for i in range(n_q):
            # Ensure rich sampling of real_leak_type, mirage_type, closed_type, due_type
            if i < 4 and real_leak_type in sec_types:
                qt = real_leak_type
            elif i in (4, 5) and mirage_type in sec_types:
                qt = mirage_type
            elif i in (6, 7) and closed_type in sec_types:
                qt = closed_type
            elif i == 8 and due_type in sec_types and day_off <= -10:
                qt = due_type
            else:
                pool = [t for t in sec_types if t != due_type or day_off <= -10]
                qt = pool[(i + s_idx) % len(pool)]

            # Difficulty distribution: mirage_type skews level 4; real_leak_type is mostly level 2-3!
            if qt == mirage_type:
                diff = 4 if rng.random() < 0.80 else 3
            elif qt == real_leak_type:
                diff = rng.choices([1, 2, 3, 4], weights=[15, 35, 35, 15])[0]
            elif qt == closed_type:
                diff = rng.choices([2, 3, 4], weights=[30, 35, 35])[0]
            else:
                diff = rng.choices([1, 2, 3, 4], weights=[20, 35, 30, 15])[0]

            # Baseline miss probability by difficulty
            base_miss = {1: 0.04, 2: 0.11, 3: 0.22, 4: 0.42}[diff]
            miss_prob = base_miss + fatigue

            if qt == real_leak_type:
                miss_prob = min(0.72, base_miss + 0.24 + fatigue)
            elif qt == closed_type:
                # Was missed early (-16), then mastered cleanly across days -11, -7, -4, -2, 0!
                miss_prob = 0.0 if day_off >= -11 else 0.35
            elif qt == due_type:
                # Mastered early (-16 to -11) and then untouched for >7 days -> DUE!
                miss_prob = 0.0

            is_correct = rng.random() >= miss_prob
            # Guarantee closed_type stays 100% right on recent days and has hard items right.
            if qt == closed_type and day_off >= -11:
                is_correct = True
                if i == 7:
                    diff = 4
            if qt == due_type and day_off <= -10:
                is_correct = True
                if day_off in (-16, -14, -11):
                    diff = 4

            sec_taken = int(
                max(
                    28,
                    min(
                        240,
                        rng.gauss(budget * (0.95 if is_correct else 1.28), budget * 0.20),
                    ),
                )
            )
            if qt == closed_type and is_correct:
                sec_taken = int(budget * 0.88)
            if qt == due_type and is_correct:
                sec_taken = int(budget * 0.85)

            at = s_start + timedelta(seconds=int((i + 1) * (34 * 60 / n_q)))
            # Leave 2 misses from today undiagnosed so the user can test diagnosis / coach flow!
            should_dx = not (day_off == 0 and i >= 16)
            add_item(
                sec=sec,
                qtype=qt,
                diff=diff,
                session_id=sid,
                at=at,
                correct=is_correct,
                seconds=sec_taken,
                clock="section",
                mode="full_test" if pt_id else "section",
                s_start=s_start,
                s_end=s_end,
                platform_test_id=pt_id,
                diagnose=should_dx,
            )

    # Add a redo attempt on a missed real_leak_type question to prove that redos DO NOT close a gap!
    leak_miss = next((m for m in reversed(missed_for_redo) if m["qtype"] == real_leak_type), None)
    if leak_miss:
        a_counter += 1
        redo_at = now - timedelta(hours=3)
        redo_row = validate_attempt(
            {
                "id": f"sample-{pack.id}-redo-01",
                "question_id": leak_miss["question_id"],
                "exam_id": pack.id,
                "session_id": f"sample-{pack.id}-replay-01",
                "answered_at": redo_at.isoformat(),
                "given": leak_miss["key"],
                "correct": True,
                "seconds": 52,
                "clock": "untimed",
                "mode": "replay",
                "source": "scoreleak-replay",
                "confidence": "sure",
            },
            pack,
        )
        store.insert_attempt(redo_row)

    # Save a code-verified sample coach note using fact tokens.
    attempts = store.fetch_attempts(pack.id)
    dash = compute_dashboard(attempts, pack, store.get_profile() or {}, now=now)
    latest_day = dash["days"][0] if dash["days"] else None
    top_leak = dash["top_leak"]
    top_cause = dash["top_cause"]
    if latest_day and top_leak and top_cause:
        tokens = {
            "S1.right": latest_day["sessions"][0]["right"],
            "S1.answered": latest_day["sessions"][0]["answered"],
            "TOP.label": top_leak["label"],
            "TOP.misses_per_test": top_leak["misses_per_test"],
            "TOP.n": top_leak["answers"],
            "CAUSE.label": top_cause["label"],
            "CAUSE.misses": top_cause["misses"],
        }
        raw_tpl = (
            "Today's timed section landed at {{S1.right}} of {{S1.answered}}. "
            "Your largest open leak remains {{TOP.label}} ({{TOP.misses_per_test}} misses a test across {{TOP.n}} recent answers), "
            "with {{CAUSE.label}} recurring {{CAUSE.misses}} times across the record."
        )
        summary = raw_tpl
        for k, v in tokens.items():
            summary = summary.replace("{{" + k + "}}", str(v))
        do_next = f"Run 5 fresh timed {top_leak['label']} questions on your prep site; redo alone will not close the open miss."
        store.save_coach_note(
            note_id=f"sample-note-{latest_day['day']}",
            day=latest_day["day"],
            session_id=latest_day["sessions"][0]["session_id"],
            summary=summary,
            do_next=do_next,
            tokens=tokens,
            raw_template=raw_tpl,
            backend="sample-checked",
        )

    return compute_dashboard(store.fetch_attempts(pack.id), pack, store.get_profile() or {}, store.fetch_coach_notes(), now=now)


def _fix_for_cause(cause_id: str) -> str:
    fixes = {
        "HALF_RIGHT": "Read every word of the final two choices; reject any option with one wrong modifier.",
        "WRONG_TARGET": "Underline the exact conclusion before evaluating choices and test each against that link.",
        "MISSED_GAP": "State the unstated bridge between premise and conclusion in one sentence before reading A-E.",
        "TERM_SCOPE_SHIFT": "Compare the exact subject, group, and timeframe in the conclusion against each choice.",
        "SURFACE_MATCH": "Ignore shared topic nouns; check whether the logical direction actually helps or hurts.",
        "QUANT_STRENGTH": "Circle every quantifier (some, most, all, only) and verify the text justifies that strength.",
        "ABSTRACT_MISMAP": "Translate abstract choice language into concrete roles from the argument before accepting.",
        "COND_REVERSAL": "Diagram sufficient -> necessary arrows explicitly and check the contrapositive.",
        "UNSUPPORTED_INFERENCE": "Point to the exact line in the passage that proves the choice; reject real-world leaps.",
        "DISTORTED_DETAIL": "Re-read the 2-3 anchor sentences in the passage instead of trusting memory.",
        "WRONG_VIEWPOINT": "Label who holds each claim (author vs critics) in the margin before picking.",
        "SETUP_TRANSLATION": "Write units and variable definitions explicitly before solving the equation.",
        "CONSTRAINT_MISSED": "Re-read domain words (integer, positive, distinct, nonzero) right before clicking.",
        "QC_CASE_MISSED": "Test 0, 1, -1, and a fraction between 0 and 1 on every Quantitative Comparison.",
        "ARITHMETIC_SLIP": "Sanity-check sign and order of magnitude on the final number before submitting.",
        "CONCEPT_GAP": "Review the core rule sheet and verify on 3 fresh medium questions tomorrow.",
        "WRONG_TARGET_Q": "Box the exact expression asked for in the final clause before locking your answer.",
        "CONTRAST_PIVOT": "Mark contrast/support pivots and predict the blank word before uncovering choices.",
        "VOCAB_GAP": "Check whether the chosen pair produces two sentences with the exact same meaning.",
        "UNSUPPORTED_RC": "Eliminate any option whose claim cannot be traced to a sentence in the passage.",
    }
    return fixes.get(cause_id, "Pause for 5 seconds to verify the exact stem requirement before committing.")
