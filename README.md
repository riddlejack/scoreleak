# ScoreLeak

**A local-first error diagnosis and performance coach for grad-school and admissions exams (LSAT, GRE, GMAT, SAT, ACT).**

Students spend months grinding questions on prep platforms without ever diagnosing *why* they miss questions or which error patterns actually cost them points on test day. ScoreLeak runs locally on your machine, ingests your practice record from whatever platform or book you study with, ranks error patterns by **misses a test**, and refuses to mark a weakness closed until you prove it on a **new, first-sight question, days later, under the clock**.

![Study Hub's Today screen on a real GRE record as of November 19, 2026: the day's plan built from the record, the last 7 days against the 7 before with a 14-day chart of questions by section, and the countdown to test day with the 315 practice test against the 328 goal.](docs/screenshots/gre-today.png)

*Screenshots in this README come from Study Hub, the private GRE app that ScoreLeak rebuilds as an open, clean-room core, running on one student's real GRE record as it stood on November 19, 2026. `scoreleak demo` runs the same rules on synthetic LSAT and GRE students in a lighter interface.*

- **Zero runtime dependencies:** Pure Python 3.11+ standard library + SQLite. No C++ compilation, no Node build step, no paid prep-site login required to try it.
- **Code owns the numbers, AI owns the judgment:** Accuracy, rebuilt sittings, difficulty-adjusted miss analysis, and mastery states are computed strictly in code. AI coach notes carry zero typed digits — every figure is a `{{token}}` verified and filled by code.
- **Not a question bank:** ScoreLeak does not generate practice questions. A wrong answer key teaches the wrong habit.

---

## Try the demo in 10 seconds (no account required)

Clone and run with the seeded sample student (synthetic LSAT & GRE records, zero personal data):

```bash
git clone https://github.com/riddlejack/scoreleak.git
cd scoreleak
python3 -m pip install -e .
scoreleak demo
```

Or without installing via `PYTHONPATH`:

```bash
PYTHONPATH=src python3 -m scoreleak demo
```

Open `http://127.0.0.1:8765/`. You can switch between the seeded **LSAT** and **GRE** sample students directly from the top banner.

---

## What ScoreLeak catches that prep platforms miss

![Study Hub's Analytics, Arithmetic opened to its subtopics: every topic's bar splits first-try rights, misses later fixed, rights later lost, misses still wrong and questions never tried, next to the counts behind each, with one click to practice, redo the open misses or try unseen questions.](docs/screenshots/gre-subtopics-open.png)

*Every area opens to its subtopics. Here Arithmetic: 123 misses on 599 seen, with Integers and number properties carrying 56 of them and 277 of its questions never tried.*

![Study Hub's "Rushed or stuck?" chart: each topic plotted by median time on a first try against accuracy, split at the student's own median time and average accuracy, naming Integers, Equations and Exponents as rushed and Triangles and Sequences as stuck.](docs/screenshots/gre-rushed-or-stuck.png)

*Rushed or stuck: each topic by median time against accuracy, measured against the student's own median and average. A rushed topic needs checking; a stuck one needs the idea taught again.*

1. **Ranked by "misses a test" (with uncertainty & sample size).** Instead of vague topic percentages, every question type and error cause is ranked by how many points it leaks per full test, alongside its 95% Wilson confidence interval and sample size `n`.
2. **Difficulty-adjusted miss analysis.** Compares your observed misses per question type against what your own accuracy at each difficulty level predicts — distinguishing a real weakness from a "difficulty mirage" where a type only looks weak because you practiced mostly level-4 questions.
3. **True sittings rebuilt from timestamps.** Platforms label tests taken over three different days as a single "full test." ScoreLeak rebuilds sittings from section start/end timestamps (back-to-back within 20 minutes) so stamina drops are measured honestly.
4. **Strict mastery closing rule.** Redoing a missed question checks recall, but **never closes the gap**. A type closes (`secure`) only after fresh, unaided right answers on *new* questions across separate calendar days, under a section clock in a mixed set, inside pace, with zero open misses.
5. **Code-checked AI coach.** Every diagnosis is validated against the active exam pack's cause codebook and checked for stray/hallucinated numbers (including AST-evaluated arithmetic). Coach notes cannot contain raw digits; every statistic is substituted by code from verified fact tokens.
6. **Redo-safe MCP connector.** Exposes your record to Claude Code, Codex, or any MCP client while strictly withholding answer keys before a first attempt **and** during cold redos.

---

## Use with your own LSAT, GRE, GMAT, SAT, or ACT data

Student records live outside this repository at `~/.scoreleak` (override with `$SCORELEAK_HOME` or `--data-dir`).

### 1. Initialize your exam profile

```bash
scoreleak init --exam lsat --target "172" --test-date 2027-02-14 --timezone America/Chicago
# Built-in exam packs: lsat, gre, gmat, sat, act
```

### 2. Import practice sessions or log misses

Validate any CSV session export (dry run shows exact valid/missed/unclear counts before saving):

```bash
scoreleak import sessions.csv --dry-run
scoreleak import sessions.csv
```

See [DATA_CONTRACT.md](DATA_CONTRACT.md) for the exact CSV schema, or use the Quick Logger and CSV importer inside the web UI (`scoreleak serve`).

### 3. Run the code-checked AI coach

ScoreLeak works with standard API keys (no consumer subscription hacks required), local CLIs, or a universal copy-paste route:

```bash
# Standard API keys (auto-detected, stdlib HTTP, zero SDK installs)
export ANTHROPIC_API_KEY=...   # or OPENAI_API_KEY / GEMINI_API_KEY
scoreleak diagnose

# Or universal copy-paste mode (works with any chat UI)
scoreleak diagnose --backend paste --out brief.txt
# Paste returned JSON into result.json, then verify & apply through the code checker:
scoreleak diagnose --apply result.json
```

### 4. Connect Claude Code / Codex via MCP

Add ScoreLeak to your MCP config:

```json
{
  "mcpServers": {
    "scoreleak": {
      "command": "scoreleak",
      "args": ["mcp"]
    }
  }
}
```

Available tools: `overview`, `search_problems`, `get_problem` (answer keys withheld on redos), `redo_queue`, `mastery_status`, `record_note`.

---

## Bundled agent skills (`skills/`)

- `skills/set-up/` — deterministic setup and profile initialization
- `skills/import-session/` — turn CSVs, score reports, or screenshots into validated contract rows
- `skills/add-exam/` — create and validate a new exam pack (`scoreleak check-exam`)
- `skills/diagnose/` — diagnose misses under the strict code-checked JSON contract
- `skills/socratic-tutor/` — structured Socratic tutor adapted from [janestreet/agent_skills](https://github.com/janestreet/agent_skills) (MIT) and wired to ScoreLeak MCP
- `skills/teach/` — stateful concept teaching workspace from [mattpocock/skills](https://github.com/mattpocock/skills) (MIT)

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for full MIT attribution.

---

## Security & privacy

- **Local-only:** Binds strictly to `127.0.0.1` with Host and Origin DNS-rebinding checks (`403 Forbidden` on forged hosts or foreign origins).
- **Zero telemetry:** Nothing leaves your machine except the diagnosis brief you explicitly send to your chosen AI API key (or paste into a chat).
- **Repo hygiene:** Run `python3 scripts/check_leaks.py` to verify no personal files, databases, or home paths exist in the working tree.

---

## Testing

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
python3 scripts/check_leaks.py
```

## License

MIT — see [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
