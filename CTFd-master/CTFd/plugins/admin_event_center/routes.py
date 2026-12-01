import functools
import json
import os
import time

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)

from CTFd.models import db
from CTFd.utils.user import authed, get_current_user, is_admin

from .services import (
    _get_standings_uncached,
    get_admin_settings,
    get_events_since,
    get_latest_event_id,
    get_recent_events,
    get_scoreboard_version,
    get_server_time_state,
    update_admin_settings,
)

PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
ASSETS_DIR = os.path.join(PLUGIN_DIR, "assets")
PUBLIC_ASSETS_DIR = os.path.join(ASSETS_DIR, "public")

aec_bp = Blueprint(
    "admin_event_center",
    __name__,
    url_prefix="/admin/event-center",
    template_folder="templates",
)

public_theme_bp = Blueprint(
    "aec_public_theme",
    __name__,
    url_prefix="/platform-theme",
)


@public_theme_bp.route("/assets/<path:filename>", methods=["GET"])
def public_theme_assets(filename):
    response = send_from_directory(PUBLIC_ASSETS_DIR, filename)
    response.headers["Cache-Control"] = "public, max-age=300"
    return response


@public_theme_bp.route("/scoreboard-version", methods=["GET"])
def public_scoreboard_version():
    return jsonify({"success": True, "version": get_scoreboard_version()})


def admin_api_only(f):
    """Strictly require Admin role and return 403 Forbidden for players/anonymous."""

    @functools.wraps(f)
    def wrapper(*args, **kwargs):
        if not is_admin():
            abort(403)
        return f(*args, **kwargs)

    return wrapper


def admin_page_only(f):
    """Require Admin role for HTML views; return 403 to players, redirect anon to login."""

    @functools.wraps(f)
    def wrapper(*args, **kwargs):
        if not authed():
            return redirect(url_for("auth.login", next=request.full_path))
        if not is_admin():
            abort(403)
        return f(*args, **kwargs)

    return wrapper


def _sleep(seconds):
    try:
        import gevent

        gevent.sleep(seconds)
    except Exception:
        time.sleep(seconds)


@aec_bp.route("", methods=["GET"])
@aec_bp.route("/", methods=["GET"])
@admin_page_only
def dashboard():
    user = get_current_user()
    settings = get_admin_settings(user.id)
    time_state = get_server_time_state()
    recent_events = get_recent_events(limit=50)
    top3 = [
        {
            "rank": idx + 1,
            "account_id": int(row.account_id),
            "name": row.name,
            "score": int(row.score or 0),
        }
        for idx, row in enumerate(_get_standings_uncached(count=3, admin=False))
    ]
    return render_template(
        "admin_event_center/dashboard.html",
        settings=settings,
        time_state=time_state,
        recent_events=recent_events,
        top3=top3,
        latest_event_id=get_latest_event_id(),
    )


@aec_bp.route("/assets/<path:filename>", methods=["GET"])
@admin_api_only
def protected_assets(filename):
    response = send_from_directory(ASSETS_DIR, filename)
    response.headers["Cache-Control"] = "private, max-age=300"
    return response


@aec_bp.route("/api/state", methods=["GET"])
@admin_api_only
def api_state():
    user = get_current_user()
    time_state = get_server_time_state()
    top3 = [
        {
            "rank": idx + 1,
            "account_id": int(row.account_id),
            "name": row.name,
            "score": int(row.score or 0),
        }
        for idx, row in enumerate(_get_standings_uncached(count=3, admin=False))
    ]
    return jsonify(
        {
            "success": True,
            "data": {
                "latest_event_id": get_latest_event_id(),
                "server_now": time_state["server_now"],
                "end_time": time_state["end_time"],
                "settings": get_admin_settings(user.id),
                "top3": top3,
                "recent_events": get_recent_events(limit=30),
            },
        }
    )


