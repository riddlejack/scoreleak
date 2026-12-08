/* ScoreLeak client SPA — vanilla ES modules, zero dependencies, no build step. */

const state = {
  tab: "today",
  dash: null,
  redoQueue: [],
  redoIndex: 0,
  redoResult: null,
  selectedDayIdx: 0,
  selectedItem: null,
  timer: {
    stepIdx: 0,
    remainingSec: 0,
    running: false,
    handle: null,
    startedAt: null,
  },
  coachBrief: null,
  csvPreview: null,
};

function esc(s) {
  return String(s ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function pct(x) {
  return x == null ? "—" : `${Math.round(x * 100)}%`;
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  return data;
}

function applyTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  localStorage.setItem("scoreleak-theme", theme);
  const label = theme === "dark" ? "Light theme" : "Dark theme";
  const mLabel = theme === "dark" ? "Light" : "Dark";
  const b1 = document.getElementById("theme-toggle");
  const b2 = document.getElementById("theme-toggle-mobile");
  if (b1) b1.textContent = label;
  if (b2) b2.textContent = mLabel;
}

function toggleTheme() {
  const cur = document.documentElement.getAttribute("data-theme") || "light";
  applyTheme(cur === "dark" ? "light" : "dark");
}

function setTab(tab) {
  if (!["today", "practice", "analytics", "connect"].includes(tab)) tab = "today";
  state.tab = tab;
  if (location.hash !== `#${tab}`) history.replaceState(null, "", `#${tab}`);
  document.querySelectorAll("[data-tab]").forEach((el) => {
    el.classList.toggle("is-active", el.dataset.tab === tab);
  });
  render();
  document.getElementById("view")?.focus({ preventScroll: true });
}

async function loadData() {
  const [dash, redo] = await Promise.all([api("/api/dashboard"), api("/api/redo-queue")]);
  state.dash = dash;
  state.redoQueue = redo.queue || [];
  state.redoIndex = 0;
  state.redoResult = null;
  initTimerFromExam();
  renderChrome();
  render();
}

function initTimerFromExam() {
  const steps = state.dash?.exam?.test_day_timer || [];
  if (!state.timer.running && steps.length) {
    state.timer.stepIdx = 0;
    state.timer.remainingSec = (steps[0].minutes || 35) * 60;
  }
}

function renderChrome() {
  const d = state.dash;
  if (!d) return;
  const examStr = `${d.exam.name} · ${d.profile.target_score || "No target set"}`;
  document.getElementById("side-exam").textContent = examStr;
  document.getElementById("mobile-exam").textContent = d.exam.name;

  const h = d.headline;
  document.getElementById("side-meta").innerHTML = `
    <div><strong>${h.total_answered}</strong> answered · <strong>${h.total_missed}</strong> missed</div>
    <div>Timed: <strong>${pct(h.timed_accuracy)}</strong> (n=${h.timed_answered})</div>
    <div>Undiagnosed: <strong>${h.undiagnosed_misses}</strong></div>
  `;

  const bar = document.getElementById("sample-bar");
  const isSample = Boolean(d.profile.is_sample);
  bar.hidden = !isSample;
  if (isSample) {
    const sw = document.getElementById("sample-switch");
    sw.hidden = !d.demo_switch_enabled;
    sw.querySelectorAll("[data-demo]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.demo === d.exam.id);
    });
  }
}

function render() {
  const view = document.getElementById("view");
  if (!state.dash) return;
  if (state.tab === "today") view.innerHTML = renderToday();
  else if (state.tab === "practice") view.innerHTML = renderPractice();
  else if (state.tab === "analytics") view.innerHTML = renderAnalytics();
  else view.innerHTML = renderConnect();
  wireViewEvents();
}

