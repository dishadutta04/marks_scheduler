"""SQLite persistence layer for MyKawach Exam Marks Upload Window Scheduler."""

from __future__ import annotations

import csv
import io
import json
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import ValidationError

from app.models import ExamCreate, HolidayCreate, SchedulerConfigSchema, TeacherCreate
from app.seed_data import SCENARIOS

DB_PATH = Path(__file__).resolve().parent.parent / "scheduler.db"

CSV_TEMPLATES: Dict[str, str] = {
    "teachers": (
        "name,employee_code,department,daily_capacity\n"
        "Meera Joshi,T-201,Mathematics,40\n"
        "Arjun Mehta,T-202,Physics,35\n"
    ),
    "holidays": (
        "holiday_date,name,kind\n"
        "2027-01-14,Makar Sankranti,Festival\n"
        "2027-01-26,Republic Day,National\n"
    ),
    "exams": (
        "class_section,subject,exam_date,start_time,end_time,teacher_name,student_count,max_allowed_days,min_allowed_days\n"
        "10-A,Mathematics,2027-01-11,09:00,12:00,Priya Sharma,38,3,2\n"
        "10-B,Mathematics,2027-01-11,09:00,12:00,Priya Sharma,36,3,2\n"
        "10-C,Mathematics,2027-01-11,09:00,12:00,Priya Sharma,34,3,2\n"
    ),
}

ALLOWED_HOLIDAY_KINDS = {"National", "Festival", "School", "Exam Break"}


def _validate_iso_date(raw: str) -> str:
    s = (raw or "").strip()
    date.fromisoformat(s)
    return s


def _normalize_row_keys(row: Dict[str, Any]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for k, v in row.items():
        if k is None:
            continue
        nk = k.strip().lower().replace("-", "_").replace(" ", "_")
        out[nk] = ("" if v is None else str(v)).strip()
    return out


def get_conn(db_path: Path = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(db_path: Path = DB_PATH) -> None:
    with get_conn(db_path) as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS teachers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                employee_code TEXT NOT NULL DEFAULT '',
                department TEXT NOT NULL DEFAULT '',
                daily_capacity INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS holidays (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                holiday_date TEXT NOT NULL,
                name TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'School',
                UNIQUE(holiday_date, name)
            );

            CREATE TABLE IF NOT EXISTS exams (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                class_section TEXT NOT NULL,
                subject TEXT NOT NULL,
                exam_date TEXT NOT NULL,
                start_time TEXT NOT NULL DEFAULT '09:00',
                end_time TEXT NOT NULL DEFAULT '12:00',
                teacher_id INTEGER NOT NULL,
                student_count INTEGER NOT NULL,
                max_allowed_days INTEGER NOT NULL,
                min_allowed_days INTEGER NOT NULL DEFAULT 1,
                FOREIGN KEY (teacher_id) REFERENCES teachers(id) ON DELETE RESTRICT
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL
            );
        """)
        # Seed default scenario only on very first launch
        count = conn.execute("SELECT COUNT(*) FROM exams").fetchone()[0]
        cfg_exists = conn.execute("SELECT 1 FROM settings WHERE key = 'config'").fetchone()
        if count == 0 and not cfg_exists:
            load_scenario("balanced_term", db_path=db_path)


def load_scenario(scenario_key: str, db_path: Path = DB_PATH) -> Dict[str, Any]:
    if scenario_key not in SCENARIOS:
        raise KeyError(f"Unknown scenario: {scenario_key}")
    sc = SCENARIOS[scenario_key]
    with get_conn(db_path) as conn:
        conn.execute("DELETE FROM exams")
        conn.execute("DELETE FROM holidays")
        conn.execute("DELETE FROM teachers")
        conn.execute("DELETE FROM sqlite_sequence WHERE name IN ('exams', 'holidays', 'teachers')")

        for t in sc["teachers"]:
            conn.execute(
                "INSERT INTO teachers (id, name, employee_code, department, daily_capacity) VALUES (?, ?, ?, ?, ?)",
                (t["id"], t["name"], t.get("employee_code", ""), t.get("department", ""), t.get("daily_capacity", 0)),
            )
        for h in sc["holidays"]:
            conn.execute(
                "INSERT INTO holidays (holiday_date, name, kind) VALUES (?, ?, ?)",
                (h["holiday_date"], h["name"], h.get("kind", "School")),
            )
        for ex in sc["exams"]:
            conn.execute(
                """INSERT INTO exams
                   (class_section, subject, exam_date, start_time, end_time, teacher_id, student_count, max_allowed_days, min_allowed_days)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    ex["class_section"],
                    ex["subject"],
                    ex["exam_date"],
                    ex.get("start_time", "09:00"),
                    ex.get("end_time", "12:00"),
                    ex["teacher_id"],
                    ex["student_count"],
                    ex["max_allowed_days"],
                    ex.get("min_allowed_days", 1),
                ),
            )
        conn.execute(
            "INSERT OR REPLACE INTO settings (key, value_json) VALUES ('config', ?)",
            (json.dumps(sc["config"]),),
        )
        conn.execute(
            "INSERT OR REPLACE INTO settings (key, value_json) VALUES ('active_scenario', ?)",
            (json.dumps(scenario_key),),
        )
        conn.commit()
    return {"scenario_key": scenario_key, "title": sc["title"], "description": sc["description"]}


