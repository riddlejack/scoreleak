# Data Contract

ScoreLeak separates **application code** (this repository) from **student records** (outside the repository, `~/.scoreleak` by default or `$SCORELEAK_HOME`).

## Separation guarantees

- No personal records, SQLite databases (`*.db`, `*.sqlite`), `.env` files, secrets, audio recordings, or browser profiles may ever live inside the repository.
- CI runs `python3 scripts/check_leaks.py` on every push and pull request to block forbidden files, personal home paths, and leaked secrets.
- Question text is optional and local-only. By default, ScoreLeak only requires the performance record (question id, section, type, difficulty, timing, outcome, and optional source link).

## CSV Import Schema

Required columns:
- `question_id` — unique identifier for the question (e.g. `pt92-s2-q14` or `gm-quant-418`)
- `section` — must match a section `id` in the active exam pack (e.g. `lr`, `rc`, `quant`, `verbal`, `di`, `rw`, `math`, `english`, `reading`, `science`)
- `qtype` — must match a type `id` in the active exam pack's `types.json` (e.g. `lr.weaken`, `quant.geometry`)
- `difficulty` — integer within the exam pack's `difficulty_levels` (typically `1`–`4`)
- `session_id` — groups answers taken in the same section or drill sitting
- `answered_at` — ISO-8601 timestamp with timezone (e.g. `2026-12-08T14:25:00Z`)
- `correct` — `true`/`false` (or `1`/`0`, `right`/`wrong`; blank for unanswered)

Optional columns:
- `attempt_id` — explicit id (otherwise generated deterministically so re-importing adds nothing)
- `given` — chosen letter or value
- `seconds` — integer time spent on the question (`0`–`7200`)
- `clock` — `section` (timed under section clock) or `untimed`
- `mode` — `drill`, `section`, `full_test`, or `replay`
- `confidence` — `sure`, `unsure`, or `guess`
- `aided` — `true`/`false` (aided answers earn zero mastery points)
- `eliminated` — comma-separated struck choices (e.g. `A,D,E`)
- `platform_test_id` — prep-site test label (used to detect stitched full tests across days)
- `session_started_at`, `session_ended_at` — ISO-8601 timestamps used to rebuild true sittings
- `cause`, `secondary_cause`, `stage`, `severity`, `evidence`, `fix` — optional pre-coded diagnosis
- `source`, `source_url`, `prompt`, `answer_key`, `explanation`, `p_takers`

## Validation behavior

- Unknown `exam_id`, `section`, `qtype`, or `cause` raises a validation error and aborts the import batch. Nothing silently defaults to another section or type.
- Dry-run mode (`scoreleak import file.csv --dry-run`) prints exact valid/missed/unclear counts without modifying SQLite.