/* ==================== TODAY ==================== */
function renderToday() {
  const d = state.dash;
  const h = d.headline;
  const top = d.top_leak;
  const note = d.coach_notes[0];
  const day = d.days[state.selectedDayIdx] || null;
  const causes = d.exam.causes || [];

  const doNextHtml = top
    ? `
      <div class="callout ${top.state === "shaky" ? "is-warn" : ""}">
        <div class="callout-kicker">Do next · ranked by misses a test</div>
        <h2>${esc(top.label)} — ${top.misses_per_test} misses / test</h2>
        <p class="small muted">
          State: <span class="state-tag state-${esc(top.state)}">${esc(top.state)}</span>
          · Based on ${top.answers} recent answers (${top.right} right, ${top.missed} missed).
        </p>
        <p style="margin:8px 0 0;">
          <strong>To close this gap:</strong> ${esc((top.missing || []).join("; ") || "Maintain on timed sets.")}
        </p>
        <p class="small muted" style="margin:6px 0 0;">
          Do 5 fresh ${esc(top.label)} questions on your prep site on a later day under a section clock; redoing old misses checks recall but never closes a gap.
        </p>
      </div>`
    : `<div class="callout"><h2>No practice history yet</h2><p class="small muted">Log a miss below or import a CSV in Connect.</p></div>`;

  const noteHtml = note
    ? `
      <div class="section">
        <div class="section-head">
          <h2>Checked coach note</h2>
          <span class="small mono muted">${esc(note.day)} · verified by code</span>
        </div>
        <p style="max-width:68ch; margin:0 0 8px;">${esc(note.summary)}</p>
        <p class="small"><strong>Next:</strong> ${esc(note.do_next)}</p>
        <details class="small muted" style="margin-top:8px;">
          <summary>Verified numbers (${Object.keys(note.tokens || {}).length} code tokens)</summary>
          <div class="code-block" style="margin-top:6px;">${esc(JSON.stringify(note.tokens || {}, null, 2))}</div>
        </details>
      </div>`
    : "";

  const sessionsHtml = day
    ? `
      <div class="section">
        <div class="section-head">
          <h2>Sessions on ${esc(day.day)}</h2>
          <div style="display:flex; gap:6px; align-items:center;">
            <button class="quiet-btn" id="day-prev" type="button" ${state.selectedDayIdx >= d.days.length - 1 ? "disabled" : ""}>← Earlier</button>
            <span class="small mono muted">${state.selectedDayIdx + 1} / ${d.days.length}</span>
            <button class="quiet-btn" id="day-next" type="button" ${state.selectedDayIdx <= 0 ? "disabled" : ""}>Later →</button>
          </div>
        </div>
        <p class="small muted" style="margin:0 0 12px;">Every session is kept apart — never merged into a single daily score.</p>
        ${day.sessions
          .map(
            (s) => `
          <div class="session-card">
            <div class="session-top">
              <div>
                <strong>${esc(s.time_label)}</strong> · ${esc(s.section.toUpperCase())} (${esc(s.mode)}, ${esc(s.clock)})
              </div>
              <div class="mono small">
                <strong>${s.right}/${s.answered}</strong> (${pct(s.accuracy)}) · median ${s.median_seconds ?? "—"}s
              </div>
            </div>
            <div class="q-strip">
              ${s.items
                .map(
                  (it, idx) => `
                <button
                  type="button"
                  class="q-sq ${it.correct ? "is-right" : "is-miss"} ${state.selectedItem?.attempt_id === it.attempt_id ? "is-selected" : ""}"
                  data-item="${esc(it.attempt_id)}"
                  title="Q${idx + 1} · ${esc(it.qtype)} · L${it.difficulty} · ${it.correct ? "Right" : "Miss"}"
                >${idx + 1}</button>`
                )
                .join("")}
            </div>
          </div>`
          )
          .join("")}
        ${renderSelectedItemInspector(causes)}
      </div>`
    : "";

  const secOpts = d.exam.sections.map((s) => `<option value="${esc(s.id)}">${esc(s.name)}</option>`).join("");
  const typeOpts = d.exam.types.map((t) => `<option value="${esc(t.id)}" data-sec="${esc(t.section)}">${esc(t.name)} (${esc(t.section.toUpperCase())})</option>`).join("");
  const causeOpts = `<option value="">— Undiagnosed (let coach diagnose) —</option>` + causes.map((c) => `<option value="${esc(c.id)}">${esc(c.label)}</option>`).join("");

  return `
    <h1>Today</h1>
    <p class="lede">${esc(d.exam.full_name)} · ${h.projected_misses_per_test != null ? `Projected ~${h.projected_misses_per_test} misses / ${h.scored_questions_per_test}Q test (95% range ${h.projected_misses_range[0]}–${h.projected_misses_range[1]}, n=${h.timed_answered} timed)` : "Log timed answers to project misses per test."}</p>

    <div class="kpi-row">
      <div>
        <div class="kpi-label">Projected misses / test</div>
        <div class="stat-val">${h.projected_misses_per_test ?? "—"}</div>
        <div class="stat-sub">${h.projected_misses_range ? `95% CI: ${h.projected_misses_range[0]}–${h.projected_misses_range[1]}` : "needs timed data"}</div>
      </div>
      <div>
        <div class="kpi-label">Timed accuracy</div>
        <div class="stat-val">${pct(h.timed_accuracy)}</div>
        <div class="stat-sub">n = ${h.timed_answered} timed answers</div>
      </div>
      <div>
        <div class="kpi-label">Open shaky types</div>
        <div class="stat-val">${d.mastery.summary.shaky}</div>
        <div class="stat-sub">${d.mastery.summary.secure} secure · ${d.mastery.summary.due} due</div>
      </div>
      <div>
        <div class="kpi-label">Max consecutive sections</div>
        <div class="stat-val">${d.sittings.max_consecutive_sections} / ${d.sittings.target_test_sections}</div>
        <div class="stat-sub">${d.sittings.stitched_tests.length} stitched test(s) caught</div>
      </div>
    </div>

    <div class="section two-col">
      <div>
        ${doNextHtml}
        ${noteHtml}
        ${sessionsHtml}
      </div>
      <div>
        <h2>Quick log an attempt</h2>
        <p class="small muted" style="margin:0 0 12px;">Works for any prep platform or paper book. Validates against the ${esc(d.exam.name)} pack.</p>
        <form id="quick-log-form" class="form-grid">
          <div class="field">
            <label for="ql-sec">Section</label>
            <select id="ql-sec" name="section">${secOpts}</select>
          </div>
          <div class="field">
            <label for="ql-type">Question type</label>
            <select id="ql-type" name="qtype">${typeOpts}</select>
          </div>
          <div class="field">
            <label for="ql-diff">Difficulty (1–4)</label>
            <select id="ql-diff" name="difficulty">
              <option value="1">1 (Easy)</option>
              <option value="2" selected>2 (Medium)</option>
              <option value="3">3 (Medium-Hard)</option>
              <option value="4">4 (Hard)</option>
            </select>
          </div>
          <div class="field">
            <label for="ql-result">Outcome</label>
            <select id="ql-result" name="correct">
              <option value="false" selected>Missed</option>
              <option value="true">Right</option>
            </select>
          </div>
          <div class="field">
            <label for="ql-sec-time">Seconds</label>
            <input id="ql-sec-time" name="seconds" type="number" min="5" max="900" value="90">
          </div>
          <div class="field">
            <label for="ql-clock">Clock</label>
            <select id="ql-clock" name="clock">
              <option value="section" selected>Timed section</option>
              <option value="untimed">Untimed drill</option>
            </select>
          </div>
          <div class="field field-full">
            <label for="ql-cause">Miss cause (optional)</label>
            <select id="ql-cause" name="cause">${causeOpts}</select>
          </div>
          <div class="field field-full">
            <label for="ql-note">Short note / why</label>
            <input id="ql-note" name="evidence" type="text" placeholder="e.g. Eliminated B too quickly, missed 'only'">
          </div>
          <div class="field field-full">
            <button class="primary-btn" type="submit">Log attempt</button>
          </div>
        </form>
        <div id="ql-msg"></div>
      </div>
    </div>
  `;
}

