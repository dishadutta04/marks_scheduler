"""FastAPI server for MyKawach Exam Marks Upload Window Scheduler."""

from __future__ import annotations

import csv
import io
import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app import database as db
from app.models import (
    ClearDataRequest,
    CsvImportRequest,
    ExamCreate,
    HolidayCreate,
    ScenarioLoadRequest,
    SchedulerConfigSchema,
    TeacherCreate,
    WorkspaceImportRequest,
)
from app.scheduler import (
    ExamTask,
    Holiday,
    SchedulerConfig,
    Teacher,
    generate_schedule,
    parse_iso_date,
)
from app.seed_data import SCENARIOS

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

app = FastAPI(
    title="MyKawach — Exam Marks Upload Window Scheduler",
    description="Automated marks-upload window scheduling prototype respecting school holidays, teacher workloads, overlapping thresholds, per-subject day limits, and preferred deadlines.",
    version="1.1.0",
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.on_event("startup")
def on_startup() -> None:
    db.init_db()


def _compute_current_schedule() -> Dict[str, Any]:
    raw_cfg = db.get_config()
    raw_teachers = db.list_teachers()
    raw_holidays = db.list_holidays()
    raw_exams = db.list_exams()

    config = SchedulerConfig(
        preferred_deadline=parse_iso_date(raw_cfg["preferred_deadline"]),
        max_overlap_students=int(raw_cfg["max_overlap_students"]),
        non_working_weekdays=list(raw_cfg.get("non_working_weekdays", [6])),
        allow_same_day_morning_exam=bool(raw_cfg.get("allow_same_day_morning_exam", False)),
        morning_exam_end_cutoff=str(raw_cfg.get("morning_exam_end_cutoff", "12:30")),
        allow_diff_subject_overlap=bool(raw_cfg.get("allow_diff_subject_overlap", False)),
        enforce_capacity_min_days=bool(raw_cfg.get("enforce_capacity_min_days", False)),
        default_daily_capacity=int(raw_cfg.get("default_daily_capacity", 40)),
        enable_deadline_compression=bool(raw_cfg.get("enable_deadline_compression", True)),
        strategy=str(raw_cfg.get("strategy", "auto_best")),
    )
    teachers = [
        Teacher(
            id=t["id"],
            name=t["name"],
            employee_code=t.get("employee_code", ""),
            department=t.get("department", ""),
            daily_capacity=int(t.get("daily_capacity", 0)),
        )
        for t in raw_teachers
    ]
    holidays = [
        Holiday(
            holiday_date=parse_iso_date(h["holiday_date"]),
            name=h["name"],
            kind=h.get("kind", "School"),
        )
        for h in raw_holidays
    ]
    exams = [
        ExamTask(
            id=e["id"],
            class_section=e["class_section"],
            subject=e["subject"],
            exam_date=parse_iso_date(e["exam_date"]),
            start_time=e["start_time"],
            end_time=e["end_time"],
            teacher_id=int(e["teacher_id"]),
            student_count=int(e["student_count"]),
            max_allowed_days=int(e["max_allowed_days"]),
            min_allowed_days=int(e.get("min_allowed_days", 1)),
        )
        for e in raw_exams
    ]
    return generate_schedule(exams=exams, holidays=holidays, teachers=teachers, config=config)


@app.get("/", include_in_schema=False)
def root() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/api/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


@app.get("/api/state")
def get_state() -> Dict[str, Any]:
    return {
        "active_scenario": db.get_active_scenario(),
        "scenarios": [
            {"key": k, "title": v["title"], "description": v["description"]}
            for k, v in SCENARIOS.items()
        ],
        "config": db.get_config(),
        "teachers": db.list_teachers(),
        "holidays": db.list_holidays(),
        "exams": db.list_exams(),
        "schedule": _compute_current_schedule(),
    }


@app.post("/api/scenarios/load")
def load_scenario_endpoint(payload: ScenarioLoadRequest) -> Dict[str, Any]:
    db.load_scenario(payload.scenario_key)
    return get_state()


@app.post("/api/data/clear")
def clear_data_endpoint(payload: ClearDataRequest) -> Dict[str, Any]:
    summary = db.clear_data(scope=payload.scope)
    state = get_state()
    state["clear_summary"] = summary
    return state


@app.get("/api/data/export-json")
def export_json_endpoint() -> JSONResponse:
    workspace = db.export_workspace()
    return JSONResponse(
        content=workspace,
        headers={"Content-Disposition": 'attachment; filename="mykawach_scheduler_workspace.json"'},
    )


@app.post("/api/data/import-json")
def import_json_endpoint(payload: WorkspaceImportRequest) -> Dict[str, Any]:
    try:
        report = db.import_workspace(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    state = get_state()
    state["import_report"] = report
    return state


@app.get("/api/import/template/{kind}")
def get_csv_template(kind: str) -> PlainTextResponse:
    if kind not in db.CSV_TEMPLATES:
        raise HTTPException(status_code=404, detail="Unknown template kind. Use teachers, holidays, or exams.")
    return PlainTextResponse(
        content=db.CSV_TEMPLATES[kind],
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{kind}_template.csv"'},
    )


@app.post("/api/import/csv/{kind}")
def import_csv_endpoint(kind: str, payload: CsvImportRequest) -> Dict[str, Any]:
    try:
        report = db.import_csv(
            kind=kind,
            csv_text=payload.csv_text,
            mode=payload.mode,
            auto_create_teachers=payload.auto_create_teachers,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    state = get_state()
    state["import_report"] = report
    return state


@app.get("/api/schedule")
def get_schedule() -> Dict[str, Any]:
    return _compute_current_schedule()


@app.post("/api/schedule/generate")
def regenerate_schedule() -> Dict[str, Any]:
    return _compute_current_schedule()


@app.get("/api/schedule/export-csv")
def export_schedule_csv() -> StreamingResponse:
    result = _compute_current_schedule()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Status",
        "Class-Section",
        "Subject",
        "Exam Date",
        "Exam Time",
        "Teacher",
        "Students",
        "Max Allowed Days",
        "Allocated Working Days",
        "Compressed From",
        "Upload Start Date",
        "Upload End Date",
        "Within Preferred Deadline",
        "Days Past Deadline",
        "Overlapped With",
        "Holidays Skipped",
        "Decision Summary",
    ])
    for a in result["assignments"]:
        overlaps = "; ".join(f"{o['label']} ({o['student_count']})" for o in a["overlapped_with"])
        hols = "; ".join(f"{s['date']} ({s['reason']})" for s in a["skipped_dates"] if s["type"] == "holiday")
        writer.writerow([
            result["status"],
            a["class_section"],
            a["subject"],
            a["exam_date"],
            f"{a['start_time']}-{a['end_time']}",
            a["teacher_name"],
            a["student_count"],
            a["max_allowed_days"],
            a["allocated_days"],
            a["compressed_from"] or "",
            a["start_date"],
            a["end_date"],
            "Yes" if a["within_deadline"] else "No",
            a["days_past_deadline"],
            overlaps,
            hols,
            a["summary_reason"],
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="mykawach_marks_upload_schedule.csv"'},
    )


@app.put("/api/config")
def update_config(payload: SchedulerConfigSchema) -> Dict[str, Any]:
    try:
        date_val = parse_iso_date(payload.preferred_deadline)
        _ = date_val
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid preferred_deadline date.")
    saved = db.save_config(payload.model_dump())
    return {"config": saved, "schedule": _compute_current_schedule()}


# --- Teachers ---
@app.get("/api/teachers")
def list_teachers() -> List[Dict[str, Any]]:
    return db.list_teachers()


@app.post("/api/teachers", status_code=201)
def create_teacher(payload: TeacherCreate) -> Dict[str, Any]:
    teacher = db.create_teacher(payload.model_dump())
    return {
        "teacher": teacher,
        "teachers": db.list_teachers(),
        "active_scenario": db.get_active_scenario(),
        "schedule": _compute_current_schedule(),
    }


@app.put("/api/teachers/{teacher_id}")
def update_teacher(teacher_id: int, payload: TeacherCreate) -> Dict[str, Any]:
    updated = db.update_teacher(teacher_id, payload.model_dump())
    if not updated:
        raise HTTPException(status_code=404, detail="Teacher not found.")
    return {
        "teacher": updated,
        "teachers": db.list_teachers(),
        "exams": db.list_exams(),
        "active_scenario": db.get_active_scenario(),
        "schedule": _compute_current_schedule(),
    }


@app.delete("/api/teachers/{teacher_id}")
def delete_teacher(teacher_id: int) -> Dict[str, Any]:
    res = db.delete_teacher(teacher_id)
    if not res["deleted"]:
        status = 409 if "assigned" in (res["error"] or "") else 404
        raise HTTPException(status_code=status, detail=res["error"])
    return {
        "deleted": True,
        "teachers": db.list_teachers(),
        "active_scenario": db.get_active_scenario(),
        "schedule": _compute_current_schedule(),
    }


# --- Holidays ---
@app.get("/api/holidays")
def list_holidays() -> List[Dict[str, Any]]:
    return db.list_holidays()


@app.post("/api/holidays", status_code=201)
def create_holiday(payload: HolidayCreate) -> Dict[str, Any]:
    try:
        holiday = db.create_holiday(payload.model_dump())
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="A holiday with this exact date and name already exists.")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "holiday": holiday,
        "holidays": db.list_holidays(),
        "active_scenario": db.get_active_scenario(),
        "schedule": _compute_current_schedule(),
    }


