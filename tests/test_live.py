from __future__ import annotations

import os
from pathlib import Path

import pytest

from gradescope_api import GradescopeClient

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


pytestmark = pytest.mark.live


@pytest.mark.skipif(not ENV_FILE.exists(), reason="missing .env with Gradescope credentials")
def test_live_smoke() -> None:
    capture_root = Path(__file__).resolve().parents[1] / "captures" / "raw" / "pytest-live"
    with GradescopeClient.from_env(ENV_FILE, capture_root=capture_root) as client:
        client.login()
        dashboard = client.get_account_dashboard()
        assert dashboard.courses
        course = next(course for course in dashboard.courses if course.assignments_count > 0)
        course_dashboard = client.get_course_dashboard(course.id)
        assert course_dashboard.assignments
        assignment = course_dashboard.assignments[0]
        detail = client.get_submission_detail(course.id, assignment.assignment_id, assignment.submission_id)
        assert detail.assignment_id == assignment.assignment_id
        assert detail.title
        assert detail.page_count is not None
