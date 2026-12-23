"""Pydantic schemas for request validation and API responses."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field, field_validator, model_validator


class TeacherBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    employee_code: str = Field(default="", max_length=40)
    department: str = Field(default="", max_length=80)
    daily_capacity: int = Field(default=0, ge=0, le=500, description="0 means use global default")

    @field_validator("name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("Name cannot be blank")
        return s


class TeacherCreate(TeacherBase):
    pass


class TeacherOut(TeacherBase):
    id: int


class HolidayBase(BaseModel):
    holiday_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    name: str = Field(..., min_length=1, max_length=120)
    kind: Literal["National", "Festival", "School", "Exam Break"] = "School"

    @field_validator("name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("Holiday name cannot be blank")
        return s


class HolidayCreate(HolidayBase):
    pass


class HolidayOut(HolidayBase):
    id: int


class ExamBase(BaseModel):
    class_section: str = Field(..., min_length=1, max_length=40)
    subject: str = Field(..., min_length=1, max_length=80)
    exam_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    start_time: str = Field(default="09:00", pattern=r"^\d{2}:\d{2}$")
    end_time: str = Field(default="12:00", pattern=r"^\d{2}:\d{2}$")
    teacher_id: int = Field(..., gt=0)
    student_count: int = Field(..., ge=1, le=1000)
    max_allowed_days: int = Field(..., ge=1, le=60)
    min_allowed_days: int = Field(default=1, ge=1, le=60)

    @field_validator("class_section", "subject")
    @classmethod
    def strip_text(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("Field cannot be blank")
        return s

    @model_validator(mode="after")
    def check_ranges(self) -> "ExamBase":
        if self.min_allowed_days > self.max_allowed_days:
            raise ValueError("min_allowed_days cannot exceed max_allowed_days")
        if self.start_time >= self.end_time:
            raise ValueError("end_time must be after start_time")
        return self


class ExamCreate(ExamBase):
    pass


class ExamOut(ExamBase):
    id: int
    teacher_name: Optional[str] = None


class SchedulerConfigSchema(BaseModel):
    preferred_deadline: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    max_overlap_students: int = Field(default=80, ge=1, le=2000)
    non_working_weekdays: List[int] = Field(
        default_factory=lambda: [6],
        description="0=Monday ... 6=Sunday",
    )
    allow_same_day_morning_exam: bool = False
    morning_exam_end_cutoff: str = Field(default="12:30", pattern=r"^\d{2}:\d{2}$")
    allow_diff_subject_overlap: bool = False
    enforce_capacity_min_days: bool = False
    default_daily_capacity: int = Field(default=40, ge=1, le=500)
    enable_deadline_compression: bool = True
    strategy: Literal[
        "auto_best",
        "earliest_exam_first",
        "largest_load_first",
        "least_slack_first",
        "teacher_subject_grouped",
    ] = "auto_best"

    @field_validator("non_working_weekdays")
    @classmethod
    def validate_weekdays(cls, v: List[int]) -> List[int]:
        cleaned = sorted(set(v))
        for d in cleaned:
            if d < 0 or d > 6:
                raise ValueError("Weekdays must be between 0 (Mon) and 6 (Sun)")
        return cleaned


class ScenarioLoadRequest(BaseModel):
    scenario_key: Literal["balanced_term", "tight_compressed", "deadline_conflict"]


class ClearDataRequest(BaseModel):
    scope: Literal["exams_only", "all"] = "exams_only"


class CsvImportRequest(BaseModel):
    csv_text: str = Field(..., min_length=1, max_length=2_000_000)
    mode: Literal["append", "replace"] = "append"
    auto_create_teachers: bool = True


class WorkspaceImportRequest(BaseModel):
    config: Optional[Dict[str, Any]] = None
    teachers: List[Dict[str, Any]] = Field(default_factory=list)
    holidays: List[Dict[str, Any]] = Field(default_factory=list)
    exams: List[Dict[str, Any]] = Field(default_factory=list)
