from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from gradescope_api import GradescopeClient

app = typer.Typer(help="Unofficial Gradescope CLI")
console = Console()


def _capture_root() -> Path:
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return Path("captures/raw") / timestamp


def _client(capture: bool, env_file: Path) -> GradescopeClient:
    return GradescopeClient.from_env(env_file, capture_root=_capture_root() if capture else None)


@app.command()
def login(
    env_file: Annotated[Path, typer.Option("--env-file", help="Path to .env file")] = Path(".env"),
) -> None:
    with _client(False, env_file) as client:
        client.login(force=True)
        console.print(f"Logged in. Session saved to {client.session_path}")


@app.command()
def status(
    env_file: Annotated[Path, typer.Option("--env-file", help="Path to .env file")] = Path(".env"),
) -> None:
    with _client(False, env_file) as client:
        console.print("authenticated" if client.is_logged_in() else "not authenticated")


@app.command()
def logout(
    env_file: Annotated[Path, typer.Option("--env-file", help="Path to .env file")] = Path(".env"),
) -> None:
    with _client(False, env_file) as client:
        client.clear_persisted_session()
        console.print(f"Removed {client.session_path}")


@app.command()
def courses(
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON instead of a table")] = False,
    capture: Annotated[bool, typer.Option("--capture/--no-capture", help="Record requests/responses while running")] = False,
    env_file: Annotated[Path, typer.Option("--env-file", help="Path to .env file")] = Path(".env"),
) -> None:
    with _client(capture, env_file) as client:
        client.login()
        dashboard = client.get_account_dashboard()

    if json_output:
        console.print_json(json.dumps(dashboard.model_dump(mode="json")))
        return

    table = Table(title="Gradescope Courses")
    table.add_column("Term")
    table.add_column("Course ID")
    table.add_column("Short")
    table.add_column("Name")
    table.add_column("Assignments")
    for course in dashboard.courses:
        table.add_row(course.term, str(course.id), course.short_name, course.name, str(course.assignments_count))
    console.print(table)


@app.command()
def grades(
    course_id: int,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON instead of a table")] = False,
    capture: Annotated[bool, typer.Option("--capture/--no-capture", help="Record requests/responses while running")] = False,
    env_file: Annotated[Path, typer.Option("--env-file", help="Path to .env file")] = Path(".env"),
) -> None:
    with _client(capture, env_file) as client:
        client.login()
        dashboard = client.get_course_dashboard(course_id)

    if json_output:
        console.print_json(json.dumps(dashboard.model_dump(mode="json")))
        return

    table = Table(title=f"{dashboard.title} grades")
    table.add_column("Assignment")
    table.add_column("Score")
    table.add_column("Released")
    table.add_column("Due")
    table.add_column("Late Due")
    for assignment in dashboard.assignments:
        score = "-"
        if assignment.score_earned is not None and assignment.score_possible is not None:
            score = f"{assignment.score_earned} / {assignment.score_possible}"
        elif assignment.status_text:
            score = assignment.status_text
        table.add_row(
            assignment.title,
            score,
            assignment.released_at.isoformat() if assignment.released_at else "",
            assignment.due_at.isoformat() if assignment.due_at else "",
            assignment.late_due_at.isoformat() if assignment.late_due_at else "",
        )
    console.print(table)


@app.command()
def submission(
    course_id: int,
    assignment_id: int,
    submission_id: int,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON instead of a table")] = False,
    capture: Annotated[bool, typer.Option("--capture/--no-capture", help="Record requests/responses while running")] = False,
    env_file: Annotated[Path, typer.Option("--env-file", help="Path to .env file")] = Path(".env"),
) -> None:
    with _client(capture, env_file) as client:
        client.login()
        detail = client.get_submission_detail(course_id, assignment_id, submission_id)

    if json_output:
        console.print_json(json.dumps(detail.model_dump(mode="json")))
        return

    console.print(f"[bold]{detail.title}[/bold] — score {detail.score or '-'} / {detail.total_points or '-'}")
    table = Table(title="Question breakdown")
    table.add_column("Question")
    table.add_column("Score")
    table.add_column("Weight")
    for question in detail.question_scores:
        table.add_row(question.numbered_title or question.title, str(question.score or "-"), str(question.weight or "-"))
    console.print(table)


@app.command()
def announcements(
    course_id: int,
    json_output: Annotated[bool, typer.Option("--json", help="Emit JSON instead of a table")] = False,
    capture: Annotated[bool, typer.Option("--capture/--no-capture", help="Record requests/responses while running")] = False,
    env_file: Annotated[Path, typer.Option("--env-file", help="Path to .env file")] = Path(".env"),
) -> None:
    with _client(capture, env_file) as client:
        client.login()
        result = client.get_announcements(course_id)

    if json_output:
        console.print_json(json.dumps(result.model_dump(mode="json")))
        return

    if not result.supported:
        console.print(f"Announcements route not supported for course {course_id}: {result.note}")
        raise typer.Exit(code=0)

    table = Table(title=f"Announcements for {course_id}")
    table.add_column("Announcement")
    for item in result.announcements:
        table.add_row(item)
    console.print(table)


@app.command("capture-session")
def capture_session(
    course_ids: Annotated[list[int] | None, typer.Argument(help="Optional course ids to limit the capture")] = None,
    include_submissions: Annotated[bool, typer.Option("--include-submissions/--no-include-submissions", help="Fetch each submission page + JSON")] = True,
    env_file: Annotated[Path, typer.Option("--env-file", help="Path to .env file")] = Path(".env"),
) -> None:
    capture_root = _capture_root()
    with GradescopeClient.from_env(env_file, capture_root=capture_root) as client:
        manifest = client.capture_session(course_ids=course_ids, include_submissions=include_submissions)
    console.print(f"Captured {manifest['course_count']} courses to {capture_root}")


if __name__ == "__main__":
    app()
