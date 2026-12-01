import datetime
import json
import logging
import time

import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from CTFd.models import Challenges, Solves, Teams, Users, db
from CTFd.utils import get_config
from CTFd.utils.dates import isoformat
from CTFd.utils.modes import get_model
from CTFd.utils.scores import get_standings

from .models import AecAdminSetting, AecEvent, AecFirstBlood, AecTop3State

logger = logging.getLogger("admin_event_center")

# Advisory lock key for PostgreSQL serialization of Top 3 diffs
TOP3_LOCK_KEY = 94827103


def _get_standings_uncached(count=3, admin=False):
    """Call CTFd's exact get_standings logic bypassing the 60s memoize cache."""
    fn = getattr(get_standings, "__wrapped__", get_standings)
    return fn(count=count, admin=admin)


def _is_postgres():
    try:
        return db.engine.url.drivername.startswith("postgres")
    except Exception:
        return False


def _commit_internal():
    db.session.info["aec_internal"] = True
    try:
        db.session.commit()
    finally:
        db.session.info.pop("aec_internal", None)


def get_end_time_timestamp():
    raw_end = get_config("end")
    if raw_end is None or raw_end == "":
        return None
    try:
        val = int(raw_end)
        return val if val > 0 else None
    except (TypeError, ValueError):
        return None


def get_server_time_state():
    return {
        "end_time": get_end_time_timestamp(),
        "server_now": time.time(),
    }


def _get_earliest_valid_solve(challenge_id):
    Model = get_model()
    return (
        Solves.query.join(Model, Solves.account_id == Model.id)
        .filter(
            Solves.challenge_id == challenge_id,
            Model.banned == False,
            Model.hidden == False,
        )
        .order_by(Solves.date.asc(), Solves.id.asc())
        .first()
    )


def _record_first_blood_row(solve, challenge, account, solver_user):
    fb = AecFirstBlood(
        challenge_id=challenge.id,
        solve_id=solve.id,
        account_id=account.id,
        user_id=solve.user_id,
        team_id=solve.team_id,
        account_name=account.name,
        user_name=solver_user.name if solver_user else account.name,
        challenge_name=challenge.name,
        solved_at=solve.date or datetime.datetime.utcnow(),
    )
    with db.session.begin_nested():
        db.session.add(fb)
        db.session.flush()
    return fb


def bootstrap_initial_state():
    """Initialize Top 3 snapshot and backfill existing First Bloods without emitting alerts."""
    try:
        if _is_postgres():
            db.session.execute(sa.text(f"SELECT pg_advisory_xact_lock({TOP3_LOCK_KEY})"))

        # Backfill existing First Blood records silently so pre-existing challenges
        # never fire First Blood for their 2nd solver after plugin installation.
        existing_fb_chals = {
            cid for (cid,) in db.session.query(AecFirstBlood.challenge_id).all()
        }
        solved_chals = {
            cid for (cid,) in db.session.query(Solves.challenge_id).distinct().all()
        }
        missing_chals = solved_chals - existing_fb_chals
        for challenge_id in missing_chals:
            earliest = _get_earliest_valid_solve(challenge_id)
            if earliest is None:
                continue
            challenge = Challenges.query.filter_by(id=challenge_id).first()
            Model = get_model()
            account = Model.query.filter_by(id=earliest.account_id).first()
            solver_user = Users.query.filter_by(id=earliest.user_id).first()
            if challenge is None or account is None:
                continue
            try:
                _record_first_blood_row(earliest, challenge, account, solver_user)
            except IntegrityError:
                continue

        # Initialize Top 3 snapshot silently if not yet initialized
        state = AecTop3State.query.filter_by(id=1).first()
        if state is None:
            state = AecTop3State(id=1, initialized=False, top3_json="[]")
            db.session.add(state)

        if not state.initialized:
            standings = _get_standings_uncached(count=3, admin=False)
            current_top3 = [
                {
                    "rank": idx + 1,
                    "account_id": int(row.account_id),
                    "name": row.name,
                    "score": int(row.score or 0),
                }
                for idx, row in enumerate(standings)
            ]
            state.set_top3(current_top3)
            state.initialized = True

        _commit_internal()
    except Exception:
        db.session.rollback()
        logger.exception("Failed to bootstrap Admin Event Center state")


