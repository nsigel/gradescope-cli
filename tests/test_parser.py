from __future__ import annotations

import json
from pathlib import Path

from gradescope_api.models import SubmissionArtifact
from gradescope_api.parser import (
    extract_csrf_token,
    parse_account_dashboard,
    parse_announcements_response,
    parse_course_dashboard,
    parse_submission_detail,
    parse_submission_json,
)

FIXTURES = Path(__file__).parent / "fixtures"


def test_extract_csrf_token() -> None:
    html = '<input type="hidden" name="authenticity_token" value="abc123==" />'
    assert extract_csrf_token(html) == "abc123=="


def test_parse_account_dashboard() -> None:
    dashboard = parse_account_dashboard((FIXTURES / "account_dashboard.html").read_text())
    assert [course.id for course in dashboard.courses] == [1206325, 1272987, 1135676]
    assert dashboard.courses[0].term == "Spring 2026"
    assert dashboard.courses[1].short_name == "CSCI 103L"


def test_parse_course_dashboard() -> None:
    dashboard = parse_course_dashboard((FIXTURES / "course_dashboard.html").read_text())
    assert dashboard.course_id == 1206325
    assert dashboard.title == "20261_30108"
    assert dashboard.assignments[0].assignment_id == 7899779
    assert dashboard.assignments[0].submission_id == 402626174
    assert dashboard.assignments[1].score_earned == 42.0
    assert dashboard.assignments[1].score_possible == 55.0


def test_parse_submission_detail_and_json_merge() -> None:
    artifact = parse_submission_detail((FIXTURES / "submission_detail.html").read_text(), course_id=1206325)
    payload = {
        "page_count": 16,
        "pdf_ready": True,
        "late": False,
        "graded": True,
    }
    merged = parse_submission_json(payload, artifact)
    assert merged.id == 400858113
    assert merged.title == "Midterm 2"
    assert merged.score == 42.0
    assert merged.total_points == 55.0
    assert [q.score for q in merged.question_scores] == [10.0, 32.0]
    assert merged.page_count == 16
    assert merged.pdf_ready is True


def test_parse_announcements_404() -> None:
    result = parse_announcements_response(1206325, "https://www.gradescope.com/courses/1206325/announcements", 404, "not found")
    assert result.supported is False
    assert result.announcements == []
