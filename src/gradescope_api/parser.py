from __future__ import annotations

import html as html_lib
import json
import re
from datetime import datetime
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .models import (
    AccountDashboard,
    AnnouncementsResult,
    AssignmentSummary,
    CourseDashboard,
    CourseSummary,
    QuestionScore,
    SubmissionArtifact,
)

BASE_URL = "https://www.gradescope.com"
COURSE_RE = re.compile(r"/courses/(?P<course_id>\d+)")
SUBMISSION_RE = re.compile(
    r"/courses/(?P<course_id>\d+)/assignments/(?P<assignment_id>\d+)/submissions/(?P<submission_id>\d+)"
)
CSRF_RE = re.compile(r'name="authenticity_token" value="([^"]+)"')
SCORE_RE = re.compile(r"(?P<earned>-?\d+(?:\.\d+)?)\s*/\s*(?P<possible>-?\d+(?:\.\d+)?)")


def extract_csrf_token(html: str) -> str:
    match = CSRF_RE.search(html)
    if not match:
        raise ValueError("Could not find authenticity_token on login page")
    return html_lib.unescape(match.group(1))


def _parse_float(value: str | None) -> float | None:
    if value in (None, "", "-"):
        return None
    return float(value)


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def parse_account_dashboard(html: str) -> AccountDashboard:
    soup = BeautifulSoup(html, "html.parser")
    course_list = soup.select_one(".courseList")
    if course_list is None:
        raise ValueError("Could not find course list on account page")

    courses: list[CourseSummary] = []
    current_term: str | None = None

    for child in course_list.children:
        classes = set(child.get("class", [])) if getattr(child, "attrs", None) else set()
        if "courseList--term" in classes:
            current_term = child.get_text(" ", strip=True)
            continue
        if "courseList--coursesForTerm" not in classes:
            continue
        for anchor in child.select("a.courseBox[href]"):
            href = anchor["href"]
            match = COURSE_RE.search(href)
            if not match or current_term is None:
                continue
            assignments_text = anchor.select_one(".courseBox--assignments")
            assignments_count_match = re.search(r"(\d+)", assignments_text.get_text(" ", strip=True) if assignments_text else "")
            courses.append(
                CourseSummary(
                    id=int(match.group("course_id")),
                    term=current_term,
                    short_name=anchor.select_one(".courseBox--shortname").get_text(" ", strip=True),
                    name=anchor.select_one(".courseBox--name").get_text(" ", strip=True),
                    assignments_count=int(assignments_count_match.group(1)) if assignments_count_match else 0,
                    url=urljoin(BASE_URL, href),
                )
            )

    return AccountDashboard(courses=courses)


def parse_course_dashboard(html: str, course_id: int | None = None) -> CourseDashboard:
    soup = BeautifulSoup(html, "html.parser")
    heading = soup.select_one("main h1")
    term_heading = soup.select_one("main h2")
    course_id_text = soup.get_text(" ", strip=True)
    if course_id is None:
        match = re.search(r"Course ID:\s*(\d+)", course_id_text)
        if not match:
            raise ValueError("Could not determine course id from course dashboard")
        course_id = int(match.group(1))

    table = soup.select_one("table.table")
    if table is None:
        raise ValueError("Could not find assignments table on course dashboard")

    assignments: list[AssignmentSummary] = []
    for row in table.select("tbody tr"):
        link = row.select_one("th.table--primaryLink a[href]")
        if link is None:
            continue
        match = SUBMISSION_RE.search(link["href"])
        if not match:
            continue
        status_cell = row.select_one("td.submissionStatus")
        status_text = status_cell.get_text(" ", strip=True) if status_cell else None
        score_match = SCORE_RE.search(status_text or "")
        times = row.select("time")
        lateness_text = None
        if status_text and score_match:
            lateness_text = status_text.replace(score_match.group(0), "").strip() or None
        elif status_text and "submitted" in status_text.lower():
            lateness_text = status_text
        assignments.append(
            AssignmentSummary(
                course_id=int(match.group("course_id")),
                assignment_id=int(match.group("assignment_id")),
                submission_id=int(match.group("submission_id")),
                title=link.get_text(" ", strip=True).replace("View ", "", 1),
                submission_url=urljoin(BASE_URL, link["href"]),
                score_earned=_parse_float(score_match.group("earned")) if score_match else None,
                score_possible=_parse_float(score_match.group("possible")) if score_match else None,
                status_text=status_text,
                released_at=_parse_datetime(times[0].get("datetime")) if len(times) >= 1 else None,
                due_at=_parse_datetime(times[1].get("datetime")) if len(times) >= 2 else None,
                late_due_at=_parse_datetime(times[2].get("datetime")) if len(times) >= 3 else None,
                lateness_text=lateness_text,
            )
        )

    return CourseDashboard(
        course_id=course_id,
        title=heading.get_text(" ", strip=True) if heading else f"Course {course_id}",
        term=term_heading.get_text(" ", strip=True) if term_heading else None,
        assignments=assignments,
    )


