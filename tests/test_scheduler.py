"""Comprehensive test suite for MyKawach Exam Marks Upload Window Scheduler.

Runs with standard library unittest OR pytest:
    python -m unittest discover -s tests -v
    pytest -v
"""

from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path

from app import database as db
from app.models import ExamCreate, SchedulerConfigSchema
from app.scheduler import (
    ExamTask,
    Holiday,
    SchedulerConfig,
    Teacher,
    generate_schedule,
    parse_iso_date,
)
from app.seed_data import SCENARIOS


def _run_seed_scenario(key: str) -> dict:
    sc = SCENARIOS[key]
    cfg = SchedulerConfig(
        preferred_deadline=parse_iso_date(sc["config"]["preferred_deadline"]),
        max_overlap_students=sc["config"]["max_overlap_students"],
        non_working_weekdays=sc["config"]["non_working_weekdays"],
        allow_same_day_morning_exam=sc["config"]["allow_same_day_morning_exam"],
        morning_exam_end_cutoff=sc["config"]["morning_exam_end_cutoff"],
        allow_diff_subject_overlap=sc["config"]["allow_diff_subject_overlap"],
        enforce_capacity_min_days=sc["config"]["enforce_capacity_min_days"],
        default_daily_capacity=sc["config"]["default_daily_capacity"],
        enable_deadline_compression=sc["config"]["enable_deadline_compression"],
        strategy=sc["config"]["strategy"],
    )
    teachers = [Teacher(**t) for t in sc["teachers"]]
    holidays = [
        Holiday(holiday_date=parse_iso_date(h["holiday_date"]), name=h["name"], kind=h["kind"])
        for h in sc["holidays"]
    ]
    exams = [
        ExamTask(
            id=i + 1,
            class_section=e["class_section"],
            subject=e["subject"],
            exam_date=parse_iso_date(e["exam_date"]),
            start_time=e["start_time"],
            end_time=e["end_time"],
            teacher_id=e["teacher_id"],
            student_count=e["student_count"],
            max_allowed_days=e["max_allowed_days"],
            min_allowed_days=e["min_allowed_days"],
        )
        for i, e in enumerate(sc["exams"])
    ]
    return generate_schedule(exams, holidays, teachers, cfg)