@app.put("/api/holidays/{holiday_id}")
def update_holiday(holiday_id: int, payload: HolidayCreate) -> Dict[str, Any]:
    try:
        holiday = db.update_holiday(holiday_id, payload.model_dump())
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="Another holiday already exists with that date and name.")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not holiday:
        raise HTTPException(status_code=404, detail="Holiday not found.")
    return {
        "holiday": holiday,
        "holidays": db.list_holidays(),
        "active_scenario": db.get_active_scenario(),
        "schedule": _compute_current_schedule(),
    }


@app.delete("/api/holidays/{holiday_id}")
def delete_holiday(holiday_id: int) -> Dict[str, Any]:
    if not db.delete_holiday(holiday_id):
        raise HTTPException(status_code=404, detail="Holiday not found.")
    return {
        "deleted": True,
        "holidays": db.list_holidays(),
        "active_scenario": db.get_active_scenario(),
        "schedule": _compute_current_schedule(),
    }


# --- Exams ---
@app.get("/api/exams")
def list_exams() -> List[Dict[str, Any]]:
    return db.list_exams()


@app.post("/api/exams", status_code=201)
def create_exam(payload: ExamCreate) -> Dict[str, Any]:
    try:
        exam = db.create_exam(payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "exam": exam,
        "exams": db.list_exams(),
        "active_scenario": db.get_active_scenario(),
        "schedule": _compute_current_schedule(),
    }


@app.put("/api/exams/{exam_id}")
def update_exam(exam_id: int, payload: ExamCreate) -> Dict[str, Any]:
    try:
        exam = db.update_exam(exam_id, payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not exam:
        raise HTTPException(status_code=404, detail="Exam not found.")
    return {
        "exam": exam,
        "exams": db.list_exams(),
        "active_scenario": db.get_active_scenario(),
        "schedule": _compute_current_schedule(),
    }


@app.delete("/api/exams/{exam_id}")
def delete_exam(exam_id: int) -> Dict[str, Any]:
    if not db.delete_exam(exam_id):
        raise HTTPException(status_code=404, detail="Exam not found.")
    return {
        "deleted": True,
        "exams": db.list_exams(),
        "active_scenario": db.get_active_scenario(),
        "schedule": _compute_current_schedule(),
    }
