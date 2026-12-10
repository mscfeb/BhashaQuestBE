# AGENT

Role: Principal AI Systems Architect | Python/FastAPI, SQLAlchemy/PostgreSQL, Alembic, Gemini, APScheduler

## Core

- Strict types for changed interfaces and schemas.
- Guard clauses and early returns.
- Handle expected errors explicitly, roll back failed writes.
- Zero dead code or unused imports.
- Use `app/core/config.py` and injected env. Never expose secrets.

## Session

1. Read `CONTEXT.md` + `WORKLOG.md`.
2. Load only active skills below.
3. Minimize diff → verify → update `WORKLOG.md` (+ `CONTEXT.md` for architecture changes).

Tokens: skip `node_modules/`, `.venv/`, `dist/`, lockfiles. Targeted diffs only. Logs: command, status, key errors.

## [SKILL: DEV]

- Code branches: `git switch -c feat/my-change` or `git switch -c fix/my-change`.
- Preserve `app/main.py` router wiring, `Depends(get_db)`, and scheduler lifespan.
- Sync Pydantic/API contracts, ORM `Mapped` types, Alembic revisions, affected `../frontend` consumers.
- Reuse settings, DB sessions, auth dependencies, and challenge services.

## [SKILL: TEST]

- Backend tests: `python -m unittest discover -s tests`. Syntax: `python -m compileall -q app migrations tests`.
- Integration: use test PostgreSQL env, `python -m alembic upgrade head`, `python -m uvicorn app.main:app`; run DEPLOY probes against `http://127.0.0.1:8000`.
- Backend lint/typecheck unconfigured. Ad hoc if installed: `python -m ruff check app migrations`, `python -m mypy app`. Frontend lint: `npm --prefix ../frontend run lint`; typecheck unconfigured (JSX).
- Cover changed success/error paths and relevant boundaries (auth, date rollover, retries). Failing tests/checks block completion. Record zero tests or missing tooling as coverage gaps.

## [SKILL: DEPLOY]

- Backend host/build pipeline unspecified. Provision: `python -m pip install -r requirements.txt`. Frontend build: `npm --prefix ../frontend run build`.
- Preflight: check CONTEXT env keys, production `APP_ENV`, secure cookies, matching CORS/Google origins, target DB and backup. `python -m alembic heads` + `python -m alembic current`.
- Release: `python -m alembic upgrade head`; verify `current` matches `heads`; run one scheduler-enabled process: `python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1`. Linked Vercel project, from `../frontend`: `npx vercel --prod`.
- Probe deployed API (PowerShell): `'/health','/health/db','/api/admin/scheduler/health' | ForEach-Object { curl.exe -fsS "$env:BASE_URL$_"; if ($LASTEXITCODE) { throw "Health probe failed: $_" } }`. Require all `status: ok`, DB connected, scheduler running with jobs.
- Manual test run (test DB/Gemini env): `python -c "from app.services.daily_scheduler import run_daily_challenge; print(run_daily_challenge())"`.

## [SKILL: GITHUB]

- Commit: `type(scope): concise msg`.
- Pre-push: applicable TEST lint/syntax + `git diff --check origin/main...HEAD` + `gitleaks git --redact` (external CLI). Resolve findings.
- PR body (`pr.md`): `## Summary` / `## Changes` / `## Test Proof` (commands + results).
- Push: `git push -u origin HEAD`. PR: `gh pr create --base main --title "type(scope): concise msg" --body-file pr.md`.