class TestSchedulerEngine(unittest.TestCase):
    def test_holidays_and_weekends_are_never_active_upload_days(self) -> None:
        holidays = [
            Holiday(date(2027, 1, 14), "Makar Sankranti", "Festival"),
            Holiday(date(2027, 1, 15), "School Day", "School"),
        ]
        teachers = [Teacher(1, "Priya Sharma")]
        exams = [
            ExamTask(1, "10-A", "Maths", date(2027, 1, 12), "09:00", "12:00", 1, 35, max_allowed_days=3),
        ]
        cfg = SchedulerConfig(preferred_deadline=date(2027, 1, 25), non_working_weekdays=[5, 6])
        res = generate_schedule(exams, holidays, teachers, cfg)
        a = res["assignments"][0]
        # Start Wed Jan 13; skip Thu Jan 14 (holiday), Fri Jan 15 (holiday), Sat Jan 16, Sun Jan 17; active Mon Jan 18, Tue Jan 19
        self.assertEqual(a["working_days"], ["2027-01-13", "2027-01-18", "2027-01-19"])
        self.assertNotIn("2027-01-14", a["working_days"])
        self.assertNotIn("2027-01-15", a["working_days"])
        self.assertNotIn("2027-01-16", a["working_days"])
        self.assertNotIn("2027-01-17", a["working_days"])

    def test_same_subject_overlap_allowed_within_threshold(self) -> None:
        teachers = [Teacher(1, "Priya Sharma")]
        exams = [
            ExamTask(1, "10-A", "Mathematics", date(2027, 1, 11), "09:00", "12:00", 1, 38, max_allowed_days=3),
            ExamTask(2, "10-B", "mathematics", date(2027, 1, 11), "09:00", "12:00", 1, 36, max_allowed_days=3),
        ]
        cfg = SchedulerConfig(preferred_deadline=date(2027, 1, 20), max_overlap_students=80)
        res = generate_schedule(exams, [], teachers, cfg)
        self.assertEqual(res["status"], "FEASIBLE")
        a1, a2 = res["assignments"]
        # 38 + 36 = 74 <= 80 -> exact overlap
        self.assertEqual(a1["working_days"], a2["working_days"])
        self.assertEqual(len(a1["overlapped_with"]), 1)
        self.assertEqual(a1["overlapped_with"][0]["peak_combined_students"], 74)

    def test_same_subject_separated_when_exceeding_threshold(self) -> None:
        teachers = [Teacher(1, "Priya Sharma")]
        exams = [
            ExamTask(1, "10-A", "Mathematics", date(2027, 1, 11), "09:00", "12:00", 1, 45, max_allowed_days=3),
            ExamTask(2, "10-B", "Mathematics", date(2027, 1, 11), "09:00", "12:00", 1, 40, max_allowed_days=3),
        ]
        cfg = SchedulerConfig(preferred_deadline=date(2027, 1, 25), max_overlap_students=80)
        res = generate_schedule(exams, [], teachers, cfg)
        self.assertEqual(res["status"], "FEASIBLE")
        a1, a2 = res["assignments"]
        # 45 + 40 = 85 > 80 -> completely disjoint working days
        self.assertEqual(set(a1["working_days"]).intersection(set(a2["working_days"])), set())
        self.assertTrue(any(x["blocked_by"] for x in res["assignments"]))

    def test_different_subjects_separated_by_default_and_overlappable_when_enabled(self) -> None:
        teachers = [Teacher(1, "Rajesh Verma")]
        exams = [
            ExamTask(1, "10-A", "Physics", date(2027, 1, 11), "09:00", "12:00", 1, 35, max_allowed_days=2),
            ExamTask(2, "9-A", "Science", date(2027, 1, 11), "09:00", "12:00", 1, 35, max_allowed_days=2),
        ]
        cfg_sep = SchedulerConfig(preferred_deadline=date(2027, 1, 20), max_overlap_students=80, allow_diff_subject_overlap=False)
        res_sep = generate_schedule(exams, [], teachers, cfg_sep)
        a1, a2 = res_sep["assignments"]
        self.assertEqual(set(a1["working_days"]).intersection(set(a2["working_days"])), set())

        cfg_ov = SchedulerConfig(preferred_deadline=date(2027, 1, 20), max_overlap_students=80, allow_diff_subject_overlap=True)
        res_ov = generate_schedule(exams, [], teachers, cfg_ov)
        b1, b2 = res_ov["assignments"]
        self.assertEqual(b1["working_days"], b2["working_days"])

    def test_max_allowed_days_strictly_respected(self) -> None:
        res = _run_seed_scenario("balanced_term")
        self.assertEqual(res["status"], "FEASIBLE")
        for a in res["assignments"]:
            self.assertLessEqual(a["allocated_days"], a["max_allowed_days"])
            self.assertGreaterEqual(a["allocated_days"], 1)
            self.assertTrue(a["within_deadline"])

    def test_tight_compressed_scenario_meets_deadline(self) -> None:
        res = _run_seed_scenario("tight_compressed")
        self.assertEqual(res["status"], "FEASIBLE_COMPRESSED")
        self.assertTrue(res["deadline_achievable"])
        self.assertGreater(res["summary"]["compressed_count"], 0)
        for a in res["assignments"]:
            self.assertLessEqual(a["allocated_days"], a["max_allowed_days"])
            self.assertGreaterEqual(a["allocated_days"], a["min_allowed_days"])
            self.assertTrue(a["within_deadline"])

    def test_deadline_conflict_scenario_reports_conflicts_and_fixes(self) -> None:
        res = _run_seed_scenario("deadline_conflict")
        self.assertEqual(res["status"], "DEADLINE_UNACHIEVABLE")
        self.assertFalse(res["deadline_achievable"])
        self.assertFalse(res["is_valid_within_deadline"])
        self.assertGreaterEqual(len(res["conflicts"]), 1)
        self.assertGreaterEqual(len(res["recommendations"]), 1)
        rec_types = {r["type"] for r in res["recommendations"]}
        self.assertIn("EXTEND_DEADLINE", rec_types)

    def test_single_exam_exceeds_threshold_guard(self) -> None:
        teachers = [Teacher(1, "Solo Teacher")]
        exams = [ExamTask(1, "10-A", "Maths", date(2027, 1, 11), "09:00", "12:00", 1, 95, max_allowed_days=3)]
        cfg = SchedulerConfig(preferred_deadline=date(2027, 1, 20), max_overlap_students=80)
        res = generate_schedule(exams, [], teachers, cfg)
        self.assertEqual(res["status"], "CONFIG_CONFLICT")
        self.assertEqual(res["conflicts"][0]["type"], "SINGLE_EXAM_EXCEEDS_THRESHOLD")

    def test_all_weekdays_off_guard(self) -> None:
        teachers = [Teacher(1, "T")]
        exams = [ExamTask(1, "10-A", "Maths", date(2027, 1, 11), "09:00", "12:00", 1, 30, max_allowed_days=2)]
        cfg = SchedulerConfig(preferred_deadline=date(2027, 1, 20), non_working_weekdays=[0, 1, 2, 3, 4, 5, 6])
        res = generate_schedule(exams, [], teachers, cfg)
        self.assertEqual(res["status"], "CONFIG_CONFLICT")
        self.assertEqual(res["conflicts"][0]["type"], "NO_WORKING_DAYS")

    def test_same_day_morning_exam_option(self) -> None:
        teachers = [Teacher(1, "T1"), Teacher(2, "T2")]
        exams = [
            ExamTask(1, "10-A", "Morning Sub", date(2027, 1, 11), "09:00", "12:00", 1, 30, max_allowed_days=2),
            ExamTask(2, "10-B", "Afternoon Sub", date(2027, 1, 11), "13:00", "16:00", 2, 30, max_allowed_days=2),
        ]
        cfg = SchedulerConfig(
            preferred_deadline=date(2027, 1, 20),
            allow_same_day_morning_exam=True,
            morning_exam_end_cutoff="12:30",
        )
        res = generate_schedule(exams, [], teachers, cfg)
        by_subj = {a["subject"]: a for a in res["assignments"]}
        self.assertEqual(by_subj["Morning Sub"]["start_date"], "2027-01-11")
        self.assertEqual(by_subj["Afternoon Sub"]["start_date"], "2027-01-12")

    def test_exam_on_or_after_deadline_flagged(self) -> None:
        teachers = [Teacher(1, "T")]
        exams = [ExamTask(1, "10-A", "Late Paper", date(2027, 1, 20), "09:00", "12:00", 1, 30, max_allowed_days=2)]
        cfg = SchedulerConfig(preferred_deadline=date(2027, 1, 20))
        res = generate_schedule(exams, [], teachers, cfg)
        self.assertEqual(res["status"], "DEADLINE_UNACHIEVABLE")
        self.assertEqual(res["conflicts"][0]["type"], "EXAM_ON_OR_AFTER_DEADLINE")

    def test_empty_exams_graceful(self) -> None:
        cfg = SchedulerConfig(preferred_deadline=date(2027, 1, 25))
        res = generate_schedule([], [], [], cfg)
        self.assertEqual(res["status"], "FEASIBLE")
        self.assertEqual(res["assignments"], [])

    def test_capacity_floor_enforced(self) -> None:
        teachers = [Teacher(1, "T", daily_capacity=20)]
        exams = [ExamTask(1, "10-A", "Maths", date(2027, 1, 11), "09:00", "12:00", 1, 45, max_allowed_days=4, min_allowed_days=1)]
        # ceil(45 / 20) = 3 min working days -> cannot compress to 2 days!
        cfg = SchedulerConfig(
            preferred_deadline=date(2027, 1, 13),  # Only Jan 12, Jan 13 (2 working days)
            enforce_capacity_min_days=True,
            enable_deadline_compression=True,
        )
        res = generate_schedule(exams, [], teachers, cfg)
        self.assertEqual(res["status"], "DEADLINE_UNACHIEVABLE")
        self.assertEqual(res["assignments"][0]["allocated_days"], 3)

    def test_sqlite_crud_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "test.db"
            db.init_db(db_path)
            self.assertEqual(len(db.list_teachers(db_path)), 5)
            self.assertEqual(len(db.list_exams(db_path)), 12)
            # Foreign key delete protection
            res_del = db.delete_teacher(1, db_path=db_path)
            self.assertFalse(res_del["deleted"])
            # Load conflict scenario
            db.load_scenario("deadline_conflict", db_path=db_path)
            self.assertEqual(db.get_active_scenario(db_path), "deadline_conflict")
            self.assertEqual(len(db.list_exams(db_path)), 5)

    def test_pydantic_validation_guards(self) -> None:
        with self.assertRaises(Exception):
            ExamCreate(
                class_section="10-A", subject="Math", exam_date="2027-01-12",
                start_time="12:00", end_time="09:00", teacher_id=1, student_count=30, max_allowed_days=3
            )
        with self.assertRaises(Exception):
            ExamCreate(
                class_section="10-A", subject="Math", exam_date="2027-01-12",
                teacher_id=1, student_count=30, min_allowed_days=5, max_allowed_days=3
            )
        cfg = SchedulerConfigSchema(preferred_deadline="2027-01-29", non_working_weekdays=[6, 6, 5])
        self.assertEqual(cfg.non_working_weekdays, [5, 6])



    def test_holiday_update_and_clear_data(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "test.db"
            db.init_db(db_path)
            hols = db.list_holidays(db_path)
            updated = db.update_holiday(
                hols[0]["id"],
                {"holiday_date": "2027-01-15", "name": "Updated Festival", "kind": "National"},
                db_path=db_path,
            )
            self.assertEqual(updated["holiday_date"], "2027-01-15")
            self.assertEqual(updated["name"], "Updated Festival")
            self.assertEqual(db.get_active_scenario(db_path), "custom")

            c1 = db.clear_data("exams_only", db_path=db_path)
            self.assertEqual(c1["exams_deleted"], 12)
            self.assertEqual(len(db.list_exams(db_path)), 0)
            self.assertEqual(len(db.list_teachers(db_path)), 5)

            c2 = db.clear_data("all", db_path=db_path)
            self.assertEqual(c2["teachers_deleted"], 5)
            self.assertEqual(len(db.list_teachers(db_path)), 0)
            self.assertEqual(len(db.list_holidays(db_path)), 0)

    def test_csv_import_teachers_holidays_exams_and_errors(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "test.db"
            db.init_db(db_path)
            db.clear_data("all", db_path=db_path)

            t_rep = db.import_csv(
                "teachers",
                "name,employee_code,department,daily_capacity\n"
                "Meera Joshi,T-201,Maths,40\n"
                "Meera Joshi,T-201,Maths,40\n"
                ",T-999,Invalid,30\n",
                mode="append",
                db_path=db_path,
            )
            self.assertEqual(t_rep["inserted"], 1)
            self.assertEqual(t_rep["skipped"], 1)
            self.assertEqual(t_rep["error_count"], 1)

            h_rep = db.import_csv(
                "holidays",
                "holiday_date,name,kind\n"
                "2027-01-14,Makar Sankranti,Festival\n"
                "2027-01-14,Makar Sankranti,Festival\n"
                "bad-date,Broken,School\n",
                mode="replace",
                db_path=db_path,
            )
            self.assertEqual(h_rep["inserted"], 1)
            self.assertEqual(h_rep["skipped"], 1)
            self.assertEqual(h_rep["error_count"], 1)

            e_rep = db.import_csv(
                "exams",
                "class_section,subject,exam_date,start_time,end_time,teacher_name,student_count,max_allowed_days,min_allowed_days\n"
                "10-A,Mathematics,2027-01-11,09:00,12:00,Meera Joshi,38,3,2\n"
                "10-B,Physics,2027-01-12,09:00,12:00,New Teacher,35,3,1\n"
                "10-C,Chemistry,2027-01-12,12:00,09:00,Meera Joshi,35,3,1\n",
                mode="replace",
                auto_create_teachers=True,
                db_path=db_path,
            )
            self.assertEqual(e_rep["inserted"], 2)
            self.assertEqual(e_rep["created_teachers"], 1)
            self.assertEqual(e_rep["error_count"], 1)
            self.assertEqual(len(db.list_teachers(db_path)), 2)

            # Replace teachers blocked while exams exist
            with self.assertRaises(ValueError):
                db.import_csv("teachers", "name\nSolo\n", mode="replace", db_path=db_path)

    def test_workspace_json_export_import_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            src_db = Path(td) / "src.db"
            dst_db = Path(td) / "dst.db"
            db.init_db(src_db)
            db.init_db(dst_db)
            db.clear_data("all", db_path=dst_db)

            ws = db.export_workspace(src_db)
            report = db.import_workspace(ws, db_path=dst_db)
            self.assertEqual(report["teachers_imported"], 5)
            self.assertEqual(report["holidays_imported"], 2)
            self.assertEqual(report["exams_imported"], 12)
            self.assertEqual(report["errors"], [])
            self.assertEqual(len(db.list_exams(dst_db)), 12)
            self.assertEqual(db.get_config(dst_db)["preferred_deadline"], ws["config"]["preferred_deadline"])

if __name__ == "__main__":
    unittest.main()