function renderSelectedItemInspector(causes) {
  const it = state.selectedItem;
  if (!it) return `<p class="small muted" style="margin-top:10px;">Click any red miss square above to inspect its diagnosis or override it.</p>`;
  const causeOpts = causes
    .filter((c) => c.sections.includes(it.section))
    .map((c) => `<option value="${esc(c.id)}" ${c.id === it.cause ? "selected" : ""}>${esc(c.label)}</option>`)
    .join("");
  return `
    <div class="callout ${it.correct ? "" : "is-warn"}" style="margin-top:14px;">
      <div class="callout-kicker">${esc(it.question_id)} · ${esc(it.qtype)} · Level ${it.difficulty} · ${it.seconds ?? "—"}s</div>
      <h3>${it.correct ? "Answered right" : `Missed (chose ${esc(it.given || "—")})`}</h3>
      ${
        it.cause
          ? `<p class="small" style="margin:4px 0;"><strong>Cause:</strong> <span class="mono">${esc(it.cause)}</span> ${it.student_override ? "(student verified)" : ""}</p>
             <p class="small muted" style="margin:4px 0;">${esc(it.evidence || "")}</p>
             <p class="small" style="margin:4px 0;"><strong>Fix:</strong> ${esc(it.fix || "")}</p>`
          : `<p class="small muted" style="margin:4px 0;">Not diagnosed yet.</p>`
      }
      ${
        !it.correct
          ? `<details style="margin-top:10px;">
              <summary class="small" style="cursor:pointer; color:var(--accent);">That's not why — override diagnosis</summary>
              <form id="override-form" style="margin-top:8px; display:flex; flex-direction:column; gap:8px;">
                <input type="hidden" name="attempt_id" value="${esc(it.attempt_id)}">
                <select name="cause">${causeOpts}</select>
                <input name="evidence" type="text" placeholder="Your account of why you missed it" value="${esc(it.evidence || "")}">
                <input name="fix" type="text" placeholder="Concrete habit to prevent it" value="${esc(it.fix || "")}">
                <button class="quiet-btn" type="submit" style="align-self:flex-start;">Save my diagnosis</button>
              </form>
            </details>`
          : ""
      }
    </div>
  `;
}

