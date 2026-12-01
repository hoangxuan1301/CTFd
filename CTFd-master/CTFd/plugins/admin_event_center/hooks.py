import logging

from flask import current_app, g, has_app_context, has_request_context, request
from sqlalchemy import event
from sqlalchemy.orm import Session

from CTFd.models import Solves

from .services import (
    emit_end_time_update,
    evaluate_top3_changes,
    process_new_solves,
    sync_after_reset,
)

logger = logging.getLogger("admin_event_center")

_SA_LISTENERS_REGISTERED = False

SCOREBOARD_MUTATION_ENDPOINTS = {
    "api.challenges_challenge_attempt",
    "api.submissions_submissions_list",
    "api.submissions_submission",
    "api.awards_award_list",
    "api.awards_award",
    "api.challenges_challenge",
    "api.teams_team_public",
    "api.teams_team_members",
    "api.teams_team_private_members",
    "api.users_user_public",
    "teams.join",
}

CONFIG_MUTATION_ENDPOINTS = {
    "api.configs_config_list",
    "api.configs_config",
    "admin.plugin",
}


def _is_plugin_active():
    return has_app_context() and bool(getattr(current_app, "_aec_enabled", False))


def _register_sqlalchemy_listeners():
    global _SA_LISTENERS_REGISTERED
    if _SA_LISTENERS_REGISTERED:
        return

    # Bước 1: Đánh dấu các đối tượng Solves mới ngay khi chúng được flush
    @event.listens_for(Session, "after_flush")
    def _track_new_solves(session, flush_context):
        if not _is_plugin_active():
            return
        if session.info.get("aec_internal"):
            return

        # Lưu trữ chính đối tượng (chưa có ID) vào session info
        pending_objects = session.info.setdefault("aec_pending_solve_objects", [])
        for obj in session.new:
            if isinstance(obj, Solves) and obj not in pending_objects:
                pending_objects.append(obj)

    @event.listens_for(Session, "after_rollback")
    def _clear_on_rollback(session):
        session.info.pop("aec_pending_solve_objects", None)

    # Bước 2: Lấy ID thật sau khi commit thành công
    @event.listens_for(Session, "after_commit")
    def _handle_committed_solves(session):
        pending_objects = session.info.pop("aec_pending_solve_objects", None)
        if not pending_objects or not _is_plugin_active():
            return
        if session.info.get("aec_internal") or session.info.get("aec_processing"):
            return

        # Bây giờ đối tượng đã được commit, obj.id đã có giá trị
        solve_ids = [obj.id for obj in pending_objects if getattr(obj, "id", None) is not None]
        
        if not solve_ids:
            return

        if has_request_context():
            req_solves = getattr(g, "aec_pending_solve_ids", None)
            if req_solves is None:
                req_solves = []
                g.aec_pending_solve_ids = req_solves
            for sid in solve_ids:
                if sid not in req_solves:
                    req_solves.append(sid)
        else:
            # Direct non-HTTP execution (e.g., CLI or unit tests calling solve() directly)
            session.info["aec_processing"] = True
            try:
                process_new_solves(solve_ids)
                evaluate_top3_changes(emit_events=True)
            except Exception:
                logger.exception("Error processing non-HTTP solve hook")
            finally:
                session.info.pop("aec_processing", None)

    _SA_LISTENERS_REGISTERED = True


def register_hooks(app):
    app._aec_enabled = True
    _register_sqlalchemy_listeners()

    @app.after_request
    def _aec_after_request(response):
        if not getattr(current_app, "_aec_enabled", False):
            return response

        try:
            endpoint = request.endpoint or ""
            pending_solves = getattr(g, "aec_pending_solve_ids", None) or []

            # Skip processing if request failed with 4xx/5xx unless a solve actually committed
            is_success = 200 <= response.status_code < 400
            is_mutation = request.method in ("POST", "PATCH", "PUT", "DELETE")

            if pending_solves:
                process_new_solves(pending_solves)
                g.aec_pending_solve_ids = []

            if is_success and is_mutation:
                if endpoint in ("admin.reset", "admin.import_csv"):
                    sync_after_reset()
                elif pending_solves or endpoint in SCOREBOARD_MUTATION_ENDPOINTS:
                    evaluate_top3_changes(emit_events=True)

                if endpoint in CONFIG_MUTATION_ENDPOINTS:
                    should_emit_end = False
                    if endpoint == "api.configs_config":
                        cfg_key = (request.view_args or {}).get("config_key")
                        if cfg_key == "end":
                            should_emit_end = True
                        elif cfg_key in ("freeze", "user_mode"):
                            evaluate_top3_changes(emit_events=False)
                    elif endpoint == "api.configs_config_list":
                        payload = request.get_json(silent=True) or {}
                        if "end" in payload:
                            should_emit_end = True
                        if "freeze" in payload or "user_mode" in payload:
                            evaluate_top3_changes(emit_events=False)
                    if should_emit_end:
                        emit_end_time_update()
        except Exception:
            logger.exception("Unhandled error in Admin Event Center after_request hook")

        return response
