import os
import unittest
from collections.abc import Iterator
from datetime import date, datetime, timedelta, timezone
from threading import Event
from unittest.mock import patch
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from google.genai.errors import ServerError
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

with patch.dict(os.environ, {
    "DATABASE_URL": "sqlite://",
    "GEMINI_API_KEY": "test-key",
    "GOOGLE_CLIENT_ID": "test-client",
    "SESSION_SECRET": "test-secret",
    "TIMEZONE": "Asia/Kolkata",
}):
    from app.db.session import Base, get_db
    from app.main import app
    from app.models.entities import Challenge, ChallengeWord, User, WordTranslation
    from app.services import challenge_generator, daily_scheduler
    from app.services.challenge_generator import LANGUAGE_CODES, ChallengeDraft


IST = ZoneInfo("Asia/Kolkata")
SCHEDULED_UTC = datetime(2026, 12, 9, 18, 31, tzinfo=timezone.utc)


class DailyScheduleTests(unittest.TestCase):
    def test_cron_fires_at_0001_in_configured_timezone(self) -> None:
        before_local_midnight = SCHEDULED_UTC - timedelta(minutes=2)
        with (
            patch.object(daily_scheduler, "datetime", wraps=datetime) as clock,
            patch.object(daily_scheduler, "BackgroundScheduler") as factory,
        ):
            clock.now.return_value = (SCHEDULED_UTC - timedelta(minutes=1)).astimezone(IST)
            scheduler = daily_scheduler.start_daily_scheduler()

        scheduler.start.assert_called_once_with()
        factory.assert_called_once_with(timezone=IST)
        args, options = scheduler.add_job.call_args
        self.assertIs(args[0], daily_scheduler.run_daily_challenge)
        self.assertEqual(options["max_instances"], 1)
        self.assertEqual(options["next_run_time"].astimezone(timezone.utc), SCHEDULED_UTC)
        scheduler.add_job.assert_called_once()
        first = args[1].get_next_fire_time(None, before_local_midnight)
        self.assertEqual(first.astimezone(timezone.utc), SCHEDULED_UTC)
        self.assertEqual(first.isoformat(), "2026-12-10T00:01:00+05:30")
        second = args[1].get_next_fire_time(first, first)
        self.assertEqual(second.isoformat(), "2026-12-11T00:01:00+05:30")

    def test_start_after_tick_catches_up_and_keeps_tomorrows_cron(self) -> None:
        now = (SCHEDULED_UTC + timedelta(hours=23, minutes=58)).astimezone(IST)
        with (
            patch.object(daily_scheduler, "datetime", wraps=datetime) as clock,
            patch.object(daily_scheduler, "BackgroundScheduler"),
        ):
            clock.now.return_value = now
            scheduler = daily_scheduler.start_daily_scheduler()

        cron, catchup = scheduler.add_job.call_args_list
        self.assertEqual(catchup.args, (daily_scheduler.run_daily_challenge, "date"))
        self.assertEqual(catchup.kwargs["run_date"], now)
        self.assertEqual(catchup.kwargs["args"], (date(2026, 12, 10),))
        next_tick = cron.args[1].get_next_fire_time(None, now)
        self.assertEqual(next_tick.isoformat(), "2026-12-11T00:01:00+05:30")


