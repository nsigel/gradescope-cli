# gradescope-cli

Unofficial Gradescope API client and CLI.

## Layout

- `src/gradescope_api` — login flow, parsers, capture recorder, high-level client
- `src/gradescope_cli` — Typer CLI that wraps the API package

## Auth

Create a local `.env` file:

```env
GRADESCOPE_EMAIL=you@example.com
GRADESCOPE_PASSWORD=your-password
```

`.env` and raw captures are gitignored.

## Commands

```bash
gradescope login
gradescope status
gradescope logout

gradescope courses
gradescope grades 1206325
gradescope submission 1206325 7893009 400858113
gradescope announcements 1206325
gradescope capture-session
```

## Session persistence

A login session is persisted at `~/.config/gradescope-cli/session.json`, and reused by subsequent commands.

## Capture preservation

`gradescope capture-session` writes every request/response used by the client to `captures/raw/<timestamp>/`, including a manifest and cookie snapshot, so the live session can be inspected later.

## Tests

```bash
uv run pytest
```

Live smoke coverage is included in `tests/test_live.py` and runs when `.env` is present.
