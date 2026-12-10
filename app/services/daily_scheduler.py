import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.db.session import SessionLocal
from app.models.entities import Challenge
from app.services.challenge_fallback import fallback_challenge
from app.services.challenge_generator import ChallengeGenerationError, generate_challenge
from app.services.challenge_persistence import save_challenge_draft
from app.services.challenge_publisher import publish_challenge

logger = logging.getLogger(__name__)

app_timezone = ZoneInfo(settings.timezone)
DAILY_CRON = "1 0 * * *"
DAILY_LOCK_NAMESPACE = 0x42514443  # BQDC: daily challenge advisory locks


def current_challenge_date() -> date:
    return datetime.now(app_timezone).date()


def _prepare_challenge(publish_date: date, *, allow_fallback: bool = False) -> dict[str, str]:
    with SessionLocal() as db:
        # Serialize generation for this date across workers. Commit or close releases the lock.
        db.execute(
            select(func.pg_advisory_xact_lock(DAILY_LOCK_NAMESPACE, publish_date.toordinal()))
        )
        by_date = select(Challenge).where(Challenge.publish_date == publish_date)
        existing = db.scalar(by_date)

        if existing is None:
            try:
                draft = generate_challenge(topic_hint="Everyday life", difficulty="beginner")
            except ChallengeGenerationError as exc:
                if not allow_fallback:
                    raise
                logger.warning(
                    "Gemini generation failed for %s (%s). Publishing a built-in challenge.",
                    publish_date,
                    getattr(exc.__cause__, "code", type(exc.__cause__ or exc).__name__),
                )
                draft = fallback_challenge(publish_date)
            try:
                challenge_id = save_challenge_draft(
                    db=db,
                    draft=draft,
                    concept_key=f"daily-{publish_date.isoformat()}",
                    publish_date=publish_date,
                )
            except IntegrityError as exc:
                # The standalone admin generator can insert without the scheduler lock.
                diagnostic = getattr(exc.orig, "diag", None)
                if getattr(diagnostic, "constraint_name", None) != "uq_challenge_publish_date":
                    raise
                existing = db.scalar(by_date)  # The draft service rolled back before raising.
                if existing is None:
                    raise
            else:
                return {
                    "status": "prepared",
                    "date": publish_date.isoformat(),
                    "challengeId": str(challenge_id),
                    "topic": draft.topic,
                }

        return {
            "status": "skipped",
            "date": publish_date.isoformat(),
            "reason": "A challenge already exists for this date.",
            "challengeId": str(existing.id),
        }


def _publish_challenge(publish_date: date) -> dict[str, str]:
    with SessionLocal() as db:
        challenge = db.scalar(
            select(Challenge)
            .where(Challenge.publish_date == publish_date, Challenge.status == "draft")
            .with_for_update()
        )
        if challenge is None:
            return {
                "status": "skipped",
                "date": publish_date.isoformat(),
                "reason": "No unpublished draft exists for today.",
            }

        publish_challenge(db, challenge.id, publish_date)
        return {
            "status": "published",
            "date": publish_date.isoformat(),
            "challengeId": str(challenge.id),
        }


def prepare_tomorrow_challenge() -> dict[str, str]:
    """Generate tomorrow's draft for the development admin endpoint."""
    try:
        tomorrow = current_challenge_date() + timedelta(days=1)
        return _prepare_challenge(tomorrow)
    except Exception:
        logger.exception("Failed to prepare tomorrow's challenge")
        return {"status": "error", "message": "Challenge preparation failed. Check server logs."}


def publish_today_challenge() -> dict[str, str]:
    """Publish today's existing draft for the development admin endpoint."""
    try:
        return _publish_challenge(current_challenge_date())
    except Exception:
        logger.exception("Failed to publish today's challenge")
        return {"status": "error", "message": "Challenge publication failed. Check server logs."}


def run_daily_challenge(publish_date: date | None = None) -> dict[str, str]:
    day = publish_date if publish_date is not None else current_challenge_date()
    _prepare_challenge(day, allow_fallback=True)
    result = _publish_challenge(day)
    logger.info("Daily challenge for %s: %s", day, result["status"])
    return result


def ensure_daily_challenge(day: date) -> bool:
    published_id = select(Challenge.id).where(
        Challenge.publish_date == day, Challenge.status == "published"
    )
    with SessionLocal() as db:
        if db.scalar(published_id) is not None:
            return True

    if run_daily_challenge(day)["status"] == "published":
        return True

    with SessionLocal() as db:
        return db.scalar(published_id) is not None


def start_daily_scheduler() -> BackgroundScheduler:
    scheduler = BackgroundScheduler(timezone=app_timezone)
    trigger = CronTrigger.from_crontab(DAILY_CRON, timezone=app_timezone)
    now = datetime.now(app_timezone)
    scheduler.add_job(
        run_daily_challenge,
        trigger,
        id="daily_challenge",
        next_run_time=trigger.get_next_fire_time(None, now),
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    first_run = trigger.get_next_fire_time(None, midnight)
    if first_run is not None and now > first_run:
        # Recover today's missed tick independently of the next midnight's cron job.
        scheduler.add_job(
            run_daily_challenge,
            "date",
            run_date=now,
            args=(now.date(),),
            id="daily_challenge_catchup",
            misfire_grace_time=3600,
        )
    scheduler.start()
    return scheduler