class DailyChallengeTests(unittest.TestCase):
    def setUp(self) -> None:
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        self.addCleanup(engine.dispose)
        # Fixture only: SQLite has the date constraint but no PostgreSQL advisory locks.
        with engine.connect() as connection:
            connection.connection.driver_connection.create_function(
                "pg_advisory_xact_lock", 2, lambda *_: None
            )
        Base.metadata.create_all(engine)
        self.sessions = sessionmaker(bind=engine, expire_on_commit=False)
        self.enterContext(patch.object(daily_scheduler, "SessionLocal", self.sessions))
        self.clock = self.enterContext(patch.object(daily_scheduler, "datetime", wraps=datetime))
        self.clock.now.side_effect = SCHEDULED_UTC.astimezone
        self.generate = self.enterContext(patch.object(daily_scheduler, "generate_challenge"))
        self.generate.return_value = ChallengeDraft.model_validate({
            "topic": "Everyday life",
            "words": [
                {
                    "english_word": word,
                    "english_meaning": word,
                    "translations": {lang: {"translated_word": word} for lang in LANGUAGE_CODES},
                }
                for word in ("cup", "water", "drink")
            ],
        })

    def test_repeat_run_publishes_only_one_challenge_for_local_date(self) -> None:
        first = daily_scheduler.run_daily_challenge()
        second = daily_scheduler.run_daily_challenge()

        self.assertEqual(first["status"], "published")
        self.assertEqual(second["status"], "skipped")
        self.assertEqual(first["date"], "2026-12-10")
        self.clock.now.assert_called_with(IST)
        self.generate.assert_called_once()
        with self.sessions() as db:
            challenge = db.scalars(select(Challenge)).one()
            self.assertEqual(challenge.publish_date, date(2026, 12, 10))
            self.assertEqual(challenge.concept_key, "daily-2026-12-10")
            self.assertEqual(challenge.status, "published")
            self.assertEqual(str(challenge.id), first["challengeId"])
            self.assertEqual(db.scalar(select(func.count()).select_from(ChallengeWord)), 3)
            self.assertEqual(db.scalar(select(func.count()).select_from(WordTranslation)), 15)

    def test_retry_after_publish_failure_reuses_persisted_draft(self) -> None:
        with patch.object(daily_scheduler, "publish_challenge", side_effect=RuntimeError("test failure")):
            with self.assertRaisesRegex(RuntimeError, "test failure"):
                daily_scheduler.run_daily_challenge()
        with self.sessions() as db:
            draft = db.scalars(select(Challenge)).one()
            self.assertEqual(draft.status, "draft")

        result = daily_scheduler.run_daily_challenge()
        self.assertEqual(result["status"], "published")
        self.assertEqual(result["challengeId"], str(draft.id))
        self.generate.assert_called_once()

    def test_manual_prepare_and_publish_use_the_dates_on_each_side_of_midnight(self) -> None:
        before_local_midnight = SCHEDULED_UTC - timedelta(minutes=2)
        self.clock.now.side_effect = before_local_midnight.astimezone
        draft = daily_scheduler.prepare_tomorrow_challenge()
        self.assertEqual(draft["status"], "prepared")
        self.assertEqual(draft["date"], "2026-12-10")
        self.assertEqual(daily_scheduler.publish_today_challenge()["status"], "skipped")

        self.clock.now.side_effect = SCHEDULED_UTC.astimezone
        result = daily_scheduler.publish_today_challenge()
        self.assertEqual(result["status"], "published")
        self.assertEqual(result["challengeId"], draft["challengeId"])
        self.generate.assert_called_once()

    def test_challenge_request_publishes_fallback_on_gemini_503(self) -> None:
        self.generate.side_effect = challenge_generator.generate_challenge
        with (
            patch.object(challenge_generator.genai, "Client") as gemini,
            self.assertLogs(daily_scheduler.logger, "WARNING") as logs,
            self._request_client() as client,
        ):
            gemini.return_value.__enter__.return_value.models.generate_content.side_effect = (
                ServerError(503, {"error": {"code": 503, "status": "UNAVAILABLE"}}, None)
            )
            response = client.get("/api/challenges/today?language=hi")
            self.assertEqual(response.status_code, 200, response.text)
            challenge = response.json()
            self.assertEqual(challenge["date"], "2026-12-10")
            self.assertEqual(len(challenge["words"]), 3)
            self.assertIn("503", logs.output[0])
            for language in LANGUAGE_CODES:
                replay = client.get(f"/api/challenges/today?language={language}").json()
                self.assertEqual(replay["id"], challenge["id"])
                self.assertEqual(len(replay["words"]), 3)
                self.assertTrue(all(word["translatedWord"] for word in replay["words"]))
            gemini.assert_called_once()

    def test_unrelated_request_starts_generation_without_waiting(self) -> None:
        started = Event()
        release = Event()

        def generate(*, topic_hint: str, difficulty: str) -> ChallengeDraft:
            started.set()
            if not release.wait(timeout=5):
                raise AssertionError("Health request did not return during generation")
            return self.generate.return_value

        self.generate.side_effect = generate
        with self._request_client() as client:
            try:
                self.assertEqual(client.get("/health").status_code, 200)
                self.assertTrue(started.wait(timeout=5))
            finally:
                release.set()
            response = client.get("/api/challenges/today")
            self.assertEqual(response.status_code, 200, response.text)
        self.generate.assert_called_once()

    def test_progress_request_waits_for_todays_challenge(self) -> None:
        with self.sessions.begin() as db:
            user = User(google_sub="test-user", email="test@example.com")
            db.add(user)
            db.flush()
            user_id = user.id

        with (
            patch.object(daily_scheduler.settings, "app_env", "development"),
            self._request_client() as client,
        ):
            progress = client.get("/api/progress/today", params={"user_id": str(user_id)})
            challenge = client.get("/api/challenges/today")
            self.assertEqual(progress.status_code, 200, progress.text)
            self.assertEqual(challenge.status_code, 200, challenge.text)
            self.assertEqual(progress.json()["challengeId"], challenge.json()["id"])
        self.generate.assert_called_once()

    def _request_client(self) -> TestClient:
        def test_db() -> Iterator[Session]:
            with self.sessions() as db:
                yield db

        self.enterContext(patch.dict(app.dependency_overrides, {get_db: test_db}))
        self.enterContext(patch("app.main.start_daily_scheduler"))
        return TestClient(app)