/* ==================== PRACTICE ==================== */
function renderPractice() {
  const d = state.dash;
  const types = d.mastery.types;
  const maxLeak = Math.max(...types.map((t) => t.misses_per_test), 0.5);
  const diffByType = Object.fromEntries((d.difficulty_adjusted_types || []).map((r) => [r.type_id, r]));

  const rowsHtml = types
    .map((t) => {
      const da = diffByType[t.type_id];
      const ci = da ? `${da.misses_per_test_range[0]}–${da.misses_per_test_range[1]}` : "—";
      const pctW = Math.min(100, Math.round((t.misses_per_test / maxLeak) * 100));
      return `
        <tr>
          <td>
            <strong>${esc(t.label)}</strong>
            <div class="small muted">${esc(t.section.toUpperCase())} · weight ${t.test_weight} Q/test</div>
          </td>
          <td class="mono">
            <strong>${t.misses_per_test.toFixed(2)}</strong>
            <div class="small muted">95% CI: ${ci} · n=${t.answers}</div>
            <div class="bar-track" style="margin-top:4px;"><div class="bar-fill ${t.state === "shaky" ? "is-miss" : ""}" style="width:${pctW}%"></div></div>
          </td>
          <td><span class="state-tag state-${esc(t.state)}">${esc(t.state)}</span></td>
          <td class="small muted">${esc((t.missing || []).join("; ") || "Closed — re-verify after 7 days.")}</td>
        </tr>
      `;
    })
    .join("");

  return `
    <h1>Practice</h1>
    <p class="lede">Ranked by <strong>misses a test</strong>. A gap closes only on new, first-sight, unaided right answers across separate days under pace — never by redoing a missed question.</p>

    <div class="section">
      <h2>Mastery ledger by misses a test</h2>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Question type</th>
              <th>Misses / test</th>
              <th>State</th>
              <th>What closes this gap</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
    </div>

    <div class="section two-col">
      <div>
        <h2>Blind-review replay (keys withheld)</h2>
        <p class="small muted" style="margin:0 0 12px;">Re-solve open misses cold before seeing the answer key. Replay checks recall; it never awards a closure point.</p>
        ${renderReplayWidget()}
      </div>
      <div>
        <h2>Test-day section timer</h2>
        <p class="small muted" style="margin:0 0 12px;">Built directly from the ${esc(d.exam.name)} exam pack (${d.exam.test_day_timer.length} blocks).</p>
        ${renderTimerWidget()}
      </div>
    </div>
  `;
}

function renderReplayWidget() {
  const q = state.redoQueue[state.redoIndex];
  if (!q) {
    return `<div class="callout"><p class="small muted" style="margin:0;">No open misses waiting in the replay queue.</p></div>`;
  }
  const res = state.redoResult;
  return `
    <div class="callout">
      <div class="callout-kicker">Open miss ${state.redoIndex + 1} of ${state.redoQueue.length} · ${esc(q.qtype)} · Level ${q.difficulty}</div>
      <p style="margin:6px 0 10px;">${esc(q.prompt || q.id)}</p>
      <div class="choice-list">
        ${(q.choices || [])
          .map((c) => {
            const letter = c.slice(0, 1);
            return `<button type="button" class="choice-btn" data-replay-choice="${esc(letter)}" ${res ? "disabled" : ""}>${esc(c)}</button>`;
          })
          .join("")}
      </div>
      ${
        res
          ? `<div class="notice ${res.correct ? "" : "is-err"}">
              <strong>${res.correct ? "Right on replay" : `Missed again (key: ${esc(res.answer_key)})`}</strong><br>
              ${esc(res.explanation || "")}
              <div class="small" style="margin-top:4px;">${esc(res.note)}</div>
            </div>
            <button class="quiet-btn" id="replay-next" type="button" style="margin-top:10px;">Next open miss →</button>`
          : `<p class="small muted" style="margin:0;">Answer key is strictly withheld until you pick a choice (keys A–E supported).</p>`
      }
    </div>
  `;
}