@aec_bp.route("/api/events", methods=["GET"])
@admin_api_only
def api_events():
    since_id_raw = request.args.get("since_id")
    time_state = get_server_time_state()
    if since_id_raw is not None:
        try:
            since_id = int(since_id_raw)
        except (TypeError, ValueError):
            return jsonify({"success": False, "errors": {"since_id": ["Invalid integer"]}}), 400
        events = get_events_since(since_id=since_id, limit=50)
        return jsonify(
            {
                "success": True,
                "data": events,
                "latest_event_id": events[-1]["id"] if events else get_latest_event_id(),
                "server_now": time_state["server_now"],
                "end_time": time_state["end_time"],
            }
        )

    event_type = request.args.get("type") or None
    try:
        limit = max(1, min(int(request.args.get("limit", 50)), 200))
    except (TypeError, ValueError):
        limit = 50

    return jsonify(
        {
            "success": True,
            "data": get_recent_events(limit=limit, event_type=event_type),
            "latest_event_id": get_latest_event_id(),
        }
    )


@aec_bp.route("/api/settings", methods=["GET", "PUT", "PATCH", "POST"])
@admin_api_only
def api_settings():
    user = get_current_user()
    if request.method == "GET":
        return jsonify({"success": True, "data": get_admin_settings(user.id)})

    data = request.get_json(silent=True)
    if data is None or not isinstance(data, dict):
        return jsonify({"success": False, "errors": {"": ["Invalid JSON payload"]}}), 400

    updated = update_admin_settings(user.id, data)
    return jsonify({"success": True, "data": updated})


@aec_bp.route("/api/standings", methods=["GET"])
@admin_api_only
def api_standings():
    rows = _get_standings_uncached(count=None, admin=True)
    standings = [
        {
            "rank": idx + 1,
            "account_id": int(row.account_id),
            "name": row.name,
            "score": int(row.score or 0),
            "hidden": bool(row.hidden),
            "banned": bool(row.banned),
        }
        for idx, row in enumerate(rows)
    ]
    return jsonify({"success": True, "data": standings})


def _format_sse(data_dict, event_name=None, event_id=None):
    lines = []
    if event_id is not None:
        lines.append(f"id: {event_id}")
    if event_name:
        lines.append(f"event: {event_name}")
    lines.append(f"data: {json.dumps(data_dict)}")
    return "\n".join(lines) + "\n\n"


@aec_bp.route("/stream", methods=["GET"])
@admin_api_only
def stream():
    raw_since = request.headers.get("Last-Event-ID") or request.args.get("since_id")
    if raw_since is not None:
        try:
            start_cursor = int(raw_since)
        except (TypeError, ValueError):
            start_cursor = get_latest_event_id()
    else:
        start_cursor = get_latest_event_id()

    once = request.args.get("once") == "1"
    force_loop = request.args.get("once") == "0"
    testing_mode = bool(current_app.config.get("TESTING", False))
    app = current_app._get_current_object()

    def event_stream():
        cursor = start_cursor
        ticks = 0
        try:
            with app.app_context():
                ready_payload = {
                    "latest_event_id": cursor,
                    **get_server_time_state(),
                }
                db.session.remove()
            yield _format_sse(ready_payload, event_name="ready")

            while True:
                with app.app_context():
                    events = get_events_since(since_id=cursor, limit=25)
                    db.session.remove()

                for ev in events:
                    cursor = ev["id"]
                    yield _format_sse(
                        ev,
                        event_name=ev["event_type"],
                        event_id=ev["id"],
                    )

                if once or (testing_mode and not force_loop):
                    break

                ticks += 1
                if ticks % 10 == 0:
                    with app.app_context():
                        ping_payload = get_server_time_state()
                        db.session.remove()
                    yield _format_sse(ping_payload, event_name="ping")

                _sleep(1.5)
        except GeneratorExit:
            pass

    db.session.remove()
    headers = {
        "Cache-Control": "no-cache, no-transform",
        "X-Accel-Buffering": "no",
    }
    return Response(event_stream(), mimetype="text/event-stream", headers=headers)
