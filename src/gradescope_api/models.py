from __future__ import annotations

from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field


class CourseSummary(BaseModel):
    id: int
    term: str
    short_name: str
    name: str
    assignments_count: int
    url: str


class AccountDashboard(BaseModel):
    courses: list[CourseSummary] = Field(default_factory=list)


class AssignmentSummary(BaseModel):
    course_id: int
    assignment_id: int
    submission_id: int
    title: str
    submission_url: str
    score_earned: float | None = None
    score_possible: float | None = None
    status_text: str | None = None
    released_at: datetime | None = None
    due_at: datetime | None = None
    late_due_at: datetime | None = None
    lateness_text: str | None = None


class CourseDashboard(BaseModel):
    course_id: int
    title: str
    term: str | None = None
    assignments: list[AssignmentSummary] = Field(default_factory=list)


class QuestionScore(BaseModel):
    question_id: int
    submission_id: int
    title: str
    numbered_title: str | None = None
    score: float | None = None
    weight: float | None = None
    grade_path: str | None = None


class SubmissionArtifact(BaseModel):
    id: int
    assignment_id: int
    title: str
    course_id: int
    status: str | None = None
    source: str | None = None
    created_at: datetime | None = None
    score: float | None = None
    total_points: float | None = None
    graded: bool | None = None
    late: bool | None = None
    lateness_in_words: str | None = None
    page_count: int | None = None
    pdf_ready: bool | None = None
    question_scores: list[QuestionScore] = Field(default_factory=list)
    raw_json_path: Path | None = None
    raw_html_path: Path | None = None


class AnnouncementsResult(BaseModel):
    course_id: int
    supported: bool
    url: str
    status_code: int
    announcements: list[str] = Field(default_factory=list)
    note: str | None = None


class CaptureManifest(BaseModel):
    root: Path
    started_at: datetime
    files: list[Path] = Field(default_factory=list)