def process_new_solves(solve_ids):
    """Evaluate newly committed Solves for First Blood using CTFd's exact solve ordering."""
    if not solve_ids:
        return []

    created_events = []
    Model = get_model()
    user_mode = get_config("user_mode")

    for solve_id in solve_ids:
        try:
            solve = Solves.query.filter_by(id=solve_id).first()
            if solve is None:
                continue

            challenge = Challenges.query.filter_by(id=solve.challenge_id).first()
            if challenge is None:
                continue

            account_id = solve.team_id if user_mode == "teams" else solve.user_id
            if account_id is None:
                continue

            account = Model.query.filter_by(id=account_id).first()
            if account is None or account.hidden or account.banned:
                continue

            # Fast path: challenge already has a recorded First Blood
            if (
                AecFirstBlood.query.filter_by(challenge_id=challenge.id).first()
                is not None
            ):
                continue

            # Verify against CTFd's actual earliest valid solve for this challenge
            earliest = _get_earliest_valid_solve(challenge.id)
            if earliest is None:
                continue

            if earliest.id != solve.id:
                # A previous valid solve already existed before plugin tracking;
                # backfill silently without emitting an alert.
                earliest_acc = Model.query.filter_by(id=earliest.account_id).first()
                earliest_user = Users.query.filter_by(id=earliest.user_id).first()
                if earliest_acc is not None:
                    try:
                        _record_first_blood_row(
                            earliest, challenge, earliest_acc, earliest_user
                        )
                        _commit_internal()
                    except IntegrityError:
                        db.session.rollback()
                continue

            solver_user = Users.query.filter_by(id=solve.user_id).first()
            try:
                _record_first_blood_row(solve, challenge, account, solver_user)
            except IntegrityError:
                db.session.rollback()
                continue

            payload = {
                "title": "FIRST BLOOD",
                "challenge_id": challenge.id,
                "challenge_name": challenge.name,
                "challenge_category": challenge.category,
                "challenge_value": int(challenge.value or 0),
                "account_id": int(account.id),
                "account_name": account.name,
                "solver_user_id": int(solve.user_id) if solve.user_id else None,
                "solver_user_name": solver_user.name if solver_user else account.name,
                "user_mode": user_mode,
                "solve_id": solve.id,
                "solved_at": isoformat(solve.date),
            }
            ev = AecEvent(
                event_type="first_blood",
                subtype="first_blood",
                payload_json=json.dumps(payload),
            )
            db.session.add(ev)
            _commit_internal()
            created_events.append(ev.to_dict())
        except Exception:
            db.session.rollback()
            logger.exception("Error processing First Blood for solve_id=%s", solve_id)

    return created_events


def evaluate_top3_changes(emit_events=True):
    """Compare CTFd's real Top 3 standings against stored snapshot and emit entry alerts."""
    created_events = []
    try:
        if _is_postgres():
            db.session.execute(sa.text(f"SELECT pg_advisory_xact_lock({TOP3_LOCK_KEY})"))
            state = (
                AecTop3State.query.filter_by(id=1).with_for_update().first()
            )
        else:
            state = AecTop3State.query.filter_by(id=1).first()

        if state is None:
            state = AecTop3State(id=1, initialized=False, top3_json="[]")
            db.session.add(state)

        standings = _get_standings_uncached(count=3, admin=False)
        current_top3 = [
            {
                "rank": idx + 1,
                "account_id": int(row.account_id),
                "name": row.name,
                "score": int(row.score or 0),
            }
            for idx, row in enumerate(standings)
        ]

        if not state.initialized:
            state.set_top3(current_top3)
            state.initialized = True
            _commit_internal()
            return []

        prev_top3 = state.get_top3()
        prev_ids = {int(item["account_id"]) for item in prev_top3}

        rank_meta = {
            1: ("new_champion", "NEW CHAMPION"),
            2: ("top_2", "TOP 2 ACHIEVED"),
            3: ("top_3", "TOP 3 ACHIEVED"),
        }

        if emit_events:
            user_mode = get_config("user_mode")
            now_iso = isoformat(datetime.datetime.utcnow())
            for entry in current_top3:
                if entry["account_id"] not in prev_ids:
                    subtype, title = rank_meta[entry["rank"]]
                    payload = {
                        "title": title,
                        "rank": entry["rank"],
                        "account_id": entry["account_id"],
                        "account_name": entry["name"],
                        "score": entry["score"],
                        "user_mode": user_mode,
                        "achieved_at": now_iso,
                    }
                    ev = AecEvent(
                        event_type="top3_achievement",
                        subtype=subtype,
                        payload_json=json.dumps(payload),
                    )
                    db.session.add(ev)
                    created_events.append(ev)

            sb_ev = AecEvent(
                event_type="scoreboard_updated",
                subtype="standings",
                payload_json=json.dumps(
                    {"top3": current_top3, "updated_at": now_iso}
                ),
            )
            db.session.add(sb_ev)

        state.set_top3(current_top3)
        _commit_internal()
        return [ev.to_dict() for ev in created_events]
    except Exception:
        db.session.rollback()
        logger.exception("Error evaluating Top 3 changes")
        return []