function renderTimerWidget() {
  const steps = state.dash?.exam?.test_day_timer || [];
  const cur = steps[state.timer.stepIdx] || { label: "Done", minutes: 0 };
  const mins = Math.floor(state.timer.remainingSec / 60);
  const secs = state.timer.remainingSec % 60;
  const clock = `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;

  return `
    <div class="timer-box">
      <div class="timer-steps">
        ${steps
          .map(
            (s, i) =>
              `<span class="timer-step ${i === state.timer.stepIdx ? "is-now" : i < state.timer.stepIdx ? "is-done" : ""}">${esc(s.label)}</span>`
          )
          .join("")}
      </div>
      <div class="small muted">${esc(cur.label)} (${cur.minutes} min)</div>
      <div class="timer-clock" id="timer-clock">${clock}</div>
      <div style="display:flex; gap:8px; flex-wrap:wrap;">
        <button class="primary-btn" id="timer-toggle" type="button">${state.timer.running ? "Pause" : "Start"}</button>
        <button class="quiet-btn" id="timer-next" type="button">Next block</button>
        <button class="quiet-btn" id="timer-reset" type="button">Reset</button>
      </div>
    </div>
  `;
}

/* ==================== ANALYTICS ==================== */
function renderAnalytics() {
  const d = state.dash;
  const diffRows = d.difficulty_adjusted_types || [];
  const sit = d.sittings;
  const stam = sit.stamina;

  const verdictLabel = {
    real_leak: `<span class="state-tag state-shaky">Real leak</span>`,
    difficulty_mirage: `<span class="state-tag state-learning">Difficulty mirage</span>`,
    strength: `<span class="state-tag state-secure">Strength</span>`,
    as_expected: `<span class="state-tag state-never">As expected</span>`,
    too_few: `<span class="state-tag state-never">Too few (n&lt;5)</span>`,
  };

  return `
    <h1>Analytics</h1>
    <p class="lede">Every figure is computed directly by code with its sample size. Difficulty-adjusted analysis separates true weak types from hard questions; sittings are rebuilt from timestamps.</p>

    <div class="section">
      <h2>Difficulty-adjusted miss analysis</h2>
      <p class="small muted" style="margin:0 0 12px;">Compares observed misses per type against what your own accuracy at each difficulty level (1–4) predicts.</p>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Question type</th>
              <th>n</th>
              <th>Avg diff</th>
              <th>Observed misses</th>
              <th>Difficulty-predicted</th>
              <th>Excess</th>
              <th>Verdict</th>
            </tr>
          </thead>
          <tbody>
            ${diffRows
              .map(
                (r) => `
              <tr>
                <td><strong>${esc(r.name)}</strong></td>
                <td class="mono">${r.n}</td>
                <td class="mono">L${r.avg_difficulty.toFixed(1)}</td>
                <td class="mono">${r.observed_misses} (${pct(1 - r.accuracy)} miss)</td>
                <td class="mono">${r.expected_misses.toFixed(1)}</td>
                <td class="mono" style="color:${r.excess_misses >= 1.5 ? "var(--missed)" : r.excess_misses <= -1.5 ? "var(--accent)" : "inherit"}; font-weight:600;">
                  ${r.excess_misses > 0 ? "+" : ""}${r.excess_misses.toFixed(1)}
                </td>
                <td>${verdictLabel[r.verdict] || esc(r.verdict)}</td>
              </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </div>

    <div class="section">
      <h2>True sittings rebuilt from timestamps</h2>
      ${
        sit.stitched_tests.length
          ? `<div class="callout is-warn" style="margin-bottom:14px;">
              <div class="callout-kicker">Stitched full test caught</div>
              <p class="small" style="margin:0;">
                ${sit.stitched_tests
                  .map((st) => `<strong>${esc(st.platform_test_id)}</strong> (${st.sections} sections) was actually taken across <strong>${st.real_sittings} separate sittings</strong>. Stamina is counted by real timestamps (&le;${sit.sitting_gap_minutes} min gap), never by platform test labels.`)
                  .join(" ")}
              </p>
            </div>`
          : ""
      }
      <div class="kpi-row" style="margin-bottom:14px;">
        <div>
          <div class="kpi-label">Fresh sections (pos 1)</div>
          <div class="stat-val">${pct(stam.fresh_accuracy)}</div>
          <div class="stat-sub">${stam.fresh_sections} sections (n=${stam.fresh_answered})</div>
        </div>
        <div>
          <div class="kpi-label">Back-to-back (pos 2+)</div>
          <div class="stat-val">${pct(stam.back_to_back_accuracy)}</div>
          <div class="stat-sub">${stam.back_to_back_sections} sections (n=${stam.back_to_back_answered})</div>
        </div>
        <div>
          <div class="kpi-label">Back-to-back delta</div>
          <div class="stat-val" style="color:${(stam.drop_points ?? 0) < -3 ? "var(--missed)" : "inherit"}">${stam.drop_points != null ? `${stam.drop_points > 0 ? "+" : ""}${stam.drop_points} pts` : "—"}</div>
          <div class="stat-sub">percentage points vs fresh</div>
        </div>
        <div>
          <div class="kpi-label">Longest sitting</div>
          <div class="stat-val">${sit.max_consecutive_sections} / ${sit.target_test_sections}</div>
          <div class="stat-sub">consecutive timed sections</div>
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Sitting</th><th>Date</th><th>Sections in a row</th><th>Score</th><th>Section breakdown</th></tr></thead>
          <tbody>
            ${sit.sittings
              .slice()
              .reverse()
              .map(
                (s) => `
              <tr>
                <td class="mono">${esc(s.id)}</td>
                <td class="mono">${esc(s.date)}</td>
                <td class="mono">${s.section_count}</td>
                <td class="mono">${s.right}/${s.answered} (${pct(s.accuracy)})</td>
                <td class="small muted">${s.sections.map((x) => `${x.section.toUpperCase()} ${pct(x.accuracy)}${x.gap_from_prev_min != null ? ` (+${x.gap_from_prev_min}m)` : ""}`).join(" → ")}</td>
              </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </div>

    <div class="section two-col">
      <div>
        <h2>Diagnosed error causes</h2>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Cause</th><th>Misses / test</th><th>n</th><th>Closure</th></tr></thead>
            <tbody>
              ${(d.causes || [])
                .map((c) => {
                  const mc = (d.mastery.causes || []).find((x) => x.cause_id === c.cause_id);
                  const st = mc ? mc.state : "shaky";
                  return `
                    <tr>
                      <td>
                        <strong>${esc(c.label)}</strong>
                        <div class="small muted">${esc(c.stage)} · ${esc(c.latest_fix || c.description)}</div>
                      </td>
                      <td class="mono">${c.misses_per_test.toFixed(2)}<div class="small muted">CI ${c.misses_per_test_range[0]}–${c.misses_per_test_range[1]}</div></td>
                      <td class="mono">${c.misses}</td>
                      <td><span class="state-tag state-${esc(st)}">${esc(st)}</span></td>
                    </tr>`;
                })
                .join("")}
            </tbody>
          </table>
        </div>
      </div>
      <div>
        <h2>Pace vs budget</h2>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Section</th><th>Budget</th><th>Median right</th><th>Median miss</th><th>Over 1.5×</th></tr></thead>
            <tbody>
              ${(d.pace || [])
                .map(
                  (p) => `
                <tr>
                  <td><strong>${esc(p.name)}</strong></td>
                  <td class="mono">${p.budget_seconds}s</td>
                  <td class="mono">${p.median_right_seconds ?? "—"}s</td>
                  <td class="mono">${p.median_missed_seconds ?? "—"}s</td>
                  <td class="mono">${p.over_budget_misses}</td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  `;
}

/* ==================== CONNECT ==================== */
function renderConnect() {
  const d = state.dash;
  const b = d.backends || {};
  const sampleCsv = `question_id,section,qtype,difficulty,session_id,answered_at,given,correct,seconds,clock,mode\nmy-q-1,${d.exam.sections[0].id},${d.exam.types[0].id},3,sess-demo-csv,2026-12-08T15:00:00Z,C,false,105,section,section`;

  return `
    <h1>Connect</h1>
    <p class="lede">Student records live outside the repository in your local data folder. Import sessions from CSV, run the code-checked coach with any API key or copy-paste, or connect Claude Code / Codex via MCP.</p>

    <div class="section two-col">
      <div>
        <h2>Import sessions (CSV)</h2>
        <p class="small muted" style="margin:0 0 10px;">Every row is validated against the ${esc(d.exam.name)} exam pack before anything is saved. Unknown sections or types fail cleanly.</p>
        <div class="field">
          <label for="csv-input">Paste CSV rows</label>
          <textarea id="csv-input" rows="6" class="mono" style="font-size:12.5px;">${esc(sampleCsv)}</textarea>
        </div>
        <div style="display:flex; gap:8px; margin-top:10px;">
          <button class="quiet-btn" id="csv-check" type="button">Check rows (dry run)</button>
          <button class="primary-btn" id="csv-save" type="button">Validate &amp; import</button>
        </div>
        <div id="csv-result"></div>
      </div>

      <div>
        <h2>MCP connector (answer keys withheld on redos)</h2>
        <p class="small muted" style="margin:0 0 10px;">Point Claude Code, Codex, or any MCP client to the stdio server. It exposes overview, search, mastery, and redo queue — while strictly withholding answer keys on redos.</p>
        <div class="code-block">{
  "mcpServers": {
    "scoreleak": {
      "command": "scoreleak",
      "args": ["mcp"]
    }
  }
}</div>
        <h3 style="margin-top:18px;">Detected AI coach backends</h3>
        <div class="small" style="display:flex; flex-direction:column; gap:4px;">
          <div>Anthropic API (<code>ANTHROPIC_API_KEY</code>): <strong>${b.anthropic ? "Ready" : "Not set"}</strong></div>
          <div>OpenAI API (<code>OPENAI_API_KEY</code>): <strong>${b.openai ? "Ready" : "Not set"}</strong></div>
          <div>Gemini API (<code>GEMINI_API_KEY</code>): <strong>${b.gemini ? "Ready" : "Not set"}</strong></div>
          <div>Local CLI (<code>claude</code> / <code>codex</code>): <strong>${b.claude_cli || b.codex_cli ? "Available" : "Not found"}</strong></div>
          <div>Copy-paste mode (any chat): <strong>Always ready</strong></div>
        </div>
      </div>
    </div>

    <div class="section">
      <h2>Copy-paste code-checked coach</h2>
      <p class="small muted" style="margin:0 0 10px;">Generate the exact brief prompt with fact tokens, paste into any LLM, and paste its JSON output back here — the code checker rejects any hallucinated number before saving.</p>
      <button class="quiet-btn" id="coach-gen" type="button">Build brief prompt</button>
      <div id="coach-paste-area" style="margin-top:12px;"></div>
    </div>
  `;
}

/* ==================== EVENTS ==================== */
function wireViewEvents() {
  document.getElementById("day-prev")?.addEventListener("click", () => {
    if (state.selectedDayIdx < state.dash.days.length - 1) {
      state.selectedDayIdx++;
      state.selectedItem = null;
      render();
    }
  });
  document.getElementById("day-next")?.addEventListener("click", () => {
    if (state.selectedDayIdx > 0) {
      state.selectedDayIdx--;
      state.selectedItem = null;
      render();
    }
  });

  document.querySelectorAll("[data-item]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const aid = btn.dataset.item;
      const day = state.dash.days[state.selectedDayIdx];
      for (const s of day?.sessions || []) {
        const found = s.items.find((x) => x.attempt_id === aid);
        if (found) {
          state.selectedItem = found;
          render();
          break;
        }
      }
    });
  });

  const qlSec = document.getElementById("ql-sec");
  const qlType = document.getElementById("ql-type");
  if (qlSec && qlType) {
    const syncTypes = () => {
      const sec = qlSec.value;
      let firstVis = null;
      Array.from(qlType.options).forEach((opt) => {
        const match = opt.dataset.sec === sec;
        opt.hidden = !match;
        if (match && !firstVis) firstVis = opt.value;
      });
      if (qlType.selectedOptions[0]?.hidden && firstVis) qlType.value = firstVis;
    };
    qlSec.addEventListener("change", syncTypes);
    syncTypes();
  }

  document.getElementById("quick-log-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const body = {
      section: fd.get("section"),
      qtype: fd.get("qtype"),
      difficulty: Number(fd.get("difficulty")),
      correct: fd.get("correct") === "true",
      seconds: Number(fd.get("seconds")) || null,
      clock: fd.get("clock"),
      cause: fd.get("cause") || null,
      evidence: fd.get("evidence") || null,
    };
    const msg = document.getElementById("ql-msg");
    try {
      await api("/api/log", { method: "POST", body: JSON.stringify(body) });
      msg.innerHTML = `<div class="notice">Attempt logged and verified.</div>`;
      await loadData();
    } catch (err) {
      msg.innerHTML = `<div class="notice is-err">${esc(err.message)}</div>`;
    }
  });

  document.getElementById("override-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    await api("/api/diagnosis/override", {
      method: "POST",
      body: JSON.stringify({
        attempt_id: fd.get("attempt_id"),
        cause: fd.get("cause"),
        evidence: fd.get("evidence"),
        fix: fd.get("fix"),
      }),
    });
    state.selectedItem = null;
    await loadData();
  });

  document.querySelectorAll("[data-replay-choice]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const q = state.redoQueue[state.redoIndex];
      if (!q || state.redoResult) return;
      const res = await api("/api/replay", {
        method: "POST",
        body: JSON.stringify({ question_id: q.id, given: btn.dataset.replayChoice }),
      });
      state.redoResult = res;
      render();
    });
  });
  document.getElementById("replay-next")?.addEventListener("click", () => {
    state.redoIndex = (state.redoIndex + 1) % Math.max(1, state.redoQueue.length);
    state.redoResult = null;
    render();
  });

  document.getElementById("timer-toggle")?.addEventListener("click", toggleTimer);
  document.getElementById("timer-next")?.addEventListener("click", nextTimerStep);
  document.getElementById("timer-reset")?.addEventListener("click", resetTimer);

  document.getElementById("csv-check")?.addEventListener("click", () => runCsvImport(true));
  document.getElementById("csv-save")?.addEventListener("click", () => runCsvImport(false));
  document.getElementById("coach-gen")?.addEventListener("click", loadCoachBrief);
}

