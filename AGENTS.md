# AGENTS.md — Working in ScoreLeak

This file is the single source of truth for any coding or study agent (Claude Code, Codex, Cursor, etc.) operating in ScoreLeak.

## Core architectural rules

1. **Zero personal data in the repo.** Student data lives outside the repository (`~/.scoreleak` or `$SCORELEAK_HOME`). Never commit SQLite databases, student profiles, prep-site cookies, audio, or licensed exam text. Run `python3 scripts/check_leaks.py` before any commit.
2. **Exam-agnostic standardized test core.** ScoreLeak supports grad-school and admissions exams (LSAT, GRE, GMAT, SAT, ACT) through pure data packs in `src/scoreleak/data/exams/<id>/`. Unknown exams, sections, question types, or cause codes MUST raise an error — never silently default.
3. **Code owns every number; models own judgment.**
   - Accuracy is strictly `correct / answered` (abandoned blanks are never misses).
   - True sittings are rebuilt from section start/end timestamps (back-to-back within `sitting_gap_minutes`, default 20 min). Never trust a platform "full test" stitched across days.
   - Compare every question type against what the student's own difficulty-level miss rate predicts before calling a type weak.
   - Rank practice areas by **misses a test** with sample size `n` and 95% Wilson confidence intervals.
   - Mastery gaps close ONLY on new, first-sight, unaided right answers on separate days under a section clock. Redos never close a gap.
   - Coach notes carry zero typed numbers; every figure is a `{{token}}` resolved by `scoreleak.coach.checker`.
4. **Never write practice questions with unverified answer keys.** A wrong answer key teaches the wrong habit.
5. **Answer keys are withheld on redos too.** MCP `get_problem` and `redo_queue` withhold keys both before a first attempt and while an open miss is waiting for cold redo.
6. **Zero runtime dependencies.** Keep `scoreleak` pure Python 3.11+ standard library + SQLite (`pyproject.toml` has `dependencies = []`).

## Bundled skills (`skills/`)

- `skills/set-up/SKILL.md` — deterministic setup and profile initialization
- `skills/import-session/SKILL.md` — CSV / score report import against strict contract
- `skills/add-exam/SKILL.md` — author and validate a new exam pack
- `skills/diagnose/SKILL.md` — code-checked miss diagnosis
- `skills/socratic-tutor/SKILL.md` — Jane Street Socratic tutor (MIT) wired to ScoreLeak MCP
- `skills/teach/SKILL.md` — Matt Pocock stateful concept teaching workspace (MIT)