def emit_end_time_update():
    """Emit a countdown config_updated event to all connected Admin clients."""
    try:
        state = get_server_time_state()
        ev = AecEvent(
            event_type="config_updated",
            subtype="end_time",
            payload_json=json.dumps(state),
        )
        db.session.add(ev)
        _commit_internal()
        return ev.to_dict()
    except Exception:
        db.session.rollback()
        logger.exception("Error emitting end_time update")
        return None


def sync_after_reset():
    """Clean stale First Blood records and re-baseline Top 3 silently after /admin/reset."""
    try:
        if _is_postgres():
            db.session.execute(sa.text(f"SELECT pg_advisory_xact_lock({TOP3_LOCK_KEY})"))

        # Remove First Blood records whose solve no longer exists
        valid_solve_ids = {sid for (sid,) in db.session.query(Solves.id).all()}
        for fb in AecFirstBlood.query.all():
            if fb.solve_id not in valid_solve_ids:
                db.session.delete(fb)
        _commit_internal()
        evaluate_top3_changes(emit_events=False)
    except Exception:
        db.session.rollback()
        logger.exception("Error syncing Admin Event Center after reset")


def get_admin_settings(user_id):
    setting = AecAdminSetting.query.filter_by(user_id=user_id).first()
    if setting is None:
        return AecAdminSetting.defaults()
    return setting.to_dict()


def update_admin_settings(user_id, data):
    setting = AecAdminSetting.query.filter_by(user_id=user_id).first()
    if setting is None:
        setting = AecAdminSetting(user_id=user_id)
        db.session.add(setting)

    for field in AecAdminSetting.SETTING_FIELDS:
        if field in data:
            val = data[field]
            if isinstance(val, str):
                val = val.strip().lower() in ("1", "true", "yes", "on")
            else:
                val = bool(val)
            setattr(setting, field, val)

    setting.updated_at = datetime.datetime.utcnow()
    _commit_internal()
    return setting.to_dict()


def get_latest_event_id():
    row = db.session.query(sa.func.max(AecEvent.id)).scalar()
    return int(row or 0)


def get_events_since(since_id, limit=50):
    events = (
        AecEvent.query.filter(AecEvent.id > int(since_id))
        .order_by(AecEvent.id.asc())
        .limit(limit)
        .all()
    )
    return [ev.to_dict() for ev in events]


def get_recent_events(limit=50, event_type=None):
    query = AecEvent.query.filter(
        AecEvent.event_type.notin_(("config_updated", "scoreboard_updated"))
    )
    if event_type:
        query = query.filter(AecEvent.event_type == event_type)
    events = query.order_by(AecEvent.id.desc()).limit(limit).all()
    return [ev.to_dict() for ev in events]


def get_scoreboard_version():
    row = (
        db.session.query(sa.func.max(AecEvent.id))
        .filter(AecEvent.event_type == "scoreboard_updated")
        .scalar()
    )
    return int(row or 0)