def _react_props(html: str) -> dict[str, Any]:
    soup = BeautifulSoup(html, "html.parser")
    node = soup.select_one('[data-react-class="AssignmentSubmissionViewer"]')
    if node is None:
        raise ValueError("Could not find AssignmentSubmissionViewer react payload")
    raw = node.get("data-react-props")
    if raw is None:
        raise ValueError("AssignmentSubmissionViewer is missing data-react-props")
    return json.loads(html_lib.unescape(raw))


def parse_submission_detail(html: str, course_id: int) -> SubmissionArtifact:
    props = _react_props(html)
    assignment = props["assignment"]
    submission = props["assignment_submission"]
    questions_by_id = {question["id"]: question for question in props.get("questions", [])}
    question_scores: list[QuestionScore] = []

    for question_submission in props.get("question_submissions", []):
        question = questions_by_id.get(question_submission["question_id"], {})
        question_scores.append(
            QuestionScore(
                question_id=question_submission["question_id"],
                submission_id=question_submission["id"],
                title=question.get("title") or question.get("numbered_title") or f"Question {question_submission['question_id']}",
                numbered_title=question.get("numbered_title"),
                score=_parse_float(question_submission.get("score")),
                weight=_parse_float(question.get("weight")),
                grade_path=question_submission.get("grade_path"),
            )
        )

    return SubmissionArtifact(
        id=submission["id"],
        assignment_id=assignment["id"],
        title=assignment["title"],
        course_id=course_id,
        status=submission.get("status"),
        source=submission.get("source"),
        created_at=_parse_datetime(submission.get("created_at")),
        score=_parse_float(submission.get("score")),
        total_points=_parse_float(assignment.get("total_points")),
        graded=submission.get("score") is not None,
        lateness_in_words=submission.get("lateness_in_words"),
        question_scores=question_scores,
    )


def parse_submission_json(payload: dict[str, Any], artifact: SubmissionArtifact) -> SubmissionArtifact:
    artifact.page_count = payload.get("page_count")
    artifact.pdf_ready = payload.get("pdf_ready")
    artifact.late = payload.get("late")
    artifact.graded = payload.get("graded", artifact.graded)
    return artifact


def parse_announcements_response(course_id: int, url: str, status_code: int, html: str) -> AnnouncementsResult:
    if status_code == 404:
        return AnnouncementsResult(
            course_id=course_id,
            supported=False,
            url=url,
            status_code=status_code,
            note="Gradescope does not appear to expose a student announcements page for this course route.",
        )

    soup = BeautifulSoup(html, "html.parser")
    items = [node.get_text(" ", strip=True) for node in soup.select("main article, main li, .announcement")]
    return AnnouncementsResult(
        course_id=course_id,
        supported=True,
        url=url,
        status_code=status_code,
        announcements=[item for item in items if item],
        note=None,
    )