def clear_data(scope: str = "exams_only", db_path: Path = DB_PATH) -> Dict[str, Any]:
    with get_conn(db_path) as conn:
        exams_deleted = conn.execute("DELETE FROM exams").rowcount
        teachers_deleted = 0
        holidays_deleted = 0
        if scope == "all":
            holidays_deleted = conn.execute("DELETE FROM holidays").rowcount
            teachers_deleted = conn.execute("DELETE FROM teachers").rowcount
            conn.execute("DELETE FROM sqlite_sequence WHERE name IN ('exams', 'holidays', 'teachers')")
        else:
            conn.execute("DELETE FROM sqlite_sequence WHERE name = 'exams'")
        conn.execute(
            "INSERT OR REPLACE INTO settings (key, value_json) VALUES ('active_scenario', ?)",
            (json.dumps("custom"),),
        )
        conn.commit()
    return {
        "scope": scope,
        "exams_deleted": exams_deleted,
        "holidays_deleted": holidays_deleted,
        "teachers_deleted": teachers_deleted,
    }


def _mark_custom_scenario(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO settings (key, value_json) VALUES ('active_scenario', ?)",
        (json.dumps("custom"),),
    )


def get_active_scenario(db_path: Path = DB_PATH) -> str:
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT value_json FROM settings WHERE key = 'active_scenario'").fetchone()
        return json.loads(row["value_json"]) if row else "balanced_term"


def get_config(db_path: Path = DB_PATH) -> Dict[str, Any]:
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT value_json FROM settings WHERE key = 'config'").fetchone()
        if row:
            return json.loads(row["value_json"])
    return dict(SCENARIOS["balanced_term"]["config"])


def save_config(cfg: Dict[str, Any], db_path: Path = DB_PATH) -> Dict[str, Any]:
    with get_conn(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO settings (key, value_json) VALUES ('config', ?)",
            (json.dumps(cfg),),
        )
        conn.commit()
    return cfg


# --- Teachers CRUD ---
def list_teachers(db_path: Path = DB_PATH) -> List[Dict[str, Any]]:
    with get_conn(db_path) as conn:
        rows = conn.execute("SELECT * FROM teachers ORDER BY name ASC, id ASC").fetchall()
        return [dict(r) for r in rows]