function toggleTimer() {
  if (state.timer.running) {
    clearInterval(state.timer.handle);
    state.timer.running = false;
    state.timer.handle = null;
  } else {
    state.timer.running = true;
    state.timer.startedAt = state.timer.startedAt || new Date().toISOString();
    state.timer.handle = setInterval(() => {
      if (state.timer.remainingSec > 0) {
        state.timer.remainingSec--;
        const el = document.getElementById("timer-clock");
        if (el) {
          const m = Math.floor(state.timer.remainingSec / 60);
          const s = state.timer.remainingSec % 60;
          el.textContent = `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
        }
      } else {
        nextTimerStep();
      }
    }, 1000);
  }
  render();
}

function nextTimerStep() {
  const steps = state.dash?.exam?.test_day_timer || [];
  if (state.timer.stepIdx < steps.length - 1) {
    state.timer.stepIdx++;
    state.timer.remainingSec = (steps[state.timer.stepIdx].minutes || 1) * 60;
  } else {
    clearInterval(state.timer.handle);
    state.timer.running = false;
    state.timer.handle = null;
  }
  render();
}

function resetTimer() {
  clearInterval(state.timer.handle);
  state.timer.running = false;
  state.timer.handle = null;
  state.timer.startedAt = null;
  initTimerFromExam();
  render();
}

async function runCsvImport(dryRun) {
  const txt = document.getElementById("csv-input")?.value || "";
  const out = document.getElementById("csv-result");
  try {
    const res = await api("/api/import/csv", {
      method: "POST",
      body: JSON.stringify({ csv: txt, dry_run: dryRun }),
    });
    const isErr = res.unclear > 0;
    out.innerHTML = `<div class="notice ${isErr ? "is-err" : ""}">
      ${dryRun ? "Dry run:" : "Imported:"} <strong>${res.valid}</strong> valid (${res.missed} missed),
      <strong>${res.unclear}</strong> unclear${!dryRun ? `, <strong>${res.added}</strong> added (${res.skipped} duplicate skipped)` : ""}.
      ${isErr ? `<div class="small mono" style="margin-top:6px;">${esc(JSON.stringify(res.errors))}</div>` : ""}
    </div>`;
    if (!dryRun && !isErr) await loadData();
  } catch (err) {
    out.innerHTML = `<div class="notice is-err">${esc(err.message)}</div>`;
  }
}

async function loadCoachBrief() {
  const area = document.getElementById("coach-paste-area");
  try {
    const data = await api("/api/coach/brief");
    state.coachBrief = data.brief;
    area.innerHTML = `
      <div class="field"><label>1. Copy prompt into any AI chat</label><textarea rows="7" readonly class="mono" style="font-size:12px;">${esc(data.prompt)}</textarea></div>
      <div class="field" style="margin-top:10px;"><label>2. Paste returned JSON here (code checker validates every number)</label><textarea id="coach-json-in" rows="5" class="mono" style="font-size:12px;" placeholder='{"run_id": "${esc(data.brief.run_id)}", "diagnoses": [], "note": null}'></textarea></div>
      <button class="primary-btn" id="coach-apply-btn" type="button" style="margin-top:8px;">Check &amp; apply JSON</button>
      <div id="coach-apply-msg"></div>
    `;
    document.getElementById("coach-apply-btn")?.addEventListener("click", async () => {
      const raw = document.getElementById("coach-json-in")?.value || "";
      const msg = document.getElementById("coach-apply-msg");
      try {
        const rep = await api("/api/coach/apply", {
          method: "POST",
          body: JSON.stringify({ brief: state.coachBrief, output: JSON.parse(raw) }),
        });
        msg.innerHTML = `<div class="notice">Accepted ${rep.accepted_diagnoses} diagnoses; note accepted: ${rep.note_accepted}.</div>`;
        await loadData();
      } catch (err) {
        msg.innerHTML = `<div class="notice is-err">${esc(err.message)}</div>`;
      }
    });
  } catch (err) {
    area.innerHTML = `<div class="notice is-err">${esc(err.message)}</div>`;
  }
}

/* ---- Global listeners ---- */
document.querySelectorAll("[data-tab]").forEach((el) => {
  el.addEventListener("click", () => setTab(el.dataset.tab));
});
document.getElementById("theme-toggle")?.addEventListener("click", toggleTheme);
document.getElementById("theme-toggle-mobile")?.addEventListener("click", toggleTheme);
document.getElementById("sample-switch")?.addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-demo]");
  if (!btn) return;
  await api("/api/demo/switch", { method: "POST", body: JSON.stringify({ exam_id: btn.dataset.demo }) });
  state.selectedDayIdx = 0;
  state.selectedItem = null;
  await loadData();
});
document.addEventListener("keydown", (e) => {
  if (state.tab === "practice" && !state.redoResult && document.activeElement.tagName === "BODY") {
    const k = e.key.toUpperCase();
    if (["A", "B", "C", "D", "E", "F"].includes(k)) {
      document.querySelector(`[data-replay-choice="${k}"]`)?.click();
    }
  }
});

const params = new URLSearchParams(location.search);
const initialTab = location.hash.replace(/^#/, "");
if (["today", "practice", "analytics", "connect"].includes(initialTab)) {
  state.tab = initialTab;
  document.querySelectorAll("[data-tab]").forEach((el) => {
    el.classList.toggle("is-active", el.dataset.tab === initialTab);
  });
}
applyTheme(params.get("theme") || localStorage.getItem("scoreleak-theme") || "light");
loadData().catch((err) => {
  document.getElementById("view").innerHTML = `<div class="notice is-err">${esc(err.message)}</div>`;
});
