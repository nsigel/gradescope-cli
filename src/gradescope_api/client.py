from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

from .models import AccountDashboard, AnnouncementsResult, CourseDashboard, SubmissionArtifact
from .parser import (
    BASE_URL,
    extract_csrf_token,
    parse_account_dashboard,
    parse_announcements_response,
    parse_course_dashboard,
    parse_submission_detail,
    parse_submission_json,
)


class CaptureStore:
    def __init__(self, root: Path | None = None) -> None:
        self.enabled = root is not None
        self.root = root
        self.counter = 0
        self.files: list[Path] = []
        if self.enabled:
            assert self.root is not None
            self.root.mkdir(parents=True, exist_ok=True)

    def _slug(self, label: str) -> str:
        slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", label).strip("-").lower()
        return slug[:120] or "capture"

    def record(self, label: str, response: httpx.Response) -> Path | None:
        if not self.enabled:
            return None
        assert self.root is not None
        stem = f"{self.counter:04d}_{self._slug(label)}"
        self.counter += 1

        content_type = response.headers.get("content-type", "")
        is_text = content_type.startswith("text/") or "json" in content_type or "javascript" in content_type
        body_path = self.root / f"{stem}.{ 'txt' if is_text else 'bin' }"
        if is_text:
            body_path.write_text(response.text, encoding="utf-8")
        else:
            body_path.write_bytes(response.content)

        meta = {
            "label": label,
            "url": str(response.request.url),
            "method": response.request.method,
            "status_code": response.status_code,
            "request_headers": dict(response.request.headers),
            "response_headers": dict(response.headers),
            "captured_at": datetime.now(UTC).isoformat(),
            "body_file": body_path.name,
        }
        meta_path = self.root / f"{stem}.json"
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        self.files.extend([body_path, meta_path])
        return body_path

    def save_json(self, name: str, payload: dict[str, Any]) -> Path | None:
        if not self.enabled:
            return None
        assert self.root is not None
        path = self.root / name
        path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        self.files.append(path)
        return path


