---
name: import-session
description: Turn a student's practice log, CSV export, score report, PDF, or screenshots from any prep platform or book into validated ScoreLeak rows.
---

# Import Session

Convert practice history from any source (LSAT Demon, LawHub, GregMat, ETS PowerPrep, GMAT Club, Bluebook, paper books) into ScoreLeak's strict CSV contract and validate before writing.

## Rules

1. Never store or commit prep-site passwords or cookies.
2. Keep licensed question text local only; by default import the performance record (`question_id`, `section`, `qtype`, `difficulty`, `session_id`, `answered_at`, `given`, `correct`, `seconds`, `clock`, `mode`, `platform_test_id`, `session_started_at`, `session_ended_at`) plus optional `source_url`.
3. Every `section` and `qtype` MUST match the active exam pack (`scoreleak check-exam <id>` or inspect `src/scoreleak/data/exams/<id>/types.json`). Unknown sections or types are rejected by code and never defaulted.
4. Always run a dry-run first so the student sees exact counts before anything is saved:
   ```bash
   scoreleak import /path/to/session.csv --dry-run
   ```
   Report `"N questions, M missed, K unclear"` and fix every unclear row before importing without `--dry-run`.
5. Re-importing the same file is idempotent (`attempt_id` or deterministic hash prevents duplicates).
6. Preserve real `session_started_at` and `session_ended_at` timestamps whenever available so ScoreLeak can rebuild true sittings and catch stitched full tests.
