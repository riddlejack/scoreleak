---
name: add-exam
description: Create and validate a new standardized exam pack (exam.json, types.json, causes.json, sources.md) from official test-maker specifications.
---

# Add Exam Pack

An exam pack in ScoreLeak is pure data (zero Python code) living in `~/.scoreleak/exams/<exam_id>/` or `src/scoreleak/data/exams/<exam_id>/`.

## Required files

1. `exam.json` — `id` (matches folder name), `name`, `full_name`, `scale`, `sections` (`id`, `name`, `short`, `scored_questions_per_test`, `minutes`, `seconds_per_question`), `test_day_timer` (ordered sections and breaks), `difficulty_levels`, `hard_level_min`, `sitting_gap_minutes`.
2. `types.json` — `types[]` with `id`, `section`, `name`, `test_weight` (expected questions per full scored test; sum per section should match `scored_questions_per_test`), optional `multi_part: true`.
3. `causes.json` — `stages[]` and `causes[]` (`id`, `label`, `stage`, `sections`, `description`), covering every section.
4. `sources.md` — Official test-maker URLs and notes documenting every timing, count, and weight figure.

## Verification

Run the strict schema validator before accepting the pack:
```bash
scoreleak check-exam /path/to/exams/<exam_id>
```
Never guess section counts or timings; verify against the official test-maker structure page and record the URL in `sources.md`.
