"""Built-in realistic MyKawach school examination scenarios for instant evaluation."""

from __future__ import annotations

from typing import Dict, Any

SCENARIOS: Dict[str, Dict[str, Any]] = {
    "balanced_term": {
        "key": "balanced_term",
        "title": "Balanced Pre-Board Exams (Achievable)",
        "description": (
            "12 exams across 5 class-sections (9-A, 9-B, 10-A, 10-B, 10-C) with Makar Sankranti "
            "and Republic Day holidays. Demonstrates allowed same-subject overlaps (<= 80 students), "
            "forced separate windows (> 80 students), and holiday skipping — all within the preferred deadline."
        ),
        "config": {
            "preferred_deadline": "2027-01-29",
            "max_overlap_students": 80,
            "non_working_weekdays": [6],  # Sunday off (Mon-Sat working)
            "allow_same_day_morning_exam": False,
            "morning_exam_end_cutoff": "12:30",
            "allow_diff_subject_overlap": False,
            "enforce_capacity_min_days": False,
            "default_daily_capacity": 40,
            "enable_deadline_compression": True,
            "strategy": "auto_best",
        },
        "holidays": [
            {"holiday_date": "2027-01-14", "name": "Makar Sankranti (Uttarayan)", "kind": "Festival"},
            {"holiday_date": "2027-01-26", "name": "Republic Day", "kind": "National"},
        ],
        "teachers": [
            {"id": 1, "name": "Priya Sharma", "employee_code": "T-101", "department": "Mathematics", "daily_capacity": 40},
            {"id": 2, "name": "Rajesh Verma", "employee_code": "T-102", "department": "Physics", "daily_capacity": 35},
            {"id": 3, "name": "Ananya Nair", "employee_code": "T-103", "department": "English", "daily_capacity": 45},
            {"id": 4, "name": "Vikram Patel", "employee_code": "T-104", "department": "Chemistry", "daily_capacity": 35},
            {"id": 5, "name": "Neha Kulkarni", "employee_code": "T-105", "department": "Computer Science", "daily_capacity": 40},
        ],
        "exams": [
            # Priya Sharma — Mathematics across 10-A (38), 10-B (36) => 74 <= 80 OVERLAP; 10-C (34) => 108 > 80 SEPARATE
            {"class_section": "10-A", "subject": "Mathematics", "exam_date": "2027-01-11", "start_time": "09:00", "end_time": "12:00", "teacher_id": 1, "student_count": 38, "max_allowed_days": 3, "min_allowed_days": 2},
            {"class_section": "10-B", "subject": "Mathematics", "exam_date": "2027-01-11", "start_time": "09:00", "end_time": "12:00", "teacher_id": 1, "student_count": 36, "max_allowed_days": 3, "min_allowed_days": 2},
            {"class_section": "10-C", "subject": "Mathematics", "exam_date": "2027-01-11", "start_time": "09:00", "end_time": "12:00", "teacher_id": 1, "student_count": 34, "max_allowed_days": 3, "min_allowed_days": 2},

            # Rajesh Verma — Physics across 10-A (38), 10-B (36) => 74 <= 80 OVERLAP; plus 9-A (40) Science (different subject -> separated)
            {"class_section": "10-A", "subject": "Physics", "exam_date": "2027-01-13", "start_time": "09:00", "end_time": "12:00", "teacher_id": 2, "student_count": 38, "max_allowed_days": 3, "min_allowed_days": 2},
            {"class_section": "10-B", "subject": "Physics", "exam_date": "2027-01-13", "start_time": "09:00", "end_time": "12:00", "teacher_id": 2, "student_count": 36, "max_allowed_days": 3, "min_allowed_days": 2},
            {"class_section": "9-A", "subject": "General Science", "exam_date": "2027-01-15", "start_time": "09:00", "end_time": "12:00", "teacher_id": 2, "student_count": 40, "max_allowed_days": 3, "min_allowed_days": 2},

            # Ananya Nair — English across 9-A (40), 9-B (38) => 78 <= 80 OVERLAP; 10-C (34) => separate wave
            {"class_section": "9-A", "subject": "English", "exam_date": "2027-01-12", "start_time": "09:00", "end_time": "12:00", "teacher_id": 3, "student_count": 40, "max_allowed_days": 3, "min_allowed_days": 2},
            {"class_section": "9-B", "subject": "English", "exam_date": "2027-01-12", "start_time": "09:00", "end_time": "12:00", "teacher_id": 3, "student_count": 38, "max_allowed_days": 3, "min_allowed_days": 2},
            {"class_section": "10-C", "subject": "English", "exam_date": "2027-01-16", "start_time": "09:00", "end_time": "12:00", "teacher_id": 3, "student_count": 34, "max_allowed_days": 3, "min_allowed_days": 2},

            # Vikram Patel — Chemistry across 10-A (38), 10-B (36) => overlap across Republic Day holiday
            {"class_section": "10-A", "subject": "Chemistry", "exam_date": "2027-01-22", "start_time": "09:00", "end_time": "12:00", "teacher_id": 4, "student_count": 38, "max_allowed_days": 4, "min_allowed_days": 2},
            {"class_section": "10-B", "subject": "Chemistry", "exam_date": "2027-01-22", "start_time": "09:00", "end_time": "12:00", "teacher_id": 4, "student_count": 36, "max_allowed_days": 4, "min_allowed_days": 2},

            # Neha Kulkarni — Computer Science 10-C (34), single section
            {"class_section": "10-C", "subject": "Computer Science", "exam_date": "2027-01-23", "start_time": "10:00", "end_time": "12:00", "teacher_id": 5, "student_count": 34, "max_allowed_days": 3, "min_allowed_days": 1},
        ],
    },

    "tight_compressed": {
        "key": "tight_compressed",
        "title": "Tight Deadline — Auto-Compression (Achievable)",
        "description": (
            "With full max_allowed_days, Priya Sharma's 3 sequential/grouped Mathematics waves and "
            "Vikram Patel's Chemistry window overshoot the 2027-01-22 deadline. Stage 2 compression "
            "shortens flexible windows (respecting min_allowed_days) to meet the deadline cleanly."
        ),
        "config": {
            "preferred_deadline": "2027-01-22",
            "max_overlap_students": 80,
            "non_working_weekdays": [6],
            "allow_same_day_morning_exam": False,
            "morning_exam_end_cutoff": "12:30",
            "allow_diff_subject_overlap": False,
            "enforce_capacity_min_days": False,
            "default_daily_capacity": 40,
            "enable_deadline_compression": True,
            "strategy": "auto_best",
        },
        "holidays": [
            {"holiday_date": "2027-01-14", "name": "Makar Sankranti (Uttarayan)", "kind": "Festival"},
        ],
        "teachers": [
            {"id": 1, "name": "Priya Sharma", "employee_code": "T-101", "department": "Mathematics", "daily_capacity": 40},
            {"id": 2, "name": "Rajesh Verma", "employee_code": "T-102", "department": "Physics", "daily_capacity": 35},
            {"id": 3, "name": "Ananya Nair", "employee_code": "T-103", "department": "English", "daily_capacity": 45},
            {"id": 4, "name": "Vikram Patel", "employee_code": "T-104", "department": "Chemistry", "daily_capacity": 35},
        ],
        "exams": [
            {"class_section": "10-A", "subject": "Mathematics", "exam_date": "2027-01-12", "start_time": "09:00", "end_time": "12:00", "teacher_id": 1, "student_count": 38, "max_allowed_days": 5, "min_allowed_days": 2},
            {"class_section": "10-B", "subject": "Mathematics", "exam_date": "2027-01-12", "start_time": "09:00", "end_time": "12:00", "teacher_id": 1, "student_count": 36, "max_allowed_days": 5, "min_allowed_days": 2},
            {"class_section": "10-C", "subject": "Mathematics", "exam_date": "2027-01-12", "start_time": "09:00", "end_time": "12:00", "teacher_id": 1, "student_count": 34, "max_allowed_days": 5, "min_allowed_days": 2},
            {"class_section": "10-A", "subject": "Physics", "exam_date": "2027-01-15", "start_time": "09:00", "end_time": "12:00", "teacher_id": 2, "student_count": 38, "max_allowed_days": 4, "min_allowed_days": 2},
            {"class_section": "10-B", "subject": "Physics", "exam_date": "2027-01-15", "start_time": "09:00", "end_time": "12:00", "teacher_id": 2, "student_count": 36, "max_allowed_days": 4, "min_allowed_days": 2},
            {"class_section": "9-A", "subject": "English", "exam_date": "2027-01-16", "start_time": "09:00", "end_time": "12:00", "teacher_id": 3, "student_count": 40, "max_allowed_days": 5, "min_allowed_days": 2},
            {"class_section": "9-B", "subject": "English", "exam_date": "2027-01-16", "start_time": "09:00", "end_time": "12:00", "teacher_id": 3, "student_count": 38, "max_allowed_days": 5, "min_allowed_days": 2},
            {"class_section": "10-A", "subject": "Chemistry", "exam_date": "2027-01-18", "start_time": "09:00", "end_time": "12:00", "teacher_id": 4, "student_count": 38, "max_allowed_days": 5, "min_allowed_days": 3},
        ],
    },

    "deadline_conflict": {
        "key": "deadline_conflict",
        "title": "Unachievable Deadline (Conflict Diagnosis)",
        "description": (
            "Demonstrates safe failure handling: a strict 70-student threshold forces Priya Sharma's "
            "3 Mathematics sections into 3 separate waves across a 2-day holiday break, making the "
            "2027-01-21 deadline impossible. The scheduler refuses to fake a valid schedule and produces "
            "exact conflicts plus actionable What-If resolutions."
        ),
        "config": {
            "preferred_deadline": "2027-01-21",
            "max_overlap_students": 70,
            "non_working_weekdays": [5, 6],  # Sat & Sun off
            "allow_same_day_morning_exam": False,
            "morning_exam_end_cutoff": "12:30",
            "allow_diff_subject_overlap": False,
            "enforce_capacity_min_days": False,
            "default_daily_capacity": 40,
            "enable_deadline_compression": True,
            "strategy": "auto_best",
        },
        "holidays": [
            {"holiday_date": "2027-01-14", "name": "Makar Sankranti", "kind": "Festival"},
            {"holiday_date": "2027-01-15", "name": "School Founder's Day", "kind": "School"},
        ],
        "teachers": [
            {"id": 1, "name": "Priya Sharma", "employee_code": "T-101", "department": "Mathematics", "daily_capacity": 30},
            {"id": 2, "name": "Rajesh Verma", "employee_code": "T-102", "department": "Physics", "daily_capacity": 35},
            {"id": 3, "name": "Neha Kulkarni", "employee_code": "T-105", "department": "Computer Science", "daily_capacity": 40},
        ],
        "exams": [
            # 42 + 40 = 82 > 70, 40 + 38 = 78 > 70, 42 + 38 = 80 > 70 => ALL 3 MUST BE SEPARATE!
            {"class_section": "10-A", "subject": "Mathematics", "exam_date": "2027-01-12", "start_time": "09:00", "end_time": "12:00", "teacher_id": 1, "student_count": 42, "max_allowed_days": 3, "min_allowed_days": 2},
            {"class_section": "10-B", "subject": "Mathematics", "exam_date": "2027-01-12", "start_time": "09:00", "end_time": "12:00", "teacher_id": 1, "student_count": 40, "max_allowed_days": 3, "min_allowed_days": 2},
            {"class_section": "10-C", "subject": "Mathematics", "exam_date": "2027-01-12", "start_time": "09:00", "end_time": "12:00", "teacher_id": 1, "student_count": 38, "max_allowed_days": 3, "min_allowed_days": 2},
            {"class_section": "10-A", "subject": "Physics", "exam_date": "2027-01-18", "start_time": "09:00", "end_time": "12:00", "teacher_id": 2, "student_count": 42, "max_allowed_days": 3, "min_allowed_days": 2},
            # Exam placed right before deadline leaving only 1 working day (2027-01-21)
            {"class_section": "10-C", "subject": "Computer Science", "exam_date": "2027-01-20", "start_time": "13:00", "end_time": "15:30", "teacher_id": 3, "student_count": 38, "max_allowed_days": 3, "min_allowed_days": 2},
        ],
    },
}
