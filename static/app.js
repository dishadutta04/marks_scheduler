/* MyKawach Exam Marks Upload Window Scheduler — Frontend Controller */
(() => {
  const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const CSV_HINTS = {
    exams: "(headers: class_section,subject,exam_date,start_time,end_time,teacher_name,student_count,max_allowed_days,min_allowed_days)",
    teachers: "(headers: name,employee_code,department,daily_capacity)",
    holidays: "(headers: holiday_date,name,kind)",
  };

  const state = {
    activeScenario: "balanced_term",
    scenarios: [],
    config: null,
    teachers: [],
    holidays: [],
    exams: [],
    schedule: null,
    activeTab: "schedule",
    activeView: "class",
    ganttMode: "subjects",
    expandedRows: new Set(),
    nonWorkingDraft: [6],
    returnToExamAfterTeacher: false,
  };

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function toast(msg, type = "default") {
    const c = document.getElementById("toastContainer");
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = msg;
    c.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transition = "opacity 0.25s";
      setTimeout(() => el.remove(), 260);
    }, 3600);
  }

  async function api(url, opts = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json" },
      ...opts,
    });
    if (!res.ok) {
      let msg = `Request failed (${res.status})`;
      try {
        const data = await res.json();
        if (typeof data.detail === "string") msg = data.detail;
        else if (Array.isArray(data.detail)) {
          msg = data.detail.map((d) => `${(d.loc || []).slice(-1)[0] || "field"}: ${d.msg}`).join("; ");
        }
      } catch (_) {}
      throw new Error(msg);
    }
    return res.json();
  }

  function applyFullState(data) {
    if (data.active_scenario) state.activeScenario = data.active_scenario;
    if (data.scenarios) state.scenarios = data.scenarios;
    if (data.config) {
      state.config = data.config;
      state.nonWorkingDraft = [...(data.config.non_working_weekdays || [6])];
    }
    if (data.teachers) state.teachers = data.teachers;
    if (data.holidays) state.holidays = data.holidays;
    if (data.exams) state.exams = data.exams;
    if (data.schedule) state.schedule = data.schedule;
    renderAll();
  }

  async function loadInitial() {
    if (window.location.protocol === "file:") {
      const sb = document.getElementById("statusBanner");
      sb.className = "status-banner unachievable";
      sb.innerHTML = `<div>
        <div class="status-banner-title"><span class="badge badge-red">BACKEND NOT RUNNING</span> Open this app via the local server</div>
        <div class="status-banner-sub">You opened <code>index.html</code> directly from disk. Run <code>python run.py</code> inside <code>mykawach_marks_scheduler/</code>, then visit <strong>http://127.0.0.1:8000</strong> to configure data and generate schedules.</div>
      </div>`;
      return;
    }
    try {
      const data = await api("/api/state");
      applyFullState(data);
    } catch (err) {
      toast(`Failed to load scheduler state: ${err.message}`, "error");
    }
  }

  /* ------------------ Rendering ------------------ */

  function renderAll() {
    renderScenarioSelect();
    renderStatusBanner();
    renderKpis();
    renderFilters();
    renderScheduleTab();
    renderConflictsTab();
    renderConfigTab();
    const cfgBadge = document.getElementById("configTabBadge");
    if (cfgBadge) cfgBadge.textContent = String((state.exams || []).length);
  }

  function renderScenarioSelect() {
    const sel = document.getElementById("scenarioSelect");
    const opts = state.scenarios.map(
      (s) => `<option value="${esc(s.key)}" ${s.key === state.activeScenario ? "selected" : ""}>${esc(s.title)}</option>`
    );
    if (state.activeScenario === "custom") {
      opts.unshift(`<option value="custom" selected>Custom Data (User Configured)</option>`);
    }
    sel.innerHTML = opts.join("");
  }

  function renderStatusBanner() {
    const el = document.getElementById("statusBanner");
    const sc = state.schedule;
    if (!sc) {
      el.innerHTML = "Loading schedule…";
      return;
    }

    let cls = "feasible";
    let badge = `<span class="badge badge-green">FEASIBLE</span>`;
    let title = "All marks-upload windows fit cleanly within the preferred deadline";
    let sub = `Strategy: ${esc(sc.strategy_used || "—")} · Projected completion: ${esc(sc.projected_completion_date || "—")} (Preferred deadline: ${esc(sc.preferred_deadline)}).`;
    let action = "";

    if (!state.exams.length) {
      cls = "compressed";
      badge = `<span class="badge badge-blue">READY TO CONFIGURE</span>`;
      title = "No exam datesheet entries yet — add data directly from the front end";
      sub = "Add teachers, holidays, and exam rows under Configure Data, or import CSV / JSON sheets in bulk.";
      action = `<button class="btn btn-primary btn-sm" id="btnJumpConfigBanner">+ Configure Data</button>`;
    } else if (sc.status === "FEASIBLE_COMPRESSED") {
      cls = "compressed";
      badge = `<span class="badge badge-amber">FEASIBLE (COMPRESSED)</span>`;
      title = "Deadline achieved using controlled window compression";
      sub = `Full max_allowed_days would finish ${esc(sc.full_duration_completion_date)}. Shortened ${sc.summary.compressed_count} flexible subject window(s) (respecting min_allowed_days) to finish by ${esc(sc.projected_completion_date)}.`;
    } else if (sc.status === "DEADLINE_UNACHIEVABLE") {
      cls = "unachievable";
      badge = `<span class="badge badge-red">DEADLINE UNACHIEVABLE</span>`;
      title = "No valid schedule meets the preferred deadline — showing conflict report";
      sub = `The scheduler did NOT generate an invalid deadline-violating plan. Below shows the earliest constraint-respecting projection (${esc(sc.projected_completion_date)}) with ${sc.conflicts.length} critical conflict(s) flagged in red.`;
      action = `<button class="btn btn-danger btn-sm" id="btnJumpConflicts">View Conflicts &amp; Fixes (${sc.conflicts.length})</button>`;
    } else if (sc.status === "CONFIG_CONFLICT") {
      cls = "unachievable";
      badge = `<span class="badge badge-red">CONFIGURATION CONFLICT</span>`;
      title = "Cannot compute schedule due to invalid configuration";
      sub = `${sc.conflicts.length} critical configuration conflict(s) detected. Review Conflicts & Decisions or adjust Configure Data.`;
      action = `<button class="btn btn-danger btn-sm" id="btnJumpConflicts">Review Conflicts (${sc.conflicts.length})</button>`;
    }

    el.className = `status-banner ${cls}`;
    el.innerHTML = `
      <div>
        <div class="status-banner-title">${badge} ${esc(title)}</div>
        <div class="status-banner-sub">${sub}</div>
      </div>
      <div>${action}</div>
    `;

    const jump = document.getElementById("btnJumpConflicts");
    if (jump) jump.addEventListener("click", () => switchTab("conflicts"));
    const jumpCfg = document.getElementById("btnJumpConfigBanner");
    if (jumpCfg) jumpCfg.addEventListener("click", () => switchTab("config"));

    const tabBadge = document.getElementById("conflictTabBadge");
    const cCount = (sc.conflicts || []).length;
    tabBadge.textContent = String(cCount);
    tabBadge.className = cCount > 0 ? "tab-badge red" : "tab-badge";
  }

  function renderKpis() {
    const sc = state.schedule;
    if (!sc) return;
    const s = sc.summary;
    const okClass = s.late_or_conflicting === 0 && sc.deadline_achievable ? "ok" : "bad";
    const endLabel = sc.projected_completion_date || "—";
    const holCount = s.holidays_in_range ?? 0;

    document.getElementById("kpiGrid").innerHTML = `
      <div class="kpi-card ${okClass}">
        <div class="kpi-label">Scheduled On Time</div>
        <div class="kpi-value mono">${s.scheduled_within_deadline} / ${s.total_exams}</div>
        <div class="kpi-sub">Compressed: ${s.compressed_count}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Preferred Deadline</div>
        <div class="kpi-value mono" style="font-size:18px;">${esc(sc.preferred_deadline)}</div>
        <div class="kpi-sub">Effective: ${esc(sc.effective_deadline_working_day || "—")}</div>
      </div>
      <div class="kpi-card ${sc.deadline_achievable ? "ok" : "bad"}">
        <div class="kpi-label">Completion Date</div>
        <div class="kpi-value mono" style="font-size:18px;">${esc(endLabel)}</div>
        <div class="kpi-sub">Full-days end: ${esc(sc.full_duration_completion_date || "—")}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Overlapped Windows</div>
        <div class="kpi-value mono">${s.overlapping_assignments}</div>
        <div class="kpi-sub">Threshold: ≤ ${state.config ? state.config.max_overlap_students : 80} students</div>
      </div>
      <div class="kpi-card ${s.separated_assignments > 0 ? "warn" : ""}">
        <div class="kpi-label">Separated / Delayed</div>
        <div class="kpi-value mono">${s.separated_assignments}</div>
        <div class="kpi-sub">Threshold / cross-subject</div>
      </div>
      <div class="kpi-card ${sc.conflicts.length > 0 ? "bad" : "ok"}">
        <div class="kpi-label">Holidays &amp; Conflicts</div>
        <div class="kpi-value mono">${holCount} <span style="font-size:13px;font-weight:600;color:var(--ink-soft);">/ ${sc.conflicts.length}</span></div>
        <div class="kpi-sub">Holidays in range / Conflicts</div>
      </div>
    `;
  }

  function renderFilters() {
    const classSel = document.getElementById("filterClass");
    const teacherSel = document.getElementById("filterTeacher");
    const prevClass = classSel.value;
    const prevTeacher = teacherSel.value;

    const classes = [...new Set((state.exams || []).map((e) => e.class_section))].sort();
    classSel.innerHTML = `<option value="">All Classes</option>` +
      classes.map((c) => `<option value="${esc(c)}" ${c === prevClass ? "selected" : ""}>${esc(c)}</option>`).join("");

    const teachers = [...(state.teachers || [])].sort((a, b) => a.name.localeCompare(b.name));
    teacherSel.innerHTML = `<option value="">All Teachers</option>` +
      teachers.map((t) => `<option value="${t.id}" ${String(t.id) === prevTeacher ? "selected" : ""}>${esc(t.name)}</option>`).join("");
  }

  function getFilteredAssignments() {
    if (!state.schedule || !state.schedule.assignments) return [];
    const q = (document.getElementById("filterSearch").value || "").trim().toLowerCase();
    const cls = document.getElementById("filterClass").value;
    const tid = document.getElementById("filterTeacher").value;
    const st = document.getElementById("filterStatus").value;

    return state.schedule.assignments.filter((a) => {
      if (cls && a.class_section !== cls) return false;
      if (tid && String(a.teacher_id) !== tid) return false;
      if (st === "overlapped" && !(a.overlapped_with && a.overlapped_with.length > 0)) return false;
      if (st === "separated" && !(a.blocked_by && a.blocked_by.length > 0)) return false;
      if (st === "compressed" && !a.compressed_from) return false;
      if (st === "late" && a.within_deadline) return false;
      if (q) {
        const hay = `${a.class_section} ${a.subject} ${a.teacher_name} ${a.summary_reason}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  function assignmentBadges(a) {
    const out = [];
    if (!a.within_deadline) out.push(`<span class="badge badge-red">Late +${a.days_past_deadline}d</span>`);
    if (a.compressed_from) out.push(`<span class="badge badge-amber">Compressed ${a.compressed_from}→${a.allocated_days}d</span>`);
    if (a.overlapped_with && a.overlapped_with.length) {
      const peak = Math.max(...a.overlapped_with.map((o) => o.peak_combined_students));
      out.push(`<span class="badge badge-teal">Overlap (${peak}/${state.config.max_overlap_students})</span>`);
    }
    if (a.blocked_by && a.blocked_by.length) {
      out.push(`<span class="badge badge-indigo">Separated</span>`);
    }
    const hols = (a.skipped_dates || []).filter((s) => s.type === "holiday");
    if (hols.length) out.push(`<span class="badge badge-amber">Skipped ${hols.length} Holiday</span>`);
    if (!out.length) out.push(`<span class="badge badge-blue">Standard</span>`);
    return `<div class="tag-list">${out.join("")}</div>`;
  }

  function renderScheduleTab() {
    const box = document.getElementById("scheduleContent");
    const sc = state.schedule;
    if (!sc) return;

    if (sc.status === "CONFIG_CONFLICT") {
      box.innerHTML = `<div class="card"><div class="card-body">
        <div class="conflict-item"><strong>Schedule generation halted due to configuration conflict.</strong><br/>
        Open the <em>Conflicts &amp; Decisions</em> tab or fix the value in <em>Configure Data</em>.</div>
      </div></div>`;
      return;
    }

    if (!sc.assignments.length) {
      box.innerHTML = `<div class="card"><div class="empty-onboarding">
        <h3>Configure Your Exam Datesheet</h3>
        <p>Start by adding your teachers, school holidays, and exam rows right in the browser — or upload CSV files in bulk.</p>
        <div class="empty-onboarding-actions">
          <button class="btn btn-primary" id="btnOnboardTeacher">+ Add Teacher</button>
          <button class="btn btn-accent" id="btnOnboardExam">+ Add Exam Entry</button>
          <button class="btn btn-outline" id="btnOnboardCsv">↑ Import CSV</button>
          <button class="btn btn-outline" id="btnOnboardSample">Load Sample Scenario</button>
        </div>
      </div></div>`;
      document.getElementById("btnOnboardTeacher").addEventListener("click", () => {
        switchTab("config");
        openTeacherModal();
      });
      document.getElementById("btnOnboardExam").addEventListener("click", () => {
        switchTab("config");
        if (!state.teachers.length) {
          toast("Add at least one teacher first.", "default");
          state.returnToExamAfterTeacher = true;
          openTeacherModal();
        } else {
          openExamModal();
        }
      });
      document.getElementById("btnOnboardCsv").addEventListener("click", () => openCsvModal("exams"));
      document.getElementById("btnOnboardSample").addEventListener("click", async () => {
        try {
          const data = await api("/api/scenarios/load", { method: "POST", body: JSON.stringify({ scenario_key: "balanced_term" }) });
          applyFullState(data);
          toast("Loaded sample scenario: Balanced Pre-Board Exams", "success");
        } catch (err) {
          toast(err.message, "error");
        }
      });
      return;
    }

    const filtered = getFilteredAssignments();
    if (state.activeView === "class") {
      renderClassView(box, filtered);
    } else if (state.activeView === "teacher") {
      renderTeacherView(box, filtered);
    } else {
      renderGanttView(box, filtered);
    }
  }

  function renderClassView(box, filtered) {
    if (!filtered.length) {
      box.innerHTML = `<div class="card"><div class="card-body">No exams match the current filter.</div></div>`;
      return;
    }
    const groups = {};
    for (const a of filtered) {
      (groups[a.class_section] ||= []).push(a);
    }
    box.innerHTML = Object.keys(groups).sort().map((cls) => {
      const rows = groups[cls].map((a) => {
        const expOpen = state.expandedRows.has(`c-${a.exam_id}`);
        return `
          <tr class="${a.within_deadline ? "" : "row-conflict"}">
            <td><strong>${esc(a.subject)}</strong></td>
            <td class="mono">${esc(a.exam_date)}<br/><span style="color:var(--ink-soft);font-size:11.5px;">${esc(a.start_time)}–${esc(a.end_time)}</span></td>
            <td>${esc(a.teacher_name)}</td>
            <td class="mono">${a.student_count}</td>
            <td class="mono"><strong>${esc(a.start_date)}</strong> → <strong>${esc(a.end_date)}</strong></td>
            <td class="mono">${a.allocated_days} / ${a.max_allowed_days} d</td>
            <td>${assignmentBadges(a)}</td>
            
          </tr>
          ${expOpen ? `<tr class="explain-row"><td colspan="8">
            <strong style="font-size:12px;">Decision Explanation — ${esc(a.label)}:</strong>
            <ul class="explain-steps" style="margin-top:6px;">
              ${a.explanation_steps.map((s) => `<li>${esc(s)}</li>`).join("")}
            </ul>
          </td></tr>` : ""}
        `;
      }).join("");
      const totalStu = groups[cls][0]?.student_count || 0;
      const lateCnt = groups[cls].filter((x) => !x.within_deadline).length;
      return `
        <div class="card">
          <div class="card-header">
            <div>
              <h3 class="card-title">Class-Section ${esc(cls)}
                ${lateCnt ? `<span class="badge badge-red">${lateCnt} late</span>` : `<span class="badge badge-green">On schedule</span>`}
              </h3>
              <p class="card-subtitle">${groups[cls].length} subject(s) · ~${totalStu} students</p>
            </div>
          </div>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Subject</th><th>Exam Date &amp; Time</th><th>Teacher</th><th>Students</th>
                  <th>Upload Window</th><th>Days (Used/Max)</th><th>Status &amp; Flags</th><th></th>
                </tr>
              </thead>
              <tbody>${rows}</tbody>
            </table>
          </div>
        </div>
      `;
    }).join("");
    bindExplainToggles(box);
  }

  function renderTeacherView(box, filtered) {
    const allowedIds = new Set(filtered.map((a) => a.exam_id));
    const tSummaries = (state.schedule.teacher_view || []).filter((t) =>
      t.assignments.some((a) => allowedIds.has(a.exam_id))
    );
    if (!tSummaries.length) {
      box.innerHTML = `<div class="card"><div class="card-body">No teacher assignments match the current filter.</div></div>`;
      return;
    }

    const th = state.config ? state.config.max_overlap_students : 80;
    box.innerHTML = tSummaries.map((t) => {
      const pct = Math.min(100, t.threshold_utilization_pct || 0);
      const mClass = pct > 100 ? "meter-high" : pct >= 80 ? "meter-mid" : "meter-ok";
      const rows = t.assignments.filter((a) => allowedIds.has(a.exam_id)).map((a) => {
        const expOpen = state.expandedRows.has(`t-${a.exam_id}`);
        const peerTxt = (a.overlapped_with || []).map((o) => `${o.label} (${o.student_count})`).join(", ") || "None (solo window)";
        return `
          <tr class="${a.within_deadline ? "" : "row-conflict"}">
            <td><strong>${esc(a.class_section)}</strong> — ${esc(a.subject)}</td>
            <td class="mono">${esc(a.exam_date)}</td>
            <td class="mono">${a.student_count}</td>
            <td class="mono"><strong>${esc(a.start_date)}</strong> → <strong>${esc(a.end_date)}</strong></td>
            <td class="mono">${a.allocated_days} / ${a.max_allowed_days} d</td>
            <td style="font-size:12px;">${esc(peerTxt)}</td>
            <td>${assignmentBadges(a)}</td>
            <td><button class="explain-toggle" data-exp="t-${a.exam_id}">${expOpen ? "Hide" : "Why?"}</button></td>
          </tr>
          ${expOpen ? `<tr class="explain-row"><td colspan="8">
            <ul class="explain-steps">
              ${a.explanation_steps.map((s) => `<li>${esc(s)}</li>`).join("")}
            </ul>
          </td></tr>` : ""}
        `;
      }).join("");

      return `
        <div class="card">
          <div class="card-header">
            <div>
              <h3 class="card-title">${esc(t.teacher_name)}
                <span class="badge badge-gray">${esc(t.employee_code || "Faculty")}</span>
                ${t.late_count ? `<span class="badge badge-red">${t.late_count} deadline conflict</span>` : ""}
              </h3>
              <p class="card-subtitle">${esc(t.department || "General")} · Subjects: ${esc(t.subjects.join(", "))} · Total scripts: <strong class="mono">${t.total_students}</strong> across ${t.assigned_count} section(s)</p>
            </div>
            <div>
              <div style="font-size:11px;font-weight:700;color:var(--ink-soft);text-transform:uppercase;margin-bottom:3px;">Peak Concurrent Load vs Threshold</div>
              <div class="meter-wrap">
                <div class="meter-track"><div class="meter-fill ${mClass}" style="width:${pct}%;"></div></div>
                <span class="mono" style="font-size:12px;font-weight:700;">${t.peak_daily_students} / ${th} (${t.threshold_utilization_pct}%)</span>
              </div>
              ${t.peak_date ? `<div style="font-size:11px;color:var(--ink-soft);text-align:right;">Peak on ${esc(t.peak_date)}</div>` : ""}
            </div>
          </div>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Class &amp; Subject</th><th>Exam Date</th><th>Students</th><th>Upload Window</th>
                  <th>Days (Used/Max)</th><th>Overlapped With</th><th>Flags</th><th></th>
                </tr>
              </thead>
              <tbody>${rows}</tbody>
            </table>
          </div>
        </div>
      `;
    }).join("");
    bindExplainToggles(box);
  }

  function renderGanttView(box, filtered) {
    const dates = state.schedule.timeline_dates || [];
    if (!dates.length) {
      box.innerHTML = `<div class="card"><div class="card-body">Timeline unavailable.</div></div>`;
      return;
    }

    const headerCells = dates.map((d) => {
      const cls = [
        d.is_holiday ? "gantt-col-holiday" : d.is_weekend ? "gantt-col-weekend" : "",
        d.is_deadline ? "gantt-col-deadline" : "",
      ].join(" ");
      const tip = d.is_deadline
        ? `PREFERRED DEADLINE (${d.date})${d.reason ? " · " + d.reason : ""}`
        : (d.reason || `Working day (${d.date})`);
      return `<th class="${cls}" title="${esc(tip)}">
        <div style="font-size:9.5px;opacity:0.8;">${esc(d.month)}</div>
        <div class="mono" style="font-size:12px;font-weight:800;">${d.day_num}</div>
        <div style="font-size:9.5px;">${d.is_holiday ? "HOL" : esc(d.weekday)}</div>
        ${d.is_deadline ? `<div style="color:var(--red);font-size:9px;font-weight:800;">DL</div>` : ""}
      </th>`;
    }).join("");

    let bodyRows = "";
    if (state.ganttMode === "subjects") {
      bodyRows = filtered.map((a) => {
        const activeSet = new Set(a.working_days);
        let pillCls = "normal";
        if (!a.within_deadline) pillCls = "late";
        else if (a.compressed_from) pillCls = "compressed";
        else if (a.overlapped_with && a.overlapped_with.length) pillCls = "overlap";
        else if (a.blocked_by && a.blocked_by.length) pillCls = "separated";

        const cells = dates.map((d) => {
          const tdCls = [
            d.is_holiday ? "gantt-col-holiday" : d.is_weekend ? "gantt-col-weekend" : "",
            d.is_deadline ? "gantt-col-deadline" : "",
            d.date > state.schedule.preferred_deadline && activeSet.has(d.date) ? "gantt-col-past-dl" : "",
          ].join(" ");
          if (d.date === a.exam_date && !activeSet.has(d.date)) {
            return `<td class="${tdCls}" title="Exam Date: ${esc(a.label)} (${esc(a.start_time)}–${esc(a.end_time)})"><span class="gantt-exam-dot">E</span></td>`;
          }
          if (activeSet.has(d.date)) {
            const label = d.date === a.exam_date ? "E·U" : `${a.student_count}`;
            return `<td class="${tdCls}"><div class="gantt-pill ${pillCls}" title="${esc(a.label)} · ${esc(d.date)} · ${esc(a.summary_reason)}">${label}</div></td>`;
          }
          return `<td class="${tdCls}"></td>`;
        }).join("");

        return `<tr>
          <td class="sticky-col">
            <div style="font-weight:700;font-size:12.5px;">${esc(a.label)}</div>
            <div style="font-size:11px;color:var(--ink-soft);">${esc(a.teacher_name)} · ${a.student_count} stu · ${a.allocated_days}/${a.max_allowed_days}d</div>
          </td>
          ${cells}
        </tr>`;
      }).join("");
    } else {
      const th = state.config ? state.config.max_overlap_students : 80;
      const tMap = state.schedule.teacher_view || [];
      bodyRows = tMap.map((t) => {
        const cells = dates.map((d) => {
          const tdCls = [
            d.is_holiday ? "gantt-col-holiday" : d.is_weekend ? "gantt-col-weekend" : "",
            d.is_deadline ? "gantt-col-deadline" : "",
          ].join(" ");
          const info = t.daily_load[d.date];
          if (!info) return `<td class="${tdCls}"></td>`;
          const ratio = info.students / th;
          const hmCls = ratio > 1 ? "hm-over" : ratio >= 0.85 ? "hm-high" : ratio >= 0.5 ? "hm-mid" : "hm-low";
          return `<td class="${tdCls}"><div class="heatmap-cell ${hmCls} mono" title="${esc(t.teacher_name)} on ${esc(d.date)}: ${esc(info.exams.join(", "))} (${info.students}/${th})">${info.students}</div></td>`;
        }).join("");
        return `<tr>
          <td class="sticky-col">
            <div style="font-weight:700;font-size:12.5px;">${esc(t.teacher_name)}</div>
            <div style="font-size:11px;color:var(--ink-soft);">Peak: ${t.peak_daily_students}/${th} students · ${t.assigned_count} section(s)</div>
          </td>
          ${cells}
        </tr>`;
      }).join("");
    }

    box.innerHTML = `
      <div class="card">
        <div class="card-header">
          <div class="gantt-legend">
            <span class="legend-item"><span class="gantt-exam-dot" style="width:16px;height:16px;font-size:8px;">E</span> Exam</span>
            <span class="legend-item"><span class="legend-swatch" style="background:var(--primary);"></span> Standard</span>
            <span class="legend-item"><span class="legend-swatch" style="background:var(--teal);"></span> Allowed Overlap</span>
            <span class="legend-item"><span class="legend-swatch" style="background:var(--indigo);"></span> Separated</span>
            <span class="legend-item"><span class="legend-swatch" style="background:var(--amber);"></span> Compressed</span>
            <span class="legend-item"><span class="legend-swatch" style="background:var(--red);"></span> Past Deadline</span>
            <span class="legend-item"><span class="legend-swatch" style="background:#ffedd5;border:1px solid #fdba74;"></span> Holiday</span>
            <span class="legend-item"><span style="border-right:3px dashed var(--red);height:12px;display:inline-block;"></span> Preferred Deadline</span>
          </div>
          <div class="segmented">
            <button class="seg-btn ${state.ganttMode === "subjects" ? "active" : ""}" data-gmode="subjects">Subject Windows</button>
            <button class="seg-btn ${state.ganttMode === "heatmap" ? "active" : ""}" data-gmode="heatmap">Teacher Daily Load</button>
          </div>
        </div>
        <div class="gantt-scroll">
          <table class="gantt-table">
            <thead>
              <tr><th class="sticky-col">${state.ganttMode === "subjects" ? "Class-Section &amp; Subject" : "Teacher (Students / Day)"}</th>${headerCells}</tr>
            </thead>
            <tbody>${bodyRows}</tbody>
          </table>
        </div>
      </div>
    `;

    box.querySelectorAll("[data-gmode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.ganttMode = btn.dataset.gmode;
        renderGanttView(box, filtered);
      });
    });
  }

  function bindExplainToggles(container) {
    container.querySelectorAll(".explain-toggle").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.dataset.exp;
        if (state.expandedRows.has(key)) state.expandedRows.delete(key);
        else state.expandedRows.add(key);
        renderScheduleTab();
      });
    });
  }

  /* ------------------ Conflicts & Decisions Tab ------------------ */

  function renderConflictsTab() {
    const box = document.getElementById("conflictsContent");
    const sc = state.schedule;
    if (!sc) return;

    const conflictsHtml = sc.conflicts.length
      ? sc.conflicts.map((c) => `
          <div class="conflict-item">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
              <strong>${esc(c.title)}</strong>
              <span class="badge badge-red">${esc(c.type)}</span>
            </div>
            <p style="margin:5px 0 0;font-size:13px;color:var(--ink-muted);">${esc(c.detail)}</p>
          </div>
        `).join("")
      : `<div class="info-item" style="border-left-color:var(--green);background:var(--green-soft);border-color:#a7f3d0;">
          <strong>No critical conflicts detected!</strong> All constraints — holidays, student overlap threshold, per-subject max days, and preferred deadline — are satisfied.
         </div>`;

    const recsHtml = sc.recommendations.length
      ? `<div class="card"><div class="card-header"><div>
           <h3 class="card-title">Actionable What-If Resolutions</h3>
           <p class="card-subtitle">Computed by re-simulating the scheduler under candidate parameter adjustments.</p>
         </div></div><div class="card-body"><div class="rec-grid">
           ${sc.recommendations.map((r, idx) => `
             <div class="rec-card">
               <div>
                 <h4>${esc(r.title)}</h4>
                 <p>${esc(r.detail)}</p>
               </div>
               ${r.patch ? `<button class="btn btn-primary btn-sm" data-rec-idx="${idx}">${esc(r.action_label || "Apply Fix")}</button>` : ""}
             </div>
           `).join("")}
         </div></div></div>`
      : "";

    const warningsHtml = sc.warnings.length
      ? `<div class="card"><div class="card-header"><h3 class="card-title">Policy Notes &amp; Separation Notices (${sc.warnings.length})</h3></div>
         <div class="card-body">
           ${sc.warnings.map((w) => `
             <div class="${w.severity === "WARNING" ? "warning-item" : "info-item"}">
               <strong>${esc(w.title)}</strong>
               <div style="font-size:12.5px;color:var(--ink-muted);margin-top:2px;">${esc(w.detail)}</div>
             </div>
           `).join("")}
         </div></div>`
      : "";

    const auditRows = (sc.assignments || []).map((a) => `
      <tr class="${a.within_deadline ? "" : "row-conflict"}">
        <td style="min-width:165px;"><strong>${esc(a.label)}</strong><br/><span style="font-size:11.5px;color:var(--ink-soft);">${esc(a.teacher_name)} · ${a.student_count} stu</span></td>
        <td class="mono" style="white-space:nowrap;">${esc(a.start_date)} → ${esc(a.end_date)}<br/><span style="font-size:11.5px;color:var(--ink-soft);">${a.allocated_days}/${a.max_allowed_days} working day(s)</span></td>
        <td><ul class="explain-steps">${a.explanation_steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ul></td>
      </tr>
    `).join("");

    box.innerHTML = `
      <div class="card">
        <div class="card-header"><h3 class="card-title">Critical Conflicts (${sc.conflicts.length})</h3></div>
        <div class="card-body">${conflictsHtml}</div>
      </div>
      ${recsHtml}
      ${warningsHtml}
      <div class="card">
        <div class="card-header">
          <div>
            <h3 class="card-title">Complete Scheduling Decision Audit Log</h3>
            <p class="card-subtitle">Transparent explanation behind every allocated upload window.</p>
          </div>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Subject &amp; Teacher</th><th>Window</th><th>Step-by-Step Reasoning</th></tr></thead>
            <tbody>${auditRows || `<tr><td colspan="3">No scheduled windows available.</td></tr>`}</tbody>
          </table>
        </div>
      </div>
    `;

    box.querySelectorAll("[data-rec-idx]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const rec = sc.recommendations[Number(btn.dataset.recIdx)];
        if (!rec || !rec.patch) return;
        const merged = { ...state.config, ...rec.patch };
        try {
          const data = await api("/api/config", { method: "PUT", body: JSON.stringify(merged) });
          state.config = data.config;
          state.nonWorkingDraft = [...data.config.non_working_weekdays];
          state.schedule = data.schedule;
          renderAll();
          toast(`Applied fix: ${rec.title}`, "success");
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
  }

  /* ------------------ Configure Data Tab ------------------ */

  function renderConfigTab() {
    if (state.config) {
      document.getElementById("cfgDeadline").value = state.config.preferred_deadline;
      document.getElementById("cfgThreshold").value = state.config.max_overlap_students;
      document.getElementById("cfgStrategy").value = state.config.strategy;
      document.getElementById("cfgDailyCap").value = state.config.default_daily_capacity;
      document.getElementById("cfgCutoff").value = state.config.morning_exam_end_cutoff;
      document.getElementById("cfgCompression").checked = !!state.config.enable_deadline_compression;
      document.getElementById("cfgSameDay").checked = !!state.config.allow_same_day_morning_exam;
      document.getElementById("cfgDiffSubject").checked = !!state.config.allow_diff_subject_overlap;
      document.getElementById("cfgEnforceCap").checked = !!state.config.enforce_capacity_min_days;
      renderWeekdayChips();
    }

    // Holidays
    const holBody = document.getElementById("holidaysTableBody");
    holBody.innerHTML = state.holidays.length
      ? state.holidays.map((h) => `
          <tr>
            <td class="mono">${esc(h.holiday_date)}</td>
            <td><strong>${esc(h.name)}</strong></td>
            <td><span class="badge badge-amber">${esc(h.kind)}</span></td>
            <td style="white-space:nowrap;text-align:right;">
              <button class="btn btn-outline btn-sm" data-edit-hol="${h.id}">Edit</button>
              <button class="btn btn-danger btn-sm" data-del-hol="${h.id}">Delete</button>
            </td>
          </tr>
        `).join("")
      : `<tr><td colspan="4" style="color:var(--ink-soft);">No school holidays configured. Add one above or import a CSV.</td></tr>`;

    holBody.querySelectorAll("[data-edit-hol]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const h = state.holidays.find((x) => x.id === Number(btn.dataset.editHol));
        if (h) openHolidayModal(h);
      });
    });
    holBody.querySelectorAll("[data-del-hol]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          const data = await api(`/api/holidays/${btn.dataset.delHol}`, { method: "DELETE" });
          applyFullState(data);
          toast("Holiday removed & schedule refreshed", "success");
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });

    // Teachers
    const assignCounts = {};
    for (const e of state.exams) assignCounts[e.teacher_id] = (assignCounts[e.teacher_id] || 0) + 1;
    const tBody = document.getElementById("teachersTableBody");
    tBody.innerHTML = state.teachers.length
      ? state.teachers.map((t) => `
          <tr>
            <td class="mono">${esc(t.employee_code || "—")}</td>
            <td><strong>${esc(t.name)}</strong></td>
            <td>${esc(t.department || "—")}</td>
            <td class="mono">${t.daily_capacity > 0 ? `${t.daily_capacity} scripts/day` : `Default (${state.config?.default_daily_capacity || 40})`}</td>
            <td class="mono">${assignCounts[t.id] || 0}</td>
            <td style="white-space:nowrap;">
              <button class="btn btn-outline btn-sm" data-edit-teacher="${t.id}">Edit</button>
              <button class="btn btn-danger btn-sm" data-del-teacher="${t.id}">Delete</button>
            </td>
          </tr>
        `).join("")
      : `<tr><td colspan="6" style="color:var(--ink-soft);">No teachers added yet. Click <strong>+ Add Teacher</strong> or import a CSV.</td></tr>`;

    tBody.querySelectorAll("[data-edit-teacher]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const t = state.teachers.find((x) => x.id === Number(btn.dataset.editTeacher));
        if (t) openTeacherModal(t);
      });
    });
    tBody.querySelectorAll("[data-del-teacher]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          const data = await api(`/api/teachers/${btn.dataset.delTeacher}`, { method: "DELETE" });
          applyFullState(data);
          toast("Teacher deleted", "success");
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });

    // Exams
    const eBody = document.getElementById("examsTableBody");
    eBody.innerHTML = state.exams.length
      ? state.exams.map((e) => `
          <tr>
            <td><strong>${esc(e.class_section)}</strong></td>
            <td>${esc(e.subject)}</td>
            <td class="mono">${esc(e.exam_date)}</td>
            <td class="mono">${esc(e.start_time)}–${esc(e.end_time)}</td>
            <td>${esc(e.teacher_name || `#${e.teacher_id}`)}</td>
            <td class="mono">${e.student_count}</td>
            <td class="mono">${e.min_allowed_days} / ${e.max_allowed_days} d</td>
            <td style="white-space:nowrap;">
              <button class="btn btn-outline btn-sm" data-edit-exam="${e.id}">Edit</button>
              <button class="btn btn-outline btn-sm" data-dup-exam="${e.id}" title="Duplicate for another class-section">Duplicate</button>
              <button class="btn btn-danger btn-sm" data-del-exam="${e.id}">Delete</button>
            </td>
          </tr>
        `).join("")
      : `<tr><td colspan="8" style="color:var(--ink-soft);">No exam entries configured. Click <strong>+ Add Exam Entry</strong> or use <strong>Import CSV</strong>.</td></tr>`;

    eBody.querySelectorAll("[data-edit-exam]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const e = state.exams.find((x) => x.id === Number(btn.dataset.editExam));
        if (e) openExamModal(e, false);
      });
    });
    eBody.querySelectorAll("[data-dup-exam]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const e = state.exams.find((x) => x.id === Number(btn.dataset.dupExam));
        if (e) openExamModal(e, true);
      });
    });
    eBody.querySelectorAll("[data-del-exam]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          const data = await api(`/api/exams/${btn.dataset.delExam}`, { method: "DELETE" });
          applyFullState(data);
          toast("Exam deleted & schedule refreshed", "success");
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
  }

  function renderWeekdayChips() {
    const wrap = document.getElementById("weekdayChips");
    wrap.innerHTML = WEEKDAYS.map((name, idx) => {
      const isOff = state.nonWorkingDraft.includes(idx);
      return `<button type="button" class="day-chip ${isOff ? "off" : ""}" data-wd="${idx}">${name}${isOff ? " (Off)" : ""}</button>`;
    }).join("");
    wrap.querySelectorAll("[data-wd]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const d = Number(btn.dataset.wd);
        if (state.nonWorkingDraft.includes(d)) {
          state.nonWorkingDraft = state.nonWorkingDraft.filter((x) => x !== d);
        } else {
          state.nonWorkingDraft = [...state.nonWorkingDraft, d].sort();
        }
        renderWeekdayChips();
      });
    });
  }

  /* ------------------ Modals ------------------ */

  function openModal(id) { document.getElementById(id).classList.add("open"); }
  function closeModal(id) { document.getElementById(id).classList.remove("open"); }

  function openTeacherModal(teacher = null) {
    document.getElementById("teacherModalTitle").textContent = teacher ? "Edit Teacher" : "Add Teacher";
    document.getElementById("tId").value = teacher ? teacher.id : "";
    document.getElementById("tName").value = teacher ? teacher.name : "";
    document.getElementById("tCode").value = teacher ? teacher.employee_code : "";
    document.getElementById("tDept").value = teacher ? teacher.department : "";
    document.getElementById("tCap").value = teacher ? teacher.daily_capacity : 0;
    openModal("teacherModal");
    setTimeout(() => document.getElementById("tName").focus(), 40);
  }

  function openHolidayModal(holiday) {
    document.getElementById("heId").value = holiday.id;
    document.getElementById("heDate").value = holiday.holiday_date;
    document.getElementById("heName").value = holiday.name;
    document.getElementById("heKind").value = holiday.kind;
    openModal("holidayModal");
  }

  function populateExamTeacherOptions(selectedId = null) {
    const sel = document.getElementById("eTeacher");
    sel.innerHTML = state.teachers
      .map((t) => `<option value="${t.id}" ${selectedId === t.id ? "selected" : ""}>${esc(t.name)} (${esc(t.department || "Faculty")})</option>`)
      .join("");
  }

  function openExamModal(exam = null, isDuplicate = false) {
    populateExamTeacherOptions(exam ? exam.teacher_id : (state.teachers[0]?.id ?? null));
    document.getElementById("examModalTitle").textContent = isDuplicate
      ? "Duplicate Exam for Another Section"
      : (exam ? "Edit Exam Entry" : "Add Exam Entry");
    document.getElementById("eId").value = (exam && !isDuplicate) ? exam.id : "";
    document.getElementById("eClass").value = isDuplicate ? "" : (exam ? exam.class_section : "");
    document.getElementById("eSubject").value = exam ? exam.subject : "";
    document.getElementById("eDate").value = exam ? exam.exam_date : (state.config?.preferred_deadline || "");
    document.getElementById("eStart").value = exam ? exam.start_time : "09:00";
    document.getElementById("eEnd").value = exam ? exam.end_time : "12:00";
    document.getElementById("eStudents").value = exam ? exam.student_count : 35;
    document.getElementById("eMinDays").value = exam ? exam.min_allowed_days : 1;
    document.getElementById("eMaxDays").value = exam ? exam.max_allowed_days : 3;
    openModal("examModal");
    setTimeout(() => document.getElementById("eClass").focus(), 40);
  }

  function syncCsvModalHints() {
    const kind = document.getElementById("csvKind").value;
    document.getElementById("csvHeadersHint").textContent = CSV_HINTS[kind] || "";
    document.getElementById("csvAutoTeacherWrap").style.display = kind === "exams" ? "block" : "none";
  }

  function openCsvModal(defaultKind = "exams") {
    document.getElementById("csvKind").value = defaultKind;
    document.getElementById("csvMode").value = "append";
    document.getElementById("csvFileInput").value = "";
    document.getElementById("csvImportSummary").innerHTML = "";
    syncCsvModalHints();
    openModal("csvImportModal");
  }

  function switchTab(tab) {
    state.activeTab = tab;
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tab}`));
  }

  async function saveExamFromModal(addAnother = false) {
    const form = document.getElementById("examForm");
    if (!form.reportValidity()) return;
    if (!state.teachers.length) {
      toast("Add at least one teacher before saving an exam.", "error");
      return;
    }
    const id = document.getElementById("eId").value;
    const payload = {
      class_section: document.getElementById("eClass").value.trim(),
      subject: document.getElementById("eSubject").value.trim(),
      exam_date: document.getElementById("eDate").value,
      start_time: document.getElementById("eStart").value,
      end_time: document.getElementById("eEnd").value,
      teacher_id: Number(document.getElementById("eTeacher").value),
      student_count: Number(document.getElementById("eStudents").value),
      min_allowed_days: Number(document.getElementById("eMinDays").value),
      max_allowed_days: Number(document.getElementById("eMaxDays").value),
    };
    try {
      const data = await api(id ? `/api/exams/${id}` : "/api/exams", {
        method: id ? "PUT" : "POST",
        body: JSON.stringify(payload),
      });
      applyFullState(data);
      if (addAnother) {
        document.getElementById("eId").value = "";
        document.getElementById("examModalTitle").textContent = "Add Another Section (Same Subject)";
        document.getElementById("eClass").value = "";
        document.getElementById("eClass").focus();
        toast(`Saved ${payload.class_section} — ${payload.subject}. Enter next class-section.`, "success");
      } else {
        closeModal("examModal");
        toast(id ? "Exam updated & schedule refreshed" : "Exam added & schedule refreshed", "success");
      }
    } catch (err) {
      toast(err.message, "error");
    }
  }

  /* ------------------ Wire Events ------------------ */

  document.querySelectorAll(".tab-btn").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));
  document.querySelectorAll(".seg-btn[data-view]").forEach((b) => {
    b.addEventListener("click", () => {
      state.activeView = b.dataset.view;
      document.querySelectorAll(".seg-btn[data-view]").forEach((x) => x.classList.toggle("active", x === b));
      renderScheduleTab();
    });
  });

  ["filterSearch", "filterClass", "filterTeacher", "filterStatus"].forEach((id) => {
    document.getElementById(id).addEventListener("input", renderScheduleTab);
    document.getElementById(id).addEventListener("change", renderScheduleTab);
  });

  document.getElementById("btnQuickConfigure").addEventListener("click", () => {
    switchTab("config");
    window.scrollTo({ top: 0, behavior: "smooth" });
  });

  document.getElementById("scenarioSelect").addEventListener("change", async (e) => {
    if (e.target.value === "custom") return;
    try {
      const data = await api("/api/scenarios/load", { method: "POST", body: JSON.stringify({ scenario_key: e.target.value }) });
      state.expandedRows.clear();
      applyFullState(data);
      toast(`Loaded scenario: ${e.target.options[e.target.selectedIndex].text}`, "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  document.getElementById("btnResetScenario").addEventListener("click", async () => {
    const key = state.activeScenario === "custom" ? "balanced_term" : state.activeScenario;
    try {
      const data = await api("/api/scenarios/load", { method: "POST", body: JSON.stringify({ scenario_key: key }) });
      state.expandedRows.clear();
      applyFullState(data);
      toast("Sample scenario loaded", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  document.getElementById("btnRegenerate").addEventListener("click", async () => {
    try {
      const sched = await api("/api/schedule/generate", { method: "POST" });
      state.schedule = sched;
      renderAll();
      toast(`Schedule generated — status: ${sched.status}`, sched.deadline_achievable ? "success" : "default");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  document.getElementById("btnExportCsv").addEventListener("click", () => {
    window.location.href = "/api/schedule/export-csv";
  });

  // Bulk Data Management Toolbar
  document.getElementById("btnOpenCsvImport").addEventListener("click", () => openCsvModal("exams"));
  document.getElementById("btnImportExamsQuick").addEventListener("click", () => openCsvModal("exams"));
  document.getElementById("btnImportTeachersQuick").addEventListener("click", () => openCsvModal("teachers"));
  document.getElementById("btnImportHolidaysQuick").addEventListener("click", () => openCsvModal("holidays"));

  document.getElementById("csvKind").addEventListener("change", syncCsvModalHints);
  document.getElementById("btnDownloadCsvTemplate").addEventListener("click", () => {
    const kind = document.getElementById("csvKind").value;
    window.location.href = `/api/import/template/${kind}`;
  });
  document.getElementById("csvFileInput").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      document.getElementById("csvTextArea").value = await file.text();
    } catch (err) {
      toast(`Could not read file: ${err.message}`, "error");
    }
  });
  document.getElementById("csvImportForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const kind = document.getElementById("csvKind").value;
    const mode = document.getElementById("csvMode").value;
    const csvText = document.getElementById("csvTextArea").value;
    const autoCreate = document.getElementById("csvAutoCreateTeachers").checked;
    try {
      const data = await api(`/api/import/csv/${kind}`, {
        method: "POST",
        body: JSON.stringify({ csv_text: csvText, mode, auto_create_teachers: autoCreate }),
      });
      applyFullState(data);
      const r = data.import_report;
      const errList = (r.errors || []).map((x) => `<li>${esc(x)}</li>`).join("");
      const box = document.getElementById("csvImportSummary");
      box.className = r.error_count ? "import-summary has-errors" : "import-summary";
      box.innerHTML = `<strong>Imported ${r.inserted} ${esc(kind)} row(s)</strong>`
        + (r.skipped ? ` · ${r.skipped} duplicate(s) skipped` : "")
        + (r.created_teachers ? ` · ${r.created_teachers} teacher(s) auto-created` : "")
        + (r.error_count ? ` · ${r.error_count} row error(s):<ul>${errList}</ul>` : " with no errors.");
      toast(`CSV import finished: ${r.inserted} added`, r.error_count ? "default" : "success");
    } catch (err) {
      const box = document.getElementById("csvImportSummary");
      box.className = "import-summary has-errors";
      box.innerHTML = `<strong>Import error:</strong> ${esc(err.message)}`;
      toast(err.message, "error");
    }
  });

  // Export / Import JSON Workspace
  document.getElementById("btnExportJson").addEventListener("click", () => {
    window.location.href = "/api/data/export-json";
  });
  document.getElementById("btnTriggerJsonImport").addEventListener("click", () => {
    document.getElementById("jsonFileInput").value = "";
    document.getElementById("jsonFileInput").click();
  });
  document.getElementById("jsonFileInput").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const parsed = JSON.parse(await file.text());
      const data = await api("/api/data/import-json", { method: "POST", body: JSON.stringify(parsed) });
      state.expandedRows.clear();
      applyFullState(data);
      const r = data.import_report;
      toast(`Workspace loaded: ${r.teachers_imported} teachers, ${r.holidays_imported} holidays, ${r.exams_imported} exams`, "success");
      if (r.errors && r.errors.length) {
        toast(`${r.errors.length} exam row(s) failed validation during import.`, "error");
      }
    } catch (err) {
      toast(`JSON import failed: ${err.message}`, "error");
    }
  });

  // Start Blank / Clear Data
  document.getElementById("btnOpenClearModal").addEventListener("click", () => openModal("clearModal"));
  async function runClear(scope) {
    try {
      const data = await api("/api/data/clear", { method: "POST", body: JSON.stringify({ scope }) });
      state.expandedRows.clear();
      applyFullState(data);
      closeModal("clearModal");
      toast(scope === "all" ? "Cleared all teachers, holidays, and exams." : "Cleared exam datesheet entries.", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  }
  document.getElementById("btnClearExamsOnly").addEventListener("click", () => runClear("exams_only"));
  document.getElementById("btnClearAll").addEventListener("click", () => runClear("all"));

  // Config Settings Form
  document.getElementById("configForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      preferred_deadline: document.getElementById("cfgDeadline").value,
      max_overlap_students: Number(document.getElementById("cfgThreshold").value),
      non_working_weekdays: [...state.nonWorkingDraft],
      allow_same_day_morning_exam: document.getElementById("cfgSameDay").checked,
      morning_exam_end_cutoff: document.getElementById("cfgCutoff").value || "12:30",
      allow_diff_subject_overlap: document.getElementById("cfgDiffSubject").checked,
      enforce_capacity_min_days: document.getElementById("cfgEnforceCap").checked,
      default_daily_capacity: Number(document.getElementById("cfgDailyCap").value) || 40,
      enable_deadline_compression: document.getElementById("cfgCompression").checked,
      strategy: document.getElementById("cfgStrategy").value,
    };
    try {
      const data = await api("/api/config", { method: "PUT", body: JSON.stringify(payload) });
      state.config = data.config;
      state.schedule = data.schedule;
      renderAll();
      toast("Settings saved & schedule regenerated", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  // Holidays Add & Edit
  document.getElementById("holidayForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      holiday_date: document.getElementById("holDate").value,
      name: document.getElementById("holName").value.trim(),
      kind: document.getElementById("holKind").value,
    };
    try {
      const data = await api("/api/holidays", { method: "POST", body: JSON.stringify(payload) });
      applyFullState(data);
      document.getElementById("holName").value = "";
      toast("Holiday added & schedule refreshed", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  document.getElementById("holidayEditForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = document.getElementById("heId").value;
    const payload = {
      holiday_date: document.getElementById("heDate").value,
      name: document.getElementById("heName").value.trim(),
      kind: document.getElementById("heKind").value,
    };
    try {
      const data = await api(`/api/holidays/${id}`, { method: "PUT", body: JSON.stringify(payload) });
      applyFullState(data);
      closeModal("holidayModal");
      toast("Holiday updated & schedule refreshed", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  // Teachers & Exams
  document.getElementById("btnAddTeacher").addEventListener("click", () => {
    state.returnToExamAfterTeacher = false;
    openTeacherModal();
  });
  document.getElementById("btnInlineAddTeacher").addEventListener("click", () => {
    state.returnToExamAfterTeacher = true;
    openTeacherModal();
  });
  document.getElementById("btnAddExam").addEventListener("click", () => {
    if (!state.teachers.length) {
      toast("Add at least one teacher before creating an exam.", "default");
      state.returnToExamAfterTeacher = true;
      openTeacherModal();
      return;
    }
    openExamModal();
  });

  document.getElementById("teacherForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = document.getElementById("tId").value;
    const payload = {
      name: document.getElementById("tName").value.trim(),
      employee_code: document.getElementById("tCode").value.trim(),
      department: document.getElementById("tDept").value.trim(),
      daily_capacity: Number(document.getElementById("tCap").value) || 0,
    };
    try {
      const data = await api(id ? `/api/teachers/${id}` : "/api/teachers", {
        method: id ? "PUT" : "POST",
        body: JSON.stringify(payload),
      });
      applyFullState(data);
      closeModal("teacherModal");
      toast(id ? "Teacher updated" : "Teacher added", "success");
      if (state.returnToExamAfterTeacher && data.teacher) {
        state.returnToExamAfterTeacher = false;
        if (!document.getElementById("examModal").classList.contains("open")) {
          openExamModal(null, false);
        }
        populateExamTeacherOptions(data.teacher.id);
      }
    } catch (err) {
      toast(err.message, "error");
    }
  });

  document.getElementById("examForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    await saveExamFromModal(false);
  });
  document.getElementById("btnSaveAndAddAnother").addEventListener("click", async () => {
    await saveExamFromModal(true);
  });

  document.querySelectorAll("[data-close]").forEach((b) =>
    b.addEventListener("click", () => closeModal(b.dataset.close))
  );
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      ["teacherModal", "holidayModal", "examModal", "csvImportModal", "clearModal"].forEach(closeModal);
    }
  });

  loadInitial();
})();
