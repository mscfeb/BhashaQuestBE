# CONTEXT

Bhasha Quest serves daily multilingual speaking challenges, scores audio with Gemini, and tracks progress and leaderboards.

## Stack

- Backend: Python (unpinned), FastAPI/Uvicorn (API 0.1.0), Pydantic Settings, APScheduler, Google GenAI/Auth, PyJWT.
- DB: PostgreSQL/psycopg, SQLAlchemy >=2.0, Alembic. Other backend deps unpinned.
- Frontend: React 19, Vite 8, Tailwind 4, React Router 7. Vercel SPA config. Backend host unspecified.

## Map

```text
backend/
├─ app/main.py           # ASGI, CORS, lifespan, health
├─ app/api/routes/       # auth, challenges, submissions, progress, admin
├─ app/core/config.py    # settings
├─ app/db/session.py     # engine, Base, sessions
├─ app/models/entities.py
├─ app/services/         # generation, persistence, publishing, scheduler
├─ migrations/versions/
├─ alembic.ini
├─ requirements.txt
└─ tests/                # scheduler regression tests
../frontend/             # separate repo, src/services/ for API contracts
```

## Conventions & Env

- Python `snake_case`, classes `PascalCase`, `snake_case` tables, UUID IDs. `/api/...` routers, Pydantic validation, synchronous DB sessions.
- Google ID token → JWT HttpOnly cookie. Scheduler in `app.state.daily_scheduler`. Challenge dates use configured time zone, timestamps use UTC.
- Daily challenge: `1 0 * * *` in `TIMEZONE` (default `Asia/Kolkata`), startup/request catch-up, PostgreSQL date lock + unique date constraint. Gemini generation errors use built-in multilingual challenges.
- Backend required: `DATABASE_URL`, `GEMINI_API_KEY`, `GOOGLE_CLIENT_ID`, `SESSION_SECRET` (missing from `.env.example`).
- Backend defaults: `APP_NAME`, `APP_ENV`, `GEMINI_MODEL`, `TIMEZONE`, `FRONTEND_ORIGIN`, `SESSION_COOKIE_SECURE`.
- Frontend: `VITE_API_BASE_URL`, `VITE_GOOGLE_CLIENT_ID`.
