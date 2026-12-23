"""Core custom exam marks-upload window scheduling engine.

Implemented purely with the Python standard library — no paid APIs, LLMs,
or third-party scheduling solvers required.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Dict, List, Optional, Sequence, Tuple

WEEKDAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def parse_iso_date(value: str) -> date:
    return date.fromisoformat(value)


def normalize_subject(subject: str) -> str:
    return " ".join(subject.strip().lower().split())


@dataclass
class Holiday:
    holiday_date: date
    name: str
    kind: str = "School"


@dataclass
class Teacher:
    id: int
    name: str
    employee_code: str = ""
    department: str = ""
    daily_capacity: int = 0


@dataclass
class ExamTask:
    id: int
    class_section: str
    subject: str
    exam_date: date
    start_time: str
    end_time: str
    teacher_id: int
    student_count: int
    max_allowed_days: int
    min_allowed_days: int = 1

    @property
    def subject_key(self) -> str:
        return normalize_subject(self.subject)

    @property
    def label(self) -> str:
        return f"{self.class_section} — {self.subject}"


@dataclass
class SchedulerConfig:
    preferred_deadline: date
    max_overlap_students: int = 80
    non_working_weekdays: List[int] = field(default_factory=lambda: [6])
    allow_same_day_morning_exam: bool = False
    morning_exam_end_cutoff: str = "12:30"
    allow_diff_subject_overlap: bool = False
    enforce_capacity_min_days: bool = False
    default_daily_capacity: int = 40
    enable_deadline_compression: bool = True
    strategy: str = "auto_best"


@dataclass
class PlacedWindow:
    exam: ExamTask
    start_date: date
    end_date: date
    working_days: List[date]
    skipped_dates: List[Dict[str, str]]
    allocated_days: int
    earliest_eligible_start: date
    compressed_from: Optional[int] = None
    overlapped_with: List[Dict[str, object]] = field(default_factory=list)
    blocked_by: List[Dict[str, object]] = field(default_factory=list)
    explanation_steps: List[str] = field(default_factory=list)
    summary_reason: str = ""
    within_deadline: bool = True
    days_past_deadline: int = 0
    working_days_buffer: int = 0


class SchoolCalendar:
    """Calendar helper aware of school holidays and configurable weekly offs."""

    def __init__(self, holidays: Sequence[Holiday], non_working_weekdays: Sequence[int]):
        self.holiday_map: Dict[date, List[Holiday]] = defaultdict(list)
        for h in holidays:
            self.holiday_map[h.holiday_date].append(h)
        self.non_working_weekdays = set(non_working_weekdays)

    def has_any_working_weekday(self) -> bool:
        return len(self.non_working_weekdays) < 7

    def non_working_reason(self, d: date) -> Optional[str]:
        reasons = []
        if d in self.holiday_map:
            names = ", ".join(h.name for h in self.holiday_map[d])
            reasons.append(f"Holiday: {names}")
        if d.weekday() in self.non_working_weekdays:
            reasons.append(f"Weekly off ({WEEKDAY_NAMES[d.weekday()]})")
        return " & ".join(reasons) if reasons else None

    def is_working_day(self, d: date) -> bool:
        return d.weekday() not in self.non_working_weekdays and d not in self.holiday_map

    def next_working_day_on_or_after(self, d: date, max_scan: int = 730) -> Optional[date]:
        cur = d
        for _ in range(max_scan):
            if self.is_working_day(cur):
                return cur
            cur += timedelta(days=1)
        return None

    def last_working_day_on_or_before(self, d: date, max_scan: int = 730) -> Optional[date]:
        cur = d
        for _ in range(max_scan):
            if self.is_working_day(cur):
                return cur
            cur -= timedelta(days=1)
        return None

    def working_days_between(self, start: date, end: date) -> List[date]:
        if end < start:
            return []
        days: List[date] = []
        cur = start
        while cur <= end:
            if self.is_working_day(cur):
                days.append(cur)
            cur += timedelta(days=1)
        return days

    def skipped_between(self, start: date, end: date) -> List[Dict[str, str]]:
        out: List[Dict[str, str]] = []
        if end < start:
            return out
        cur = start
        while cur <= end:
            reason = self.non_working_reason(cur)
            if reason:
                is_holiday = cur in self.holiday_map
                out.append({
                    "date": cur.isoformat(),
                    "reason": reason,
                    "type": "holiday" if is_holiday else "weekend",
                })
            cur += timedelta(days=1)
        return out

    def build_window(self, start: date, num_working_days: int, max_scan: int = 730) -> Tuple[date, date, List[date], List[Dict[str, str]]]:
        first = self.next_working_day_on_or_after(start, max_scan=max_scan)
        if first is None:
            raise ValueError("Unable to locate working days within scheduling horizon.")
        active: List[date] = []
        cur = first
        steps = 0
        while len(active) < num_working_days and steps < max_scan:
            if self.is_working_day(cur):
                active.append(cur)
            if len(active) < num_working_days:
                cur += timedelta(days=1)
            steps += 1
        if len(active) < num_working_days:
            raise ValueError("Unable to allocate requested working days within scheduling horizon.")
        end = active[-1]
        skipped = self.skipped_between(first, end)
        return first, end, active, skipped


def _earliest_eligible_start(exam: ExamTask, calendar: SchoolCalendar, config: SchedulerConfig) -> Optional[date]:
    if (
        config.allow_same_day_morning_exam
        and exam.end_time <= config.morning_exam_end_cutoff
        and calendar.is_working_day(exam.exam_date)
    ):
        return exam.exam_date
    return calendar.next_working_day_on_or_after(exam.exam_date + timedelta(days=1))


def _effective_min_days(exam: ExamTask, teacher: Teacher, config: SchedulerConfig) -> int:
    floor = max(1, min(exam.min_allowed_days, exam.max_allowed_days))
    if config.enforce_capacity_min_days:
        cap = teacher.daily_capacity if teacher.daily_capacity > 0 else config.default_daily_capacity
        if cap > 0:
            cap_days = math.ceil(exam.student_count / cap)
            floor = max(floor, min(exam.max_allowed_days, cap_days))
    return floor


def _check_day_conflict(
    day: date,
    exam: ExamTask,
    teacher_day_map: Dict[Tuple[int, date], List[PlacedWindow]],
    config: SchedulerConfig,
) -> Optional[Dict[str, object]]:
    existing = teacher_day_map.get((exam.teacher_id, day), [])
    if not existing:
        return None

    same_subj = [w for w in existing if w.exam.subject_key == exam.subject_key]
    diff_subj = [w for w in existing if w.exam.subject_key != exam.subject_key]

    if diff_subj and not config.allow_diff_subject_overlap:
        peers = [w.exam.label for w in diff_subj]
        return {
            "date": day.isoformat(),
            "reason_code": "DIFF_SUBJECT_SEPARATION",
            "blocking_exams": peers,
            "combined_students": sum(w.exam.student_count for w in existing) + exam.student_count,
            "threshold": config.max_overlap_students,
            "message": f"Teacher already assigned different subject(s) {', '.join(peers)} on {day.isoformat()}.",
        }

    same_load = sum(w.exam.student_count for w in same_subj) + exam.student_count
    if same_subj and same_load > config.max_overlap_students:
        peers = [w.exam.label for w in same_subj]
        return {
            "date": day.isoformat(),
            "reason_code": "THRESHOLD_OVERFLOW",
            "blocking_exams": peers,
            "combined_students": same_load,
            "threshold": config.max_overlap_students,
            "message": (
                f"Overlapping with {', '.join(peers)} gives {same_load} students "
                f"(exceeds threshold {config.max_overlap_students})."
            ),
        }

    if diff_subj and config.allow_diff_subject_overlap:
        total_load = sum(w.exam.student_count for w in existing) + exam.student_count
        if total_load > config.max_overlap_students:
            peers = [w.exam.label for w in existing]
            return {
                "date": day.isoformat(),
                "reason_code": "TOTAL_LOAD_THRESHOLD",
                "blocking_exams": peers,
                "combined_students": total_load,
                "threshold": config.max_overlap_students,
                "message": (
                    f"Combined cross-subject load with {', '.join(peers)} reaches {total_load} students "
                    f"(exceeds threshold {config.max_overlap_students})."
                ),
            }

    return None


def _order_exams(
    exams: List[ExamTask],
    durations: Dict[int, int],
    calendar: SchoolCalendar,
    config: SchedulerConfig,
    strategy: str,
) -> List[ExamTask]:
    teacher_subj_total: Dict[Tuple[int, str], int] = defaultdict(int)
    teacher_total_days: Dict[int, int] = defaultdict(int)
    for ex in exams:
        teacher_subj_total[(ex.teacher_id, ex.subject_key)] += ex.student_count
        teacher_total_days[ex.teacher_id] += durations[ex.id]

    eff_deadline = calendar.last_working_day_on_or_before(config.preferred_deadline) or config.preferred_deadline

    def slack(ex: ExamTask) -> int:
        est = _earliest_eligible_start(ex, calendar, config)
        if est is None:
            return -9999
        avail = len(calendar.working_days_between(est, eff_deadline))
        return avail - durations[ex.id]

    if strategy == "earliest_exam_first":
        return sorted(
            exams,
            key=lambda e: (e.exam_date, e.end_time, -e.student_count, -durations[e.id], e.id),
        )
    if strategy == "largest_load_first":
        return sorted(
            exams,
            key=lambda e: (-teacher_subj_total[(e.teacher_id, e.subject_key)], -e.student_count, e.exam_date, e.id),
        )
    if strategy == "least_slack_first":
        return sorted(
            exams,
            key=lambda e: (slack(e), -teacher_total_days[e.teacher_id], e.exam_date, -e.student_count, e.id),
        )
    if strategy == "teacher_subject_grouped":
        return sorted(
            exams,
            key=lambda e: (
                -teacher_total_days[e.teacher_id],
                e.teacher_id,
                e.subject_key,
                e.exam_date,
                -e.student_count,
                e.id,
            ),
        )
    return sorted(exams, key=lambda e: (e.exam_date, -e.student_count, e.id))


def _place_all(
    exams: List[ExamTask],
    durations: Dict[int, int],
    teachers_by_id: Dict[int, Teacher],
    calendar: SchoolCalendar,
    config: SchedulerConfig,
    strategy: str,
) -> Tuple[List[PlacedWindow], int, date, int]:
    """Run deterministic greedy packing for one ordering and duration vector."""
    ordered = _order_exams(exams, durations, calendar, config, strategy)
    teacher_day_map: Dict[Tuple[int, date], List[PlacedWindow]] = defaultdict(list)
    placed: List[PlacedWindow] = []
    eff_deadline = calendar.last_working_day_on_or_before(config.preferred_deadline) or config.preferred_deadline

    for ex in ordered:
        dur = durations[ex.id]
        est = _earliest_eligible_start(ex, calendar, config)
        if est is None:
            raise ValueError(f"No working start date available for {ex.label}.")

        candidate = est
        blocked_events: List[Dict[str, object]] = []
        chosen: Optional[Tuple[date, date, List[date], List[Dict[str, str]]]] = None

        for _ in range(730):
            ws, we, active_days, skipped = calendar.build_window(candidate, dur)
            conflict_found: Optional[Dict[str, object]] = None
            for d in active_days:
                c = _check_day_conflict(d, ex, teacher_day_map, config)
                if c is not None:
                    conflict_found = c
                    break
            if conflict_found is None:
                chosen = (ws, we, active_days, skipped)
                break
            blocked_events.append(conflict_found)
            # Advance to the next working day after the conflicting date.
            conflict_date = parse_iso_date(str(conflict_found["date"]))
            nxt = calendar.next_working_day_on_or_after(conflict_date + timedelta(days=1))
            if nxt is None:
                raise ValueError(f"Exceeded scheduling horizon while resolving conflict for {ex.label}.")
            candidate = nxt

        if chosen is None:
            raise ValueError(f"Unable to place {ex.label} within 730-day horizon.")

        ws, we, active_days, skipped = chosen
        within_dl = we <= config.preferred_deadline
        days_past = max(0, (we - config.preferred_deadline).days) if not within_dl else 0
        if within_dl:
            buf = len(calendar.working_days_between(we, eff_deadline)) - 1
            buf = max(0, buf)
        else:
            buf = -len(calendar.working_days_between(eff_deadline + timedelta(days=1), we))

        pw = PlacedWindow(
            exam=ex,
            start_date=ws,
            end_date=we,
            working_days=active_days,
            skipped_dates=skipped,
            allocated_days=len(active_days),
            earliest_eligible_start=est,
            compressed_from=ex.max_allowed_days if dur < ex.max_allowed_days else None,
            blocked_by=blocked_events,
            within_deadline=within_dl,
            days_past_deadline=days_past,
            working_days_buffer=buf,
        )
        placed.append(pw)
        for d in active_days:
            teacher_day_map[(ex.teacher_id, d)].append(pw)

    # Populate symmetric overlap metadata & rich human-readable explanations
    _annotate_explanations(placed, teacher_day_map, teachers_by_id, calendar, config)

    late_count = sum(1 for w in placed if not w.within_deadline)
    max_end = max((w.end_date for w in placed), default=config.preferred_deadline)
    total_overrun = sum(max(0, -w.working_days_buffer) for w in placed if not w.within_deadline)
    return placed, late_count, max_end, total_overrun


def _annotate_explanations(
    placed: List[PlacedWindow],
    teacher_day_map: Dict[Tuple[int, date], List[PlacedWindow]],
    teachers_by_id: Dict[int, Teacher],
    calendar: SchoolCalendar,
    config: SchedulerConfig,
) -> None:
    eff_deadline = calendar.last_working_day_on_or_before(config.preferred_deadline) or config.preferred_deadline

    for pw in placed:
        ex = pw.exam
        teacher_name = teachers_by_id[ex.teacher_id].name
        steps: List[str] = []

        # Step 1: Exam date to earliest start
        pre_skipped = calendar.skipped_between(ex.exam_date + timedelta(days=1), pw.earliest_eligible_start - timedelta(days=1))
        if pw.earliest_eligible_start == ex.exam_date:
            steps.append(
                f"Exam ends at {ex.end_time} (<= {config.morning_exam_end_cutoff} cutoff), allowing same-day upload start on {ex.exam_date.isoformat()}."
            )
        elif pre_skipped:
            skip_txt = "; ".join(f"{s['date']} ({s['reason']})" for s in pre_skipped)
            steps.append(
                f"Exam on {ex.exam_date.isoformat()} ({ex.start_time}-{ex.end_time}); skipped non-working day(s) {skip_txt}, earliest eligible start {pw.earliest_eligible_start.isoformat()}."
            )
        else:
            steps.append(
                f"Exam on {ex.exam_date.isoformat()} ({ex.start_time}-{ex.end_time}); upload window opens next working day {pw.earliest_eligible_start.isoformat()}."
            )

        # Step 2: Window duration & compression
        if pw.compressed_from is not None:
            steps.append(
                f"Window compressed from {pw.compressed_from} to {pw.allocated_days} working day(s) (respecting min allowed {ex.min_allowed_days}) to help meet preferred deadline {config.preferred_deadline.isoformat()}."
            )
        else:
            steps.append(
                f"Allocated {pw.allocated_days} working day(s) (within max allowed limit of {ex.max_allowed_days} day(s))."
            )

        # Step 3: Holidays/weekends skipped inside the window
        if pw.skipped_dates:
            h_days = [f"{s['date']} ({s['reason']})" for s in pw.skipped_dates if s["type"] == "holiday"]
            w_days = [f"{s['date']} ({s['reason']})" for s in pw.skipped_dates if s["type"] == "weekend"]
            parts = []
            if h_days:
                parts.append(f"holiday(s): {', '.join(h_days)}")
            if w_days:
                parts.append(f"weekly off(s): {', '.join(w_days)}")
            steps.append(f"Extended across non-working date(s) — {'; '.join(parts)}.")

        # Step 4: Delay / separation reason
        if pw.blocked_by:
            # Deduplicate blocking exams summary
            uniq_exams: List[str] = []
            reason_codes = set()
            max_attempted = 0
            for b in pw.blocked_by:
                reason_codes.add(str(b["reason_code"]))
                max_attempted = max(max_attempted, int(b["combined_students"]))
                for lbl in b["blocking_exams"]:
                    if lbl not in uniq_exams:
                        uniq_exams.append(lbl)
            first_b = pw.blocked_by[0]["date"]
            last_b = pw.blocked_by[-1]["date"]
            span = first_b if first_b == last_b else f"{first_b} to {last_b}"
            if "DIFF_SUBJECT_SEPARATION" in reason_codes and len(reason_codes) == 1:
                steps.append(
                    f"Separated from {', '.join(uniq_exams)} on {span} to start {pw.start_date.isoformat()}: {teacher_name} handles different subjects and cross-subject overlap is disabled."
                )
            else:
                steps.append(
                    f"Allocated separate window starting {pw.start_date.isoformat()} (blocked {span}): overlapping with {', '.join(uniq_exams)} would reach {max_attempted} students (threshold: {config.max_overlap_students})."
                )

        # Step 5: Symmetric overlap detection
        peer_overlaps: Dict[int, Dict[str, object]] = {}
        for d in pw.working_days:
            active_here = teacher_day_map.get((ex.teacher_id, d), [])
            total_here = sum(w.exam.student_count for w in active_here)
            for other in active_here:
                if other.exam.id == ex.id:
                    continue
                entry = peer_overlaps.get(other.exam.id)
                if entry is None:
                    entry = {
                        "exam_id": other.exam.id,
                        "label": other.exam.label,
                        "class_section": other.exam.class_section,
                        "subject": other.exam.subject,
                        "student_count": other.exam.student_count,
                        "same_subject": other.exam.subject_key == ex.subject_key,
                        "overlap_dates": [],
                        "peak_combined_students": total_here,
                    }
                    peer_overlaps[other.exam.id] = entry
                entry["overlap_dates"].append(d.isoformat())
                entry["peak_combined_students"] = max(int(entry["peak_combined_students"]), total_here)

        pw.overlapped_with = list(peer_overlaps.values())
        for ov in pw.overlapped_with:
            od = ov["overlap_dates"]
            span = od[0] if len(od) == 1 else f"{od[0]} to {od[-1]}"
            rel = "same subject" if ov["same_subject"] else "cross-subject"
            steps.append(
                f"Overlapped ({rel}) with {ov['label']} ({ov['student_count']} students) on {span} ({len(od)} working day(s)): peak combined load {ov['peak_combined_students']} <= threshold {config.max_overlap_students}."
            )

        # Step 6: Deadline status
        if pw.within_deadline:
            steps.append(
                f"Meets preferred deadline {config.preferred_deadline.isoformat()} (effective last working day {eff_deadline.isoformat()}) with {pw.working_days_buffer} working day(s) of buffer."
            )
        else:
            steps.append(
                f"CONFLICT: Ends {pw.end_date.isoformat()}, exceeding preferred deadline {config.preferred_deadline.isoformat()} by {pw.days_past_deadline} calendar day(s) ({abs(pw.working_days_buffer)} working day(s))."
            )

        pw.explanation_steps = steps

        # Concise summary one-liner
        pw.explanation_steps = [
    f"Exam {ex.exam_date.isoformat()}; {pw.allocated_days} working day(s) allotted."
]


def _score_solution(
    placed: List[PlacedWindow],
    late_count: int,
    max_end: date,
    total_overrun: int,
) -> Tuple:
    # Lower tuple is better
    total_allocated = sum(w.allocated_days for w in placed)
    overlap_pairs = sum(len(w.overlapped_with) for w in placed)
    return (
        late_count,
        total_overrun,
        max_end.toordinal(),
        -total_allocated,
        -overlap_pairs,
    )


def _best_strategy_run(
    exams: List[ExamTask],
    durations: Dict[int, int],
    teachers_by_id: Dict[int, Teacher],
    calendar: SchoolCalendar,
    config: SchedulerConfig,
) -> Tuple[List[PlacedWindow], int, date, int, str]:
    if config.strategy != "auto_best":
        strategies = [config.strategy]
    else:
        strategies = [
            "least_slack_first",
            "earliest_exam_first",
            "largest_load_first",
            "teacher_subject_grouped",
        ]

    best_tuple = None
    best_result = None
    best_name = strategies[0]
    for st in strategies:
        placed, late_count, max_end, total_overrun = _place_all(
            exams, durations, teachers_by_id, calendar, config, st
        )
        score = _score_solution(placed, late_count, max_end, total_overrun)
        if best_tuple is None or score < best_tuple:
            best_tuple = score
            best_result = (placed, late_count, max_end, total_overrun)
            best_name = st

    assert best_result is not None
    return (*best_result, best_name)


def _try_targeted_compression(
    exams: List[ExamTask],
    teachers_by_id: Dict[int, Teacher],
    calendar: SchoolCalendar,
    config: SchedulerConfig,
) -> Optional[Tuple[List[PlacedWindow], str, Dict[int, int]]]:
    """Iteratively shorten durations down to effective_min_days to achieve preferred deadline."""
    min_map = {ex.id: _effective_min_days(ex, teachers_by_id[ex.teacher_id], config) for ex in exams}
    cur_dur = {ex.id: ex.max_allowed_days for ex in exams}

    if all(cur_dur[ex.id] == min_map[ex.id] for ex in exams):
        return None

    # First check upper bound: can full compression even meet the deadline?
    min_placed, min_late, _, _, _ = _best_strategy_run(exams, min_map, teachers_by_id, calendar, config)
    if min_late > 0:
        return None

    # Targeted greedy compression: preserve teacher comfort wherever possible
    for _ in range(sum(cur_dur[ex.id] - min_map[ex.id] for ex in exams) + 2):
        placed, late_count, _, _, strat = _best_strategy_run(exams, cur_dur, teachers_by_id, calendar, config)
        if late_count == 0:
            return placed, strat, cur_dur

        late_teachers = {w.exam.teacher_id for w in placed if not w.within_deadline}
        candidates = [
            ex for ex in exams
            if ex.teacher_id in late_teachers and cur_dur[ex.id] > min_map[ex.id]
        ]
        if not candidates:
            candidates = [ex for ex in exams if cur_dur[ex.id] > min_map[ex.id]]
        if not candidates:
            break

        # Evaluate reducing each candidate by 1 day, choose best improvement
        best_choice = None
        best_score = None
        for ex in candidates:
            trial = dict(cur_dur)
            trial[ex.id] -= 1
            tp, tl, tme, tov, _ = _best_strategy_run(exams, trial, teachers_by_id, calendar, config)
            # Prefer fewer late exams, lower overrun, earlier finish, then larger student buffer remaining
            sc = _score_solution(tp, tl, tme, tov)
            if best_score is None or sc < best_score:
                best_score = sc
                best_choice = ex.id

        if best_choice is None:
            break
        cur_dur[best_choice] -= 1

    # Fallback: return full minimum feasible run
    placed, late_count, _, _, strat = _best_strategy_run(exams, min_map, teachers_by_id, calendar, config)
    if late_count == 0:
        return placed, strat, min_map
    return None


def _build_teacher_workload_summary(
    placed: List[PlacedWindow],
    teachers_by_id: Dict[int, Teacher],
    config: SchedulerConfig,
) -> List[Dict[str, object]]:
    by_teacher: Dict[int, List[PlacedWindow]] = defaultdict(list)
    for pw in placed:
        by_teacher[pw.exam.teacher_id].append(pw)

    summaries = []
    for tid, teacher in sorted(teachers_by_id.items(), key=lambda kv: kv[1].name):
        items = sorted(by_teacher.get(tid, []), key=lambda w: (w.start_date, w.exam.class_section, w.exam.subject))
        daily_load: Dict[str, int] = defaultdict(int)
        daily_exams: Dict[str, List[str]] = defaultdict(list)
        subjects = set()
        total_students = 0
        overlap_count = 0
        for w in items:
            subjects.add(w.exam.subject)
            total_students += w.exam.student_count
            if w.overlapped_with:
                overlap_count += 1
            for d in w.working_days:
                iso = d.isoformat()
                daily_load[iso] += w.exam.student_count
                daily_exams[iso].append(w.exam.label)

        peak_load = max(daily_load.values(), default=0)
        peak_date = next((dt for dt, ld in daily_load.items() if ld == peak_load), None)
        summaries.append({
            "teacher_id": tid,
            "teacher_name": teacher.name,
            "employee_code": teacher.employee_code,
            "department": teacher.department,
            "daily_capacity": teacher.daily_capacity or config.default_daily_capacity,
            "assigned_count": len(items),
            "subjects": sorted(subjects),
            "total_students": total_students,
            "overlapped_assignments": overlap_count,
            "peak_daily_students": peak_load,
            "peak_date": peak_date,
            "threshold_utilization_pct": round((peak_load / config.max_overlap_students) * 100, 1) if config.max_overlap_students > 0 else 0,
            "late_count": sum(1 for w in items if not w.within_deadline),
            "daily_load": {dt: {"students": daily_load[dt], "exams": daily_exams[dt]} for dt in sorted(daily_load)},
            "assignments": [_serialize_window(w, teachers_by_id) for w in items],
        })
    return summaries


def _serialize_window(w: PlacedWindow, teachers_by_id: Dict[int, Teacher]) -> Dict[str, object]:
    return {
        "exam_id": w.exam.id,
        "class_section": w.exam.class_section,
        "subject": w.exam.subject,
        "label": w.exam.label,
        "exam_date": w.exam.exam_date.isoformat(),
        "start_time": w.exam.start_time,
        "end_time": w.exam.end_time,
        "teacher_id": w.exam.teacher_id,
        "teacher_name": teachers_by_id[w.exam.teacher_id].name,
        "student_count": w.exam.student_count,
        "max_allowed_days": w.exam.max_allowed_days,
        "min_allowed_days": w.exam.min_allowed_days,
        "earliest_eligible_start": w.earliest_eligible_start.isoformat(),
        "start_date": w.start_date.isoformat(),
        "end_date": w.end_date.isoformat(),
        "working_days": [d.isoformat() for d in w.working_days],
        "allocated_days": w.allocated_days,
        "skipped_dates": w.skipped_dates,
        "compressed_from": w.compressed_from,
        "overlapped_with": w.overlapped_with,
        "blocked_by": w.blocked_by,
        "within_deadline": w.within_deadline,
        "days_past_deadline": w.days_past_deadline,
        "working_days_buffer": w.working_days_buffer,
        "summary_reason": w.summary_reason,
        "explanation_steps": w.explanation_steps,
    }


def _generate_recommendations(
    exams: List[ExamTask],
    holidays: List[Holiday],
    teachers_by_id: Dict[int, Teacher],
    config: SchedulerConfig,
    placed_full: List[PlacedWindow],
    full_max_end: date,
    compressed_max_end: Optional[date],
) -> List[Dict[str, object]]:
    recs: List[Dict[str, object]] = []
    calendar = SchoolCalendar(holidays, config.non_working_weekdays)

    # 1. Extend deadline to exact feasible completion date
    recs.append({
        "type": "EXTEND_DEADLINE",
        "title": f"Extend Preferred Deadline to {full_max_end.isoformat()}",
        "detail": (
            f"All subjects can keep their full max_allowed_days without modifying holidays or teacher limits "
            f"if the preferred deadline moves to {full_max_end.isoformat()}."
        ),
        "action_label": f"Set Deadline → {full_max_end.isoformat()}",
        "patch": {"preferred_deadline": full_max_end.isoformat()},
    })
    if compressed_max_end and compressed_max_end < full_max_end:
        recs.append({
            "type": "EXTEND_DEADLINE_COMPRESSED",
            "title": f"Or Extend Deadline to {compressed_max_end.isoformat()} (with Compression)",
            "detail": (
                f"With deadline compression enabled down to min_allowed_days, completion reaches {compressed_max_end.isoformat()}."
            ),
            "action_label": f"Set Deadline → {compressed_max_end.isoformat()}",
            "patch": {"preferred_deadline": compressed_max_end.isoformat(), "enable_deadline_compression": True},
        })

    # 2. Check if increasing student overlap threshold fixes deadline
    # Gather unique candidate sums per (teacher, subject)
    groups: Dict[Tuple[int, str], List[ExamTask]] = defaultdict(list)
    for ex in exams:
        groups[(ex.teacher_id, ex.subject_key)].append(ex)

    candidate_thresholds = sorted({
        sum(e.student_count for e in g)
        for g in groups.values()
        if sum(e.student_count for e in g) > config.max_overlap_students
    })
    # Also test pairwise sums above threshold
    for g in groups.values():
        for i in range(len(g)):
            for j in range(i + 1, len(g)):
                s = g[i].student_count + g[j].student_count
                if s > config.max_overlap_students:
                    candidate_thresholds.append(s)
    candidate_thresholds = sorted(set(candidate_thresholds))

    base_late = sum(1 for w in placed_full if not w.within_deadline)
    for th in candidate_thresholds:
        trial_cfg = SchedulerConfig(**{**config.__dict__, "max_overlap_students": th})
        dur = {ex.id: ex.max_allowed_days for ex in exams}
        _, late_cnt, max_e, _, _ = _best_strategy_run(exams, dur, teachers_by_id, calendar, trial_cfg)
        if late_cnt == 0:
            recs.append({
                "type": "INCREASE_THRESHOLD",
                "title": f"Raise Overlap Student Threshold to {th}",
                "detail": (
                    f"Allowing same-teacher, same-subject overlap up to {th} students "
                    f"(currently {config.max_overlap_students}) finishes all uploads by {max_e.isoformat()}, meeting the preferred deadline."
                ),
                "action_label": f"Set Threshold → {th}",
                "patch": {"max_overlap_students": th},
            })
            break
        elif late_cnt < base_late or max_e < full_max_end:
            recs.append({
                "type": "INCREASE_THRESHOLD_PARTIAL",
                "title": f"Raise Threshold to {th} (Partial Relief)",
                "detail": (
                    f"Raising overlap threshold from {config.max_overlap_students} to {th} cuts completion from "
                    f"{full_max_end.isoformat()} to {max_e.isoformat()} ({late_cnt} subject(s) still past deadline)."
                ),
                "action_label": f"Set Threshold → {th}",
                "patch": {"max_overlap_students": th},
            })
            break

    # 3. Check if allowing Saturday working day (if Saturday=5 is currently off) helps
    if 5 in config.non_working_weekdays:
        nw = [d for d in config.non_working_weekdays if d != 5]
        sat_cal = SchoolCalendar(holidays, nw)
        dur = {ex.id: ex.max_allowed_days for ex in exams}
        _, late_sat, end_sat, _, _ = _best_strategy_run(exams, dur, teachers_by_id, sat_cal, config)
        if late_sat == 0 or end_sat < full_max_end:
            recs.append({
                "type": "ENABLE_SATURDAY",
                "title": "Treat Saturdays as Working Days",
                "detail": (
                    f"Opening Saturdays finishes all uploads by {end_sat.isoformat()}"
                    + (" (meets preferred deadline)." if late_sat == 0 else f" ({late_sat} subject(s) still past deadline).")
                ),
                "action_label": "Enable Saturdays",
                "patch": {"non_working_weekdays": nw},
            })

    # 4. Check waiving a single holiday inside the crunch range
    min_exam_date = min(ex.exam_date for ex in exams)
    crunch_holidays = [h for h in holidays if min_exam_date < h.holiday_date <= config.preferred_deadline]
    for h in crunch_holidays:
        rem = [x for x in holidays if x.holiday_date != h.holiday_date or x.name != h.name]
        h_cal = SchoolCalendar(rem, config.non_working_weekdays)
        dur = {ex.id: ex.max_allowed_days for ex in exams}
        _, late_h, end_h, _, _ = _best_strategy_run(exams, dur, teachers_by_id, h_cal, config)
        if late_h == 0 or end_h < full_max_end:
            recs.append({
                "type": "WAIVE_HOLIDAY",
                "title": f"Make {h.holiday_date.isoformat()} ({h.name}) a Working Upload Day",
                "detail": (
                    f"Allowing online portal uploads on {h.name} brings completion from {full_max_end.isoformat()} to {end_h.isoformat()}"
                    + (" — achieving the preferred deadline!" if late_h == 0 else ".")
                ),
                "action_label": None,
                "patch": None,
            })

    # 5. Reassign a specific section of a bottleneck teacher
    late_by_teacher: Dict[int, List[PlacedWindow]] = defaultdict(list)
    for w in placed_full:
        if not w.within_deadline:
            late_by_teacher[w.exam.teacher_id].append(w)
    for tid, llist in late_by_teacher.items():
        if len(llist) >= 1:
            tname = teachers_by_id[tid].name
            section_list = ", ".join(w.exam.label for w in llist[:2])
            if any(w.blocked_by for w in llist):
                recs.append({
                    "type": "REASSIGN_SECTION",
                    "title": f"Reassign {section_list} from {tname}",
                    "detail": (
                        f"{tname} is serialized by the {config.max_overlap_students}-student overlap limit. "
                        f"Delegating {section_list} to an alternate examiner enables parallel uploading."
                    ),
                    "action_label": None,
                    "patch": None,
                })

    return recs


def generate_schedule(
    exams: Sequence[ExamTask],
    holidays: Sequence[Holiday],
    teachers: Sequence[Teacher],
    config: SchedulerConfig,
) -> Dict[str, object]:
    """Generate marks-upload windows and complete conflict/explanation report."""
    teachers_by_id = {t.id: t for t in teachers}
    calendar = SchoolCalendar(holidays, config.non_working_weekdays)
    conflicts: List[Dict[str, object]] = []
    warnings: List[Dict[str, object]] = []

    # Guard: No working weekdays at all
    if not calendar.has_any_working_weekday():
        return {
            "status": "CONFIG_CONFLICT",
            "deadline_achievable": False,
            "is_valid_within_deadline": False,
            "strategy_used": None,
            "preferred_deadline": config.preferred_deadline.isoformat(),
            "effective_deadline_working_day": None,
            "projected_completion_date": None,
            "summary": {
                "total_exams": len(exams),
                "scheduled_within_deadline": 0,
                "late_or_conflicting": len(exams),
                "compressed_count": 0,
                "overlapping_assignments": 0,
                "separated_assignments": 0,
                "holidays_in_range": len(holidays),
            },
            "conflicts": [{
                "severity": "CRITICAL",
                "type": "NO_WORKING_DAYS",
                "exam_id": None,
                "title": "All 7 days of the week are marked non-working",
                "detail": "Enable at least one working weekday in Scheduler Settings before generating a schedule.",
            }],
            "warnings": [],
            "recommendations": [],
            "assignments": [],
            "class_section_view": {},
            "teacher_view": [],
            "timeline_dates": [],
            "config": _serialize_config(config),
            "holidays": [{"date": h.holiday_date.isoformat(), "name": h.name, "kind": h.kind} for h in sorted(holidays, key=lambda x: x.holiday_date)],
        }

    # Guard: Empty exam list
    if not exams:
        eff_dl = calendar.last_working_day_on_or_before(config.preferred_deadline)
        return {
            "status": "FEASIBLE",
            "deadline_achievable": True,
            "is_valid_within_deadline": True,
            "strategy_used": config.strategy,
            "preferred_deadline": config.preferred_deadline.isoformat(),
            "effective_deadline_working_day": eff_dl.isoformat() if eff_dl else None,
            "projected_completion_date": None,
            "summary": {
                "total_exams": 0,
                "scheduled_within_deadline": 0,
                "late_or_conflicting": 0,
                "compressed_count": 0,
                "overlapping_assignments": 0,
                "separated_assignments": 0,
                "holidays_in_range": 0,
            },
            "conflicts": [],
            "warnings": [{"severity": "INFO", "title": "No exams configured", "detail": "Add exam entries to generate marks-upload windows."}],
            "recommendations": [],
            "assignments": [],
            "class_section_view": {},
            "teacher_view": [],
            "timeline_dates": [],
            "config": _serialize_config(config),
            "holidays": [{"date": h.holiday_date.isoformat(), "name": h.name, "kind": h.kind} for h in sorted(holidays, key=lambda x: x.holiday_date)],
        }

    # Pre-validation checks (configuration conflicts)
    exams_list = list(exams)
    fatal_config = False
    for ex in exams_list:
        if ex.teacher_id not in teachers_by_id:
            fatal_config = True
            conflicts.append({
                "severity": "CRITICAL",
                "type": "MISSING_TEACHER",
                "exam_id": ex.id,
                "label": ex.label,
                "title": f"Teacher ID {ex.teacher_id} not found for {ex.label}",
                "detail": "Assign a valid teacher to this exam entry.",
            })
        elif ex.student_count > config.max_overlap_students:
            fatal_config = True
            conflicts.append({
                "severity": "CRITICAL",
                "type": "SINGLE_EXAM_EXCEEDS_THRESHOLD",
                "exam_id": ex.id,
                "label": ex.label,
                "title": f"Single section exceeds threshold ({ex.student_count} > {config.max_overlap_students})",
                "detail": (
                    f"{ex.label} has {ex.student_count} students on its own, which exceeds the configured "
                    f"maximum overlap workload threshold of {config.max_overlap_students}. "
                    f"Increase the threshold to at least {ex.student_count} or split the section across examiners."
                ),
            })

    if fatal_config:
        return {
            "status": "CONFIG_CONFLICT",
            "deadline_achievable": False,
            "is_valid_within_deadline": False,
            "strategy_used": None,
            "preferred_deadline": config.preferred_deadline.isoformat(),
            "effective_deadline_working_day": (calendar.last_working_day_on_or_before(config.preferred_deadline) or config.preferred_deadline).isoformat(),
            "projected_completion_date": None,
            "summary": {
                "total_exams": len(exams_list),
                "scheduled_within_deadline": 0,
                "late_or_conflicting": len(conflicts),
                "compressed_count": 0,
                "overlapping_assignments": 0,
                "separated_assignments": 0,
                "holidays_in_range": len(holidays),
            },
            "conflicts": conflicts,
            "warnings": warnings,
            "recommendations": [],
            "assignments": [],
            "class_section_view": {},
            "teacher_view": [],
            "timeline_dates": [],
            "config": _serialize_config(config),
            "holidays": [{"date": h.holiday_date.isoformat(), "name": h.name, "kind": h.kind} for h in sorted(holidays, key=lambda x: x.holiday_date)],
        }

    # Warn if preferred_deadline itself falls on holiday/non-working day
    eff_deadline = calendar.last_working_day_on_or_before(config.preferred_deadline)
    if not calendar.is_working_day(config.preferred_deadline):
        reason = calendar.non_working_reason(config.preferred_deadline)
        warnings.append({
            "severity": "WARNING",
            "title": f"Preferred deadline ({config.preferred_deadline.isoformat()}) is non-working",
            "detail": (
                f"{reason}. The effective last working day for uploads is "
                f"{eff_deadline.isoformat() if eff_deadline else 'none'}."
            ),
        })

    # Stage 1: Full max_allowed_days attempt
    full_durations = {ex.id: ex.max_allowed_days for ex in exams_list}
    placed_full, late_full, max_end_full, _, strat_full = _best_strategy_run(
        exams_list, full_durations, teachers_by_id, calendar, config
    )

    final_placed = placed_full
    final_status = "FEASIBLE"
    strategy_used = strat_full
    compressed_max_end: Optional[date] = None

    if late_full > 0:
        # Check minimum-duration projection for conflict analysis & recommendations
        min_durations = {ex.id: _effective_min_days(ex, teachers_by_id[ex.teacher_id], config) for ex in exams_list}
        min_placed, min_late, min_max_end, _, min_strat = _best_strategy_run(
            exams_list, min_durations, teachers_by_id, calendar, config
        )
        compressed_max_end = min_max_end

        # Stage 2: Controlled targeted compression if enabled
        if config.enable_deadline_compression and min_late == 0:
            comp_res = _try_targeted_compression(exams_list, teachers_by_id, calendar, config)
            if comp_res is not None:
                final_placed, strategy_used, _ = comp_res
                final_status = "FEASIBLE_COMPRESSED"
                compressed_list = [w for w in final_placed if w.compressed_from is not None]
                warnings.append({
                    "severity": "INFO",
                    "title": f"Deadline met using controlled window compression ({len(compressed_list)} subject(s))",
                    "detail": (
                        "Full max_allowed_days exceeded the preferred deadline "
                        f"(projected {max_end_full.isoformat()}). Shortened flexible window(s) down to "
                        "min_allowed_days to complete all uploads by "
                        f"{max(w.end_date for w in final_placed).isoformat()}."
                    ),
                })
        else:
            # Stage 3: Deadline genuinely unachievable — refuse to pass it off as valid!
            final_status = "DEADLINE_UNACHIEVABLE"
            final_placed = min_placed if (config.enable_deadline_compression and min_max_end < max_end_full) else placed_full
            strategy_used = min_strat if final_placed is min_placed else strat_full

    # Build conflicts list for any exam exceeding preferred deadline
    for w in sorted(final_placed, key=lambda x: (x.end_date, x.exam.class_section)):
        if not w.within_deadline:
            est = w.earliest_eligible_start
            avail_days = len(calendar.working_days_between(est, eff_deadline)) if eff_deadline and est <= eff_deadline else 0
            if est > config.preferred_deadline or (eff_deadline and est > eff_deadline):
                ctype = "EXAM_ON_OR_AFTER_DEADLINE"
                detail = (
                    f"{w.exam.label} exam is on {w.exam.exam_date.isoformat()}; earliest working upload day "
                    f"({est.isoformat()}) falls after effective deadline "
                    f"{eff_deadline.isoformat() if eff_deadline else config.preferred_deadline.isoformat()}."
                )
            elif w.blocked_by:
                reason_codes = {str(b["reason_code"]) for b in w.blocked_by}
                first_b_list = w.blocked_by[0]["blocking_exams"]
                max_c = max(int(b["combined_students"]) for b in w.blocked_by)
                tname = teachers_by_id[w.exam.teacher_id].name
                if reason_codes == {"DIFF_SUBJECT_SEPARATION"}:
                    ctype = "CROSS_SUBJECT_DEADLINE_CONFLICT"
                    reason_msg = (
                        f"different subject(s) {', '.join(first_b_list)} are already assigned to {tname} "
                        f"and cross-subject overlap is disabled"
                    )
                else:
                    ctype = "THRESHOLD_DEADLINE_CONFLICT"
                    reason_msg = (
                        f"overlapping with {', '.join(first_b_list)} reached {max_c} students "
                        f"(exceeds threshold {config.max_overlap_students})"
                    )
                detail = (
                    f"{w.exam.label} ({w.exam.student_count} students, {tname}) was delayed until "
                    f"{w.start_date.isoformat()} because {reason_msg}. "
                    f"Window finishes {w.end_date.isoformat()} (+{w.days_past_deadline} calendar day(s) past deadline)."
                )
            else:
                ctype = "INSUFFICIENT_WORKING_DAYS"
                detail = (
                    f"Only {avail_days} working day(s) exist between earliest start ({est.isoformat()}) "
                    f"and effective deadline ({eff_deadline.isoformat() if eff_deadline else config.preferred_deadline.isoformat()}), "
                    f"but {w.exam.label} requires {w.allocated_days} working day(s) (finishes {w.end_date.isoformat()})."
                )

            conflicts.append({
                "severity": "CRITICAL",
                "type": ctype,
                "exam_id": w.exam.id,
                "label": w.exam.label,
                "teacher_name": teachers_by_id[w.exam.teacher_id].name,
                "exam_date": w.exam.exam_date.isoformat(),
                "start_date": w.start_date.isoformat(),
                "end_date": w.end_date.isoformat(),
                "days_past_deadline": w.days_past_deadline,
                "working_days_over": abs(w.working_days_buffer),
                "title": f"{w.exam.label} misses preferred deadline by {w.days_past_deadline} day(s)",
                "detail": detail,
            })

    # Add informational note for every threshold-based separation so decisions are transparent
    for w in final_placed:
        if w.blocked_by and w.within_deadline:
            rc = {str(b["reason_code"]) for b in w.blocked_by}
            max_c = max(int(b["combined_students"]) for b in w.blocked_by)
            if rc == {"DIFF_SUBJECT_SEPARATION"}:
                w_detail = (
                    f"Delayed to {w.start_date.isoformat()} to avoid overlapping different subjects "
                    f"for the same teacher (cross-subject overlap is disabled)."
                )
            else:
                w_detail = (
                    f"Delayed to {w.start_date.isoformat()} because combined same-subject student load "
                    f"reached {max_c} (exceeds threshold {config.max_overlap_students})."
                )
            warnings.append({
                "severity": "INFO",
                "title": f"Separate window allocated for {w.exam.label}",
                "detail": w_detail,
            })

    # Recommendations only when deadline unachievable
    recommendations: List[Dict[str, object]] = []
    if final_status == "DEADLINE_UNACHIEVABLE":
        recommendations = _generate_recommendations(
            exams_list, list(holidays), teachers_by_id, config, placed_full, max_end_full, compressed_max_end
        )

    # Sort serialized assignments by class-section then exam date
    assignments_sorted = sorted(
        final_placed,
        key=lambda w: (w.exam.class_section, w.exam.exam_date, w.exam.start_time, w.exam.subject),
    )
    serialized_assignments = [_serialize_window(w, teachers_by_id) for w in assignments_sorted]

    # Build Class-Section View
    class_view: Dict[str, List[Dict[str, object]]] = defaultdict(list)
    for item in serialized_assignments:
        class_view[str(item["class_section"])].append(item)

    # Build Teacher View
    teacher_view = _build_teacher_workload_summary(final_placed, teachers_by_id, config)

    # Build timeline dates from earliest exam date to max(deadline, projected_end)
    min_d = min(ex.exam_date for ex in exams_list)
    proj_end = max(w.end_date for w in final_placed)
    max_d = max(config.preferred_deadline, proj_end)
    timeline_dates = []
    cur = min_d
    while cur <= max_d:
        reason = calendar.non_working_reason(cur)
        timeline_dates.append({
            "date": cur.isoformat(),
            "weekday": WEEKDAY_NAMES[cur.weekday()][:3],
            "day_num": cur.day,
            "month": cur.strftime("%b"),
            "is_working": reason is None,
            "is_holiday": cur in calendar.holiday_map,
            "is_weekend": cur.weekday() in calendar.non_working_weekdays,
            "reason": reason,
            "is_deadline": cur == config.preferred_deadline,
            "is_effective_deadline": eff_deadline is not None and cur == eff_deadline,
        })
        cur += timedelta(days=1)

    holidays_in_range = [
        h for h in holidays if min_d <= h.holiday_date <= max_d
    ]

    return {
        "status": final_status,
        "deadline_achievable": final_status in ("FEASIBLE", "FEASIBLE_COMPRESSED"),
        "is_valid_within_deadline": final_status in ("FEASIBLE", "FEASIBLE_COMPRESSED"),
        "strategy_used": strategy_used,
        "preferred_deadline": config.preferred_deadline.isoformat(),
        "effective_deadline_working_day": eff_deadline.isoformat() if eff_deadline else None,
        "projected_completion_date": proj_end.isoformat(),
        "full_duration_completion_date": max_end_full.isoformat(),
        "summary": {
            "total_exams": len(final_placed),
            "scheduled_within_deadline": sum(1 for w in final_placed if w.within_deadline),
            "late_or_conflicting": sum(1 for w in final_placed if not w.within_deadline),
            "compressed_count": sum(1 for w in final_placed if w.compressed_from is not None),
            "overlapping_assignments": sum(1 for w in final_placed if w.overlapped_with),
            "separated_assignments": sum(1 for w in final_placed if w.blocked_by),
            "holidays_in_range": len(holidays_in_range),
            "total_working_days_in_range": sum(1 for t in timeline_dates if t["is_working"] and parse_iso_date(t["date"]) <= config.preferred_deadline),
        },
        "conflicts": conflicts,
        "warnings": warnings,
        "recommendations": recommendations,
        "assignments": serialized_assignments,
        "class_section_view": dict(sorted(class_view.items())),
        "teacher_view": teacher_view,
        "timeline_dates": timeline_dates,
        "config": _serialize_config(config),
        "holidays": [
            {"date": h.holiday_date.isoformat(), "name": h.name, "kind": h.kind}
            for h in sorted(holidays, key=lambda x: x.holiday_date)
        ],
    }


def _serialize_config(config: SchedulerConfig) -> Dict[str, object]:
    return {
        "preferred_deadline": config.preferred_deadline.isoformat(),
        "max_overlap_students": config.max_overlap_students,
        "non_working_weekdays": list(config.non_working_weekdays),
        "allow_same_day_morning_exam": config.allow_same_day_morning_exam,
        "morning_exam_end_cutoff": config.morning_exam_end_cutoff,
        "allow_diff_subject_overlap": config.allow_diff_subject_overlap,
        "enforce_capacity_min_days": config.enforce_capacity_min_days,
        "default_daily_capacity": config.default_daily_capacity,
        "enable_deadline_compression": config.enable_deadline_compression,
        "strategy": config.strategy,
    }
