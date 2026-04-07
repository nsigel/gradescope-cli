from __future__ import annotations

import json
import os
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


class GradescopeClient:
    def __init__(
        self,
        email: str | None = None,
        password: str | None = None,
        *,
        base_url: str = BASE_URL,
        timeout: float = 30.0,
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
        self._load_persisted_session()

    @classmethod
    def from_env(
        cls,
        env_path: str | os.PathLike[str] | None = None,
        *,
        session_path: Path | None = None,
    ) -> "GradescopeClient":
        if env_path is not None:
            load_dotenv(env_path)
        email = os.environ.get("GRADESCOPE_EMAIL")
        password = os.environ.get("GRADESCOPE_PASSWORD")
        return cls(email=email, password=password, session_path=session_path)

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

    def _request(
        self,
        method: str,
        path: str,
        *,
        accept: str | None = None,
        _retried: bool = False,
        **kwargs: Any,
    ) -> httpx.Response:
        headers = kwargs.pop("headers", {})
        if accept:
            headers = {**headers, "Accept": accept}
        response = self.http.request(method, path, headers=headers, **kwargs)
        if not _retried and self._needs_reauth(response):
            if not self.email or not self.password:
                return response
            self.login(force=True)
            return self._request(method, path, accept=accept, _retried=True, headers=headers, **kwargs)
        return response

    def login(self, *, force: bool = False) -> None:
        if not self.email or not self.password:
            raise ValueError("GRADESCOPE_EMAIL and GRADESCOPE_PASSWORD must be set to log in")
        if not force and self.is_logged_in():
            return
        login_page = self._request("GET", "/login", accept="text/html,application/xhtml+xml", _retried=True)
        token = extract_csrf_token(login_page.text)
        dashboard = self._request(
            "POST",
            "/login",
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

    def get_account_dashboard(self) -> AccountDashboard:
        response = self._request("GET", "/account", accept="text/html,application/xhtml+xml")
        return parse_account_dashboard(response.text)

    def get_course_dashboard(self, course_id: int) -> CourseDashboard:
        response = self._request(
            "GET",
            f"/courses/{course_id}",
            accept="text/html,application/xhtml+xml",
        )
        return parse_course_dashboard(response.text, course_id=course_id)

    def get_submission_detail(self, course_id: int, assignment_id: int, submission_id: int) -> SubmissionArtifact:
        html_response = self._request(
            "GET",
            f"/courses/{course_id}/assignments/{assignment_id}/submissions/{submission_id}",
            accept="text/html,application/xhtml+xml",
        )
        artifact = parse_submission_detail(html_response.text, course_id=course_id)
        json_response = self._request(
            "GET",
            f"/courses/{course_id}/assignments/{assignment_id}/submissions/{submission_id}",
            accept="application/json",
        )
        return parse_submission_json(json_response.json(), artifact)

    def get_announcements(self, course_id: int) -> AnnouncementsResult:
        response = self._request(
            "GET",
            f"/courses/{course_id}/announcements",
            accept="text/html,application/xhtml+xml",
        )
        return parse_announcements_response(course_id, str(response.url), response.status_code, response.text)