class GradescopeClient:
    def __init__(
        self,
        email: str,
        password: str,
        *,
        base_url: str = BASE_URL,
        timeout: float = 30.0,
        capture_root: Path | None = None,
        session_path: Path | None = None,
    ) -> None:
        self.email = email
        self.password = password
        self.base_url = base_url.rstrip("/")
        self.session_path = session_path or Path.home() / ".config" / "gradescope-cli" / "session.json"
        self.http = httpx.Client(
            base_url=self.base_url,
            follow_redirects=True,
            timeout=timeout,
            headers={
                "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/135.0 Safari/537.36",
            },
        )
        self.capture = CaptureStore(capture_root)
        self._load_persisted_session()

    @classmethod
    def from_env(
        cls,
        env_path: str | os.PathLike[str] | None = None,
        *,
        capture_root: Path | None = None,
        session_path: Path | None = None,
    ) -> "GradescopeClient":
        if env_path is not None:
            load_dotenv(env_path)
        email = os.environ.get("GRADESCOPE_EMAIL")
        password = os.environ.get("GRADESCOPE_PASSWORD")
        if not email or not password:
            raise ValueError("GRADESCOPE_EMAIL and GRADESCOPE_PASSWORD must be set")
        return cls(email=email, password=password, capture_root=capture_root, session_path=session_path)

    def close(self) -> None:
        self.http.close()

    def __enter__(self) -> "GradescopeClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _load_persisted_session(self) -> None:
        if not self.session_path.exists():
            return
        data = json.loads(self.session_path.read_text(encoding="utf-8"))
        for cookie in data.get("cookies", []):
            self.http.cookies.set(cookie["name"], cookie["value"], domain=cookie.get("domain"), path=cookie.get("path", "/"))

    def save_persisted_session(self) -> None:
        self.session_path.parent.mkdir(parents=True, exist_ok=True)
        self.session_path.write_text(
            json.dumps(
                {
                    "cookies": [
                        {"name": cookie.name, "value": cookie.value, "domain": cookie.domain, "path": cookie.path}
                        for cookie in self.http.cookies.jar
                    ],
                    "saved_at": datetime.now(UTC).isoformat(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    def clear_persisted_session(self) -> None:
        if self.session_path.exists():
            self.session_path.unlink()

    def is_logged_in(self) -> bool:
        response = self.http.get("/account", headers={"Accept": "text/html,application/xhtml+xml"})
        return response.status_code == 200 and "/login" not in str(response.url) and "Course Dashboard" in response.text

    def _needs_reauth(self, response: httpx.Response) -> bool:
        if response.request.url.path == "/login":
            return False
        if response.status_code in {401, 403}:
            return True
        if response.status_code == 200 and "/login" in str(response.url):
            return True
        return response.status_code == 200 and "You must be logged in to access this page." in response.text

    def _request(self, method: str, path: str, *, label: str, accept: str | None = None, _retried: bool = False, **kwargs: Any) -> tuple[httpx.Response, Path | None]:
        headers = kwargs.pop("headers", {})
        if accept:
            headers = {**headers, "Accept": accept}
        response = self.http.request(method, path, headers=headers, **kwargs)
        if not _retried and self._needs_reauth(response):
            self.login(force=True)
            return self._request(method, path, label=label, accept=accept, _retried=True, headers=headers, **kwargs)
        body_path = self.capture.record(label, response)
        return response, body_path

    def save_session_metadata(self) -> None:
        self.capture.save_json(
            "session.json",
            {
                "cookies": [{"name": cookie.name, "value": cookie.value, "domain": cookie.domain, "path": cookie.path} for cookie in self.http.cookies.jar],
                "base_url": self.base_url,
                "captured_at": datetime.now(UTC),
            },
        )

    def login(self, *, force: bool = False) -> None:
        if not force and self.is_logged_in():
            return
        login_page, _ = self._request("GET", "/login", label="login_page", accept="text/html,application/xhtml+xml", _retried=True)
        token = extract_csrf_token(login_page.text)
        dashboard, _ = self._request(
            "POST",
            "/login",
            label="login_submit",
            data={
                "utf8": "✓",
                "authenticity_token": token,
                "session[email]": self.email,
                "session[password]": self.password,
                "session[remember_me]": "1",
                "commit": "Log In",
            },
            _retried=True,
        )
        if "/account" not in str(dashboard.url):
            raise RuntimeError(f"Login failed; landed on {dashboard.url}")
        self.save_persisted_session()
        self.save_session_metadata()

    def get_account_dashboard(self) -> AccountDashboard:
        response, _ = self._request("GET", "/account", label="account_dashboard", accept="text/html,application/xhtml+xml")
        return parse_account_dashboard(response.text)

    def get_course_dashboard(self, course_id: int) -> CourseDashboard:
        response, _ = self._request(
            "GET",
            f"/courses/{course_id}",
            label=f"course_{course_id}_dashboard",
            accept="text/html,application/xhtml+xml",
        )
        return parse_course_dashboard(response.text, course_id=course_id)

    def get_submission_detail(self, course_id: int, assignment_id: int, submission_id: int) -> SubmissionArtifact:
        html_response, html_path = self._request(
            "GET",
            f"/courses/{course_id}/assignments/{assignment_id}/submissions/{submission_id}",
            label=f"submission_{course_id}_{assignment_id}_{submission_id}_html",
            accept="text/html,application/xhtml+xml",
        )
        artifact = parse_submission_detail(html_response.text, course_id=course_id)
        json_response, json_path = self._request(
            "GET",
            f"/courses/{course_id}/assignments/{assignment_id}/submissions/{submission_id}",
            label=f"submission_{course_id}_{assignment_id}_{submission_id}_json",
            accept="application/json",
        )
        artifact = parse_submission_json(json_response.json(), artifact)
        artifact.raw_html_path = html_path
        artifact.raw_json_path = json_path
        return artifact

    def get_announcements(self, course_id: int) -> AnnouncementsResult:
        response, _ = self._request(
            "GET",
            f"/courses/{course_id}/announcements",
            label=f"course_{course_id}_announcements",
            accept="text/html,application/xhtml+xml",
        )
        return parse_announcements_response(course_id, str(response.url), response.status_code, response.text)

    def capture_session(self, course_ids: list[int] | None = None, *, include_submissions: bool = True) -> dict[str, Any]:
        self.login()
        dashboard = self.get_account_dashboard()
        selected_courses = [course for course in dashboard.courses if course_ids is None or course.id in course_ids]
        captured_courses: list[dict[str, Any]] = []

        for course in selected_courses:
            course_dashboard = self.get_course_dashboard(course.id)
            announcements = self.get_announcements(course.id)
            course_payload: dict[str, Any] = {
                "course": course.model_dump(),
                "dashboard": course_dashboard.model_dump(),
                "announcements": announcements.model_dump(),
            }
            if include_submissions:
                course_payload["submissions"] = [
                    self.get_submission_detail(course.id, assignment.assignment_id, assignment.submission_id).model_dump()
                    for assignment in course_dashboard.assignments
                ]
            captured_courses.append(course_payload)

        payload = {
            "captured_at": datetime.now(UTC),
            "course_count": len(captured_courses),
            "courses": captured_courses,
        }
        self.capture.save_json("manifest.json", payload)
        self.save_session_metadata()
        return payload