def create_teacher(data: Dict[str, Any], db_path: Path = DB_PATH) -> Dict[str, Any]:
    with get_conn(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO teachers (name, employee_code, department, daily_capacity) VALUES (?, ?, ?, ?)",
            (data["name"], data.get("employee_code", ""), data.get("department", ""), data.get("daily_capacity", 0)),
        )
        _mark_custom_scenario(conn)
        conn.commit()
        row = conn.execute("SELECT * FROM teachers WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


def update_teacher(teacher_id: int, data: Dict[str, Any], db_path: Path = DB_PATH) -> Optional[Dict[str, Any]]:
    with get_conn(db_path) as conn:
        existing = conn.execute("SELECT id FROM teachers WHERE id = ?", (teacher_id,)).fetchone()
        if not existing:
            return None
        conn.execute(
            "UPDATE teachers SET name = ?, employee_code = ?, department = ?, daily_capacity = ? WHERE id = ?",
            (data["name"], data.get("employee_code", ""), data.get("department", ""), data.get("daily_capacity", 0), teacher_id),
        )
        _mark_custom_scenario(conn)
        conn.commit()
        row = conn.execute("SELECT * FROM teachers WHERE id = ?", (teacher_id,)).fetchone()
        return dict(row)


def delete_teacher(teacher_id: int, db_path: Path = DB_PATH) -> Dict[str, Any]:
    with get_conn(db_path) as conn:
        assigned = conn.execute(
            "SELECT class_section, subject FROM exams WHERE teacher_id = ?", (teacher_id,)
        ).fetchall()
        if assigned:
            labels = ", ".join(f"{r['class_section']} — {r['subject']}" for r in assigned)
            return {"deleted": False, "error": f"Teacher is assigned to exam(s): {labels}. Reassign or delete those exams first."}
        cur = conn.execute("DELETE FROM teachers WHERE id = ?", (teacher_id,))
        if cur.rowcount > 0:
            _mark_custom_scenario(conn)
        conn.commit()
        return {"deleted": cur.rowcount > 0, "error": None if cur.rowcount > 0 else "Teacher not found."}


# --- Holidays CRUD ---
def list_holidays(db_path: Path = DB_PATH) -> List[Dict[str, Any]]:
    with get_conn(db_path) as conn:
        rows = conn.execute("SELECT * FROM holidays ORDER BY holiday_date ASC, name ASC").fetchall()
        return [dict(r) for r in rows]


def create_holiday(data: Dict[str, Any], db_path: Path = DB_PATH) -> Dict[str, Any]:
    _validate_iso_date(data["holiday_date"])
    with get_conn(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO holidays (holiday_date, name, kind) VALUES (?, ?, ?)",
            (data["holiday_date"], data["name"], data.get("kind", "School")),
        )
        _mark_custom_scenario(conn)
        conn.commit()
        row = conn.execute("SELECT * FROM holidays WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


def update_holiday(holiday_id: int, data: Dict[str, Any], db_path: Path = DB_PATH) -> Optional[Dict[str, Any]]:
    _validate_iso_date(data["holiday_date"])
    with get_conn(db_path) as conn:
        existing = conn.execute("SELECT id FROM holidays WHERE id = ?", (holiday_id,)).fetchone()
        if not existing:
            return None
        conn.execute(
            "UPDATE holidays SET holiday_date = ?, name = ?, kind = ? WHERE id = ?",
            (data["holiday_date"], data["name"], data.get("kind", "School"), holiday_id),
        )
        _mark_custom_scenario(conn)
        conn.commit()
        row = conn.execute("SELECT * FROM holidays WHERE id = ?", (holiday_id,)).fetchone()
        return dict(row)


def delete_holiday(holiday_id: int, db_path: Path = DB_PATH) -> bool:
    with get_conn(db_path) as conn:
        cur = conn.execute("DELETE FROM holidays WHERE id = ?", (holiday_id,))
        if cur.rowcount > 0:
            _mark_custom_scenario(conn)
        conn.commit()
        return cur.rowcount > 0


# --- Exams CRUD ---
def list_exams(db_path: Path = DB_PATH) -> List[Dict[str, Any]]:
    with get_conn(db_path) as conn:
        rows = conn.execute("""
            SELECT e.*, t.name AS teacher_name
            FROM exams e
            LEFT JOIN teachers t ON t.id = e.teacher_id
            ORDER BY e.class_section ASC, e.exam_date ASC, e.start_time ASC, e.subject ASC
        """).fetchall()
        return [dict(r) for r in rows]


def create_exam(data: Dict[str, Any], db_path: Path = DB_PATH) -> Dict[str, Any]:
    _validate_iso_date(data["exam_date"])
    with get_conn(db_path) as conn:
        t = conn.execute("SELECT id, name FROM teachers WHERE id = ?", (data["teacher_id"],)).fetchone()
        if not t:
            raise ValueError(f"Teacher ID {data['teacher_id']} does not exist.")
        cur = conn.execute(
            """INSERT INTO exams
               (class_section, subject, exam_date, start_time, end_time, teacher_id, student_count, max_allowed_days, min_allowed_days)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                data["class_section"],
                data["subject"],
                data["exam_date"],
                data.get("start_time", "09:00"),
                data.get("end_time", "12:00"),
                data["teacher_id"],
                data["student_count"],
                data["max_allowed_days"],
                data.get("min_allowed_days", 1),
            ),
        )
        _mark_custom_scenario(conn)
        conn.commit()
        row = conn.execute(
            """SELECT e.*, t.name AS teacher_name FROM exams e
               LEFT JOIN teachers t ON t.id = e.teacher_id WHERE e.id = ?""",
            (cur.lastrowid,),
        ).fetchone()
        return dict(row)


def update_exam(exam_id: int, data: Dict[str, Any], db_path: Path = DB_PATH) -> Optional[Dict[str, Any]]:
    _validate_iso_date(data["exam_date"])
    with get_conn(db_path) as conn:
        existing = conn.execute("SELECT id FROM exams WHERE id = ?", (exam_id,)).fetchone()
        if not existing:
            return None
        t = conn.execute("SELECT id FROM teachers WHERE id = ?", (data["teacher_id"],)).fetchone()
        if not t:
            raise ValueError(f"Teacher ID {data['teacher_id']} does not exist.")
        conn.execute(
            """UPDATE exams
               SET class_section = ?, subject = ?, exam_date = ?, start_time = ?, end_time = ?,
                   teacher_id = ?, student_count = ?, max_allowed_days = ?, min_allowed_days = ?
               WHERE id = ?""",
            (
                data["class_section"],
                data["subject"],
                data["exam_date"],
                data.get("start_time", "09:00"),
                data.get("end_time", "12:00"),
                data["teacher_id"],
                data["student_count"],
                data["max_allowed_days"],
                data.get("min_allowed_days", 1),
                exam_id,
            ),
        )
        _mark_custom_scenario(conn)
        conn.commit()
        row = conn.execute(
            """SELECT e.*, t.name AS teacher_name FROM exams e
               LEFT JOIN teachers t ON t.id = e.teacher_id WHERE e.id = ?""",
            (exam_id,),
        ).fetchone()
        return dict(row)


def delete_exam(exam_id: int, db_path: Path = DB_PATH) -> bool:
    with get_conn(db_path) as conn:
        cur = conn.execute("DELETE FROM exams WHERE id = ?", (exam_id,))
        if cur.rowcount > 0:
            _mark_custom_scenario(conn)
        conn.commit()
        return cur.rowcount > 0


# --- Workspace Export / Import (JSON) ---
def export_workspace(db_path: Path = DB_PATH) -> Dict[str, Any]:
    return {
        "schema_version": 1,
        "config": get_config(db_path),
        "teachers": list_teachers(db_path),
        "holidays": list_holidays(db_path),
        "exams": list_exams(db_path),
    }


def import_workspace(payload: Dict[str, Any], db_path: Path = DB_PATH) -> Dict[str, Any]:
    cfg_raw = payload.get("config") or get_config(db_path)
    validated_cfg = SchedulerConfigSchema(**cfg_raw).model_dump()
    _validate_iso_date(validated_cfg["preferred_deadline"])

    raw_teachers = payload.get("teachers") or []
    raw_holidays = payload.get("holidays") or []
    raw_exams = payload.get("exams") or []

    parsed_teachers = []
    for idx, t in enumerate(raw_teachers, 1):
        vt = TeacherCreate(
            name=t.get("name", ""),
            employee_code=t.get("employee_code", ""),
            department=t.get("department", ""),
            daily_capacity=int(t.get("daily_capacity") or 0),
        ).model_dump()
        parsed_teachers.append((t.get("id"), vt))

    parsed_holidays = []
    for h in raw_holidays:
        kind = h.get("kind", "School")
        if kind not in ALLOWED_HOLIDAY_KINDS:
            kind = "School"
        vh = HolidayCreate(
            holiday_date=_validate_iso_date(h.get("holiday_date", "")),
            name=h.get("name", ""),
            kind=kind,
        ).model_dump()
        parsed_holidays.append(vh)

    with get_conn(db_path) as conn:
        conn.execute("DELETE FROM exams")
        conn.execute("DELETE FROM holidays")
        conn.execute("DELETE FROM teachers")
        conn.execute("DELETE FROM sqlite_sequence WHERE name IN ('exams', 'holidays', 'teachers')")

        id_map: Dict[Any, int] = {}
        name_map: Dict[str, int] = {}
        for old_id, vt in parsed_teachers:
            cur = conn.execute(
                "INSERT INTO teachers (name, employee_code, department, daily_capacity) VALUES (?, ?, ?, ?)",
                (vt["name"], vt["employee_code"], vt["department"], vt["daily_capacity"]),
            )
            new_id = int(cur.lastrowid)
            if old_id is not None:
                id_map[old_id] = new_id
                id_map[str(old_id)] = new_id
            name_map[vt["name"].strip().lower()] = new_id

        for vh in parsed_holidays:
            conn.execute(
                "INSERT OR IGNORE INTO holidays (holiday_date, name, kind) VALUES (?, ?, ?)",
                (vh["holiday_date"], vh["name"], vh["kind"]),
            )

        imported_exams = 0
        errors: List[str] = []
        for idx, ex in enumerate(raw_exams, 1):
            try:
                tid = None
                if ex.get("teacher_id") in id_map:
                    tid = id_map[ex["teacher_id"]]
                elif ex.get("teacher_name") and str(ex["teacher_name"]).strip().lower() in name_map:
                    tid = name_map[str(ex["teacher_name"]).strip().lower()]
                elif ex.get("teacher_name"):
                    tname = str(ex["teacher_name"]).strip()
                    cur = conn.execute(
                        "INSERT INTO teachers (name, employee_code, department, daily_capacity) VALUES (?, '', '', 0)",
                        (tname,),
                    )
                    tid = int(cur.lastrowid)
                    name_map[tname.lower()] = tid
                if tid is None:
                    raise ValueError("Missing valid teacher_id or teacher_name")
                vex = ExamCreate(
                    class_section=ex.get("class_section", ""),
                    subject=ex.get("subject", ""),
                    exam_date=_validate_iso_date(ex.get("exam_date", "")),
                    start_time=ex.get("start_time", "09:00"),
                    end_time=ex.get("end_time", "12:00"),
                    teacher_id=tid,
                    student_count=int(ex.get("student_count") or 0),
                    max_allowed_days=int(ex.get("max_allowed_days") or 0),
                    min_allowed_days=int(ex.get("min_allowed_days") or 1),
                ).model_dump()
                conn.execute(
                    """INSERT INTO exams
                       (class_section, subject, exam_date, start_time, end_time, teacher_id, student_count, max_allowed_days, min_allowed_days)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        vex["class_section"],
                        vex["subject"],
                        vex["exam_date"],
                        vex["start_time"],
                        vex["end_time"],
                        vex["teacher_id"],
                        vex["student_count"],
                        vex["max_allowed_days"],
                        vex["min_allowed_days"],
                    ),
                )
                imported_exams += 1
            except (ValidationError, ValueError, TypeError) as exc:
                errors.append(f"Exam #{idx}: {exc}")

        conn.execute(
            "INSERT OR REPLACE INTO settings (key, value_json) VALUES ('config', ?)",
            (json.dumps(validated_cfg),),
        )
        _mark_custom_scenario(conn)
        conn.commit()

    return {
        "teachers_imported": len(parsed_teachers),
        "holidays_imported": len(parsed_holidays),
        "exams_imported": imported_exams,
        "errors": errors,
    }


# --- Bulk CSV Import ---
def import_csv(
    kind: str,
    csv_text: str,
    mode: str = "append",
    auto_create_teachers: bool = True,
    db_path: Path = DB_PATH,
) -> Dict[str, Any]:
    if kind not in ("teachers", "holidays", "exams"):
        raise ValueError(f"Unsupported CSV import target: {kind}")

    # Strip UTF-8 BOM if present
    cleaned = csv_text.lstrip("\ufeff").strip()
    if not cleaned:
        raise ValueError("CSV input is empty.")

    reader = csv.DictReader(io.StringIO(cleaned))
    if not reader.fieldnames:
        raise ValueError("CSV must include a header row.")

    rows = [_normalize_row_keys(r) for r in reader]
    rows = [r for r in rows if any(v for v in r.values())]
    if not rows:
        raise ValueError("CSV contains headers only — no data rows found.")

    inserted = 0
    skipped = 0
    created_teachers = 0
    errors: List[str] = []

    with get_conn(db_path) as conn:
        if kind == "teachers":
            if mode == "replace":
                # Delete exams only when replacing teachers would violate FK
                assigned_cnt = conn.execute("SELECT COUNT(*) FROM exams").fetchone()[0]
                if assigned_cnt > 0:
                    raise ValueError(
                        "Cannot replace teachers while exam entries reference them. "
                        "Use 'Append' mode, or clear/replace exams first."
                    )
                conn.execute("DELETE FROM teachers")
                conn.execute("DELETE FROM sqlite_sequence WHERE name = 'teachers'")

            existing_names = {
                r["name"].strip().lower()
                for r in conn.execute("SELECT name FROM teachers").fetchall()
            }
            for i, row in enumerate(rows, start=2):
                try:
                    vt = TeacherCreate(
                        name=row.get("name") or row.get("teacher_name") or "",
                        employee_code=row.get("employee_code") or row.get("code") or "",
                        department=row.get("department") or "",
                        daily_capacity=int(row.get("daily_capacity") or 0),
                    ).model_dump()
                    if vt["name"].lower() in existing_names:
                        skipped += 1
                        continue
                    conn.execute(
                        "INSERT INTO teachers (name, employee_code, department, daily_capacity) VALUES (?, ?, ?, ?)",
                        (vt["name"], vt["employee_code"], vt["department"], vt["daily_capacity"]),
                    )
                    existing_names.add(vt["name"].lower())
                    inserted += 1
                except (ValidationError, ValueError, TypeError) as exc:
                    errors.append(f"Row {i}: {exc}")

        elif kind == "holidays":
            if mode == "replace":
                conn.execute("DELETE FROM holidays")
                conn.execute("DELETE FROM sqlite_sequence WHERE name = 'holidays'")

            for i, row in enumerate(rows, start=2):
                try:
                    raw_kind = row.get("kind") or row.get("type") or "School"
                    matched_kind = next(
                        (k for k in ALLOWED_HOLIDAY_KINDS if k.lower() == raw_kind.strip().lower()),
                        "School",
                    )
                    vh = HolidayCreate(
                        holiday_date=_validate_iso_date(row.get("holiday_date") or row.get("date") or ""),
                        name=row.get("name") or row.get("holiday_name") or "",
                        kind=matched_kind,
                    ).model_dump()
                    cur = conn.execute(
                        "INSERT OR IGNORE INTO holidays (holiday_date, name, kind) VALUES (?, ?, ?)",
                        (vh["holiday_date"], vh["name"], vh["kind"]),
                    )
                    if cur.rowcount > 0:
                        inserted += 1
                    else:
                        skipped += 1
                except (ValidationError, ValueError, TypeError) as exc:
                    errors.append(f"Row {i}: {exc}")

        elif kind == "exams":
            if mode == "replace":
                conn.execute("DELETE FROM exams")
                conn.execute("DELETE FROM sqlite_sequence WHERE name = 'exams'")

            teacher_by_name = {
                r["name"].strip().lower(): int(r["id"])
                for r in conn.execute("SELECT id, name FROM teachers").fetchall()
            }
            teacher_ids = set(teacher_by_name.values())

            for i, row in enumerate(rows, start=2):
                try:
                    tid: Optional[int] = None
                    raw_tid = row.get("teacher_id") or ""
                    raw_tname = row.get("teacher_name") or row.get("teacher") or ""

                    if raw_tid.isdigit() and int(raw_tid) in teacher_ids:
                        tid = int(raw_tid)
                    elif raw_tname:
                        key = raw_tname.strip().lower()
                        if key in teacher_by_name:
                            tid = teacher_by_name[key]
                        elif auto_create_teachers:
                            cur = conn.execute(
                                "INSERT INTO teachers (name, employee_code, department, daily_capacity) VALUES (?, '', '', 0)",
                                (raw_tname.strip(),),
                            )
                            tid = int(cur.lastrowid)
                            teacher_by_name[key] = tid
                            teacher_ids.add(tid)
                            created_teachers += 1
                    if tid is None:
                        raise ValueError(
                            f"Teacher not found ({raw_tname or raw_tid or 'empty'}). "
                            "Add the teacher first or enable auto-create."
                        )

                    vex = ExamCreate(
                        class_section=row.get("class_section") or row.get("class") or "",
                        subject=row.get("subject") or "",
                        exam_date=_validate_iso_date(row.get("exam_date") or row.get("date") or ""),
                        start_time=row.get("start_time") or "09:00",
                        end_time=row.get("end_time") or "12:00",
                        teacher_id=tid,
                        student_count=int(row.get("student_count") or row.get("students") or 0),
                        max_allowed_days=int(row.get("max_allowed_days") or row.get("max_days") or 0),
                        min_allowed_days=int(row.get("min_allowed_days") or row.get("min_days") or 1),
                    ).model_dump()

                    conn.execute(
                        """INSERT INTO exams
                           (class_section, subject, exam_date, start_time, end_time, teacher_id, student_count, max_allowed_days, min_allowed_days)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            vex["class_section"],
                            vex["subject"],
                            vex["exam_date"],
                            vex["start_time"],
                            vex["end_time"],
                            vex["teacher_id"],
                            vex["student_count"],
                            vex["max_allowed_days"],
                            vex["min_allowed_days"],
                        ),
                    )
                    inserted += 1
                except (ValidationError, ValueError, TypeError) as exc:
                    errors.append(f"Row {i}: {exc}")

        if inserted > 0 or mode == "replace":
            _mark_custom_scenario(conn)
        conn.commit()

    return {
        "kind": kind,
        "mode": mode,
        "inserted": inserted,
        "skipped": skipped,
        "created_teachers": created_teachers,
        "error_count": len(errors),
        "errors": errors,
    }
