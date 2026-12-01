import json
import time

from CTFd.models import Admins, Solves, db
from CTFd.utils import set_config
from tests.helpers import (
    create_ctfd,
    destroy_ctfd,
    gen_award,
    gen_challenge,
    gen_flag,
    gen_team,
    gen_user,
    login_as_user,
)


def _submit_flag(client, challenge_id, flag="flag"):
    return client.post(
        "/api/v1/challenges/attempt",
        json={"challenge_id": challenge_id, "submission": flag},
    )


def _create_second_admin(app, name="admin2", email="admin2@examplectf.com", password="password2"):
    with app.app_context():
        admin2 = Admins(
            name=name,
            email=email,
            password=password,
            type="admin",
            hidden=True,
        )
        db.session.add(admin2)
        db.session.commit()
        return admin2.id


def test_security_and_player_isolation():
    app = create_ctfd(enable_plugins=True)
    try:
        with app.app_context():
            gen_user(db, name="player1", email="player1@examplectf.com", password="password")

        # 1. Anonymous user blocked on API, SSE, and static assets (403); HTML redirects to login
        with app.test_client() as anon:
            for path in (
                "/admin/event-center/api/state",
                "/admin/event-center/api/events",
                "/admin/event-center/api/settings",
                "/admin/event-center/stream?once=1",
                "/admin/event-center/assets/js/event_center.js",
                "/admin/event-center/assets/css/event_center.css",
                "/admin/event-center/assets/sounds/first_blood.mp3",
                "/admin/event-center/assets/sounds/top3_alert.mp3",
                "/admin/event-center/assets/animations/first_blood.mp4",
                "/admin/event-center/assets/animations/top3_alert.mp4",
                "/admin/event-center/assets/animations/dashboard_banner.mp4",
            ):
                r = anon.get(path)
                assert r.status_code == 403, f"Expected 403 for anon on {path}, got {r.status_code}"

            r_html = anon.get("/admin/event-center", follow_redirects=False)
            assert r_html.status_code == 302

        # 2. Logged-in regular player blocked (403) on ALL plugin routes and sees NO assets in player pages
        player_client = login_as_user(app, name="player1", password="password")
        for path in (
            "/admin/event-center",
            "/admin/event-center/api/state",
            "/admin/event-center/api/events",
            "/admin/event-center/api/settings",
            "/admin/event-center/stream?once=1",
            "/admin/event-center/assets/js/event_center.js",
            "/admin/event-center/assets/css/event_center.css",
            "/admin/event-center/assets/sounds/first_blood.mp3",
            "/admin/event-center/assets/sounds/top3_alert.mp3",
            "/admin/event-center/assets/animations/first_blood.mp4",
            "/admin/event-center/assets/animations/top3_alert.mp4",
            "/admin/event-center/assets/animations/dashboard_banner.mp4",
        ):
            r = player_client.get(path)
            assert r.status_code == 403, f"Expected 403 for player on {path}, got {r.status_code}"

        r_put = player_client.put("/admin/event-center/api/settings", json={"fb_sound": False})
        assert r_put.status_code == 403

        for public_path in ("/", "/challenges", "/scoreboard"):
            r_pub = player_client.get(public_path)
            html = r_pub.get_data(as_text=True)
            assert "event_center.js" not in html
            assert "event_center.css" not in html

        # 3. Admin has full access and sees scripts/styles/menu
        admin_client = login_as_user(app, name="admin", password="password")
        r_dash = admin_client.get("/admin/event-center")
        assert r_dash.status_code == 200
        dash_html = r_dash.get_data(as_text=True)
        assert "Admin Event Center" in dash_html
        assert "/admin/event-center/assets/js/event_center.js" in dash_html
        assert "/admin/event-center/assets/css/event_center.css" in dash_html

        r_stats = admin_client.get("/admin/statistics")
        assert r_stats.status_code == 200
        assert "/admin/event-center/assets/js/event_center.js" in r_stats.get_data(as_text=True)

        r_js = admin_client.get("/admin/event-center/assets/js/event_center.js")
        assert r_js.status_code == 200
        r_mp3 = admin_client.get("/admin/event-center/assets/sounds/first_blood.mp3")
        assert r_mp3.status_code == 200
        assert len(r_mp3.data) > 100

        # Live standings API is admin-only; public scoreboard-version exposes only integer version
        r_std_player = player_client.get("/admin/event-center/api/standings")
        assert r_std_player.status_code == 403
        r_std_admin = admin_client.get("/admin/event-center/api/standings")
        assert r_std_admin.status_code == 200
        r_ver = player_client.get("/platform-theme/scoreboard-version")
        assert r_ver.status_code == 200
        assert set(r_ver.get_json().keys()) == {"success", "version"}
    finally:
        destroy_ctfd(app)


def test_first_blood_users_and_teams_and_reload_dedup():
    app = create_ctfd(enable_plugins=True)
    try:
        with app.app_context():
            c1 = gen_challenge(db, name="Warmup Pwn", value=100, category="Pwn")
            c2 = gen_challenge(db, name="Crypto Intro", value=200, category="Crypto")
            gen_flag(db, challenge_id=c1.id, content="flag1")
            gen_flag(db, challenge_id=c2.id, content="flag2")
            gen_user(db, name="alice", email="alice@examplectf.com", password="password")
            gen_user(db, name="bob", email="bob@examplectf.com", password="password")
            c1_id, c2_id = c1.id, c2.id

        admin_client = login_as_user(app, name="admin", password="password")
        initial_state = admin_client.get("/admin/event-center/api/state").get_json()["data"]
        cursor = initial_state["latest_event_id"]

        # Hidden admin solving c1 must NOT trigger First Blood
        assert _submit_flag(admin_client, c1_id, "flag1").get_json()["data"]["status"] == "correct"
        ev_after_admin = admin_client.get(f"/admin/event-center/api/events?since_id={cursor}").get_json()["data"]
        assert [e for e in ev_after_admin if e["event_type"] == "first_blood"] == []

        # Alice solves c1 -> First Blood for c1
        alice = login_as_user(app, name="alice", password="password")
        assert _submit_flag(alice, c1_id, "flag1").get_json()["data"]["status"] == "correct"

        # Bob solves c1 -> NOT a First Blood
        bob = login_as_user(app, name="bob", password="password")
        assert _submit_flag(bob, c1_id, "flag1").get_json()["data"]["status"] == "correct"

        # Bob solves c2 -> independent First Blood for c2
        assert _submit_flag(bob, c2_id, "flag2").get_json()["data"]["status"] == "correct"

        res = admin_client.get(f"/admin/event-center/api/events?since_id={cursor}").get_json()
        fb_events = [e for e in res["data"] if e["event_type"] == "first_blood"]
        assert len(fb_events) == 2

        assert fb_events[0]["payload"]["title"] == "FIRST BLOOD"
        assert fb_events[0]["payload"]["account_name"] == "alice"
        assert fb_events[0]["payload"]["challenge_name"] == "Warmup Pwn"
        assert fb_events[0]["payload"]["solved_at"]

        assert fb_events[1]["payload"]["account_name"] == "bob"
        assert fb_events[1]["payload"]["challenge_name"] == "Crypto Intro"

        # Simulate page reload: state returns latest_event_id; polling from it returns 0 duplicates
        reload_state = admin_client.get("/admin/event-center/api/state").get_json()["data"]
        new_cursor = reload_state["latest_event_id"]
        assert new_cursor >= fb_events[-1]["id"]
        after_reload = admin_client.get(f"/admin/event-center/api/events?since_id={new_cursor}").get_json()["data"]
        assert after_reload == []
    finally:
        destroy_ctfd(app)

    # Also test Teams mode
    app_teams = create_ctfd(enable_plugins=True, user_mode="teams")
    try:
        with app_teams.app_context():
            c1 = gen_challenge(db, name="TeamWeb", value=300, category="Web")
            gen_flag(db, challenge_id=c1.id, content="teamflag")
            t1 = gen_team(db, name="RedWolves", email="rw@examplectf.com", password="password", member_count=1)
            t2 = gen_team(db, name="BlueFoxes", email="bf@examplectf.com", password="password", member_count=1)
            m1_name = t1.members[0].name
            m2_name = t2.members[0].name
            c1_id = c1.id

        admin_client = login_as_user(app_teams, name="admin", password="password")
        cursor = admin_client.get("/admin/event-center/api/state").get_json()["data"]["latest_event_id"]

        u1_client = login_as_user(app_teams, name=m1_name, password="password")
        u2_client = login_as_user(app_teams, name=m2_name, password="password")

        assert _submit_flag(u1_client, c1_id, "teamflag").get_json()["data"]["status"] == "correct"
        assert _submit_flag(u2_client, c1_id, "teamflag").get_json()["data"]["status"] == "correct"

        events = admin_client.get(f"/admin/event-center/api/events?since_id={cursor}").get_json()["data"]
        fb = [e for e in events if e["event_type"] == "first_blood"]
        assert len(fb) == 1
        assert fb[0]["payload"]["account_name"] == "RedWolves"
        assert fb[0]["payload"]["solver_user_name"] == m1_name
    finally:
        destroy_ctfd(app_teams)


def test_top3_all_transitions_and_tiebreak():
    app = create_ctfd(enable_plugins=True)
    try:
        with app.app_context():
            c_100 = gen_challenge(db, name="Ch100", value=100)
            c_200 = gen_challenge(db, name="Ch200", value=200)
            c_300 = gen_challenge(db, name="Ch300", value=300)
            c_400 = gen_challenge(db, name="Ch400", value=400)
            c_500 = gen_challenge(db, name="Ch500", value=500)
            c_600 = gen_challenge(db, name="Ch600", value=600)
            for idx, c in enumerate((c_100, c_200, c_300, c_400, c_500, c_600), start=1):
                gen_flag(db, challenge_id=c.id, content=f"f{idx}")

            for name in ("u1", "u2", "u3", "u4", "u5"):
                gen_user(db, name=name, email=f"{name}@examplectf.com", password="password")

            ids = (c_100.id, c_200.id, c_300.id, c_400.id, c_500.id, c_600.id)

        admin_client = login_as_user(app, name="admin", password="password")
        u1 = login_as_user(app, name="u1", password="password")
        u2 = login_as_user(app, name="u2", password="password")
        u3 = login_as_user(app, name="u3", password="password")
        u4 = login_as_user(app, name="u4", password="password")
        u5 = login_as_user(app, name="u5", password="password")

        def fetch_top3_since(cur):
            evs = admin_client.get(f"/admin/event-center/api/events?since_id={cur}").get_json()
            return [e for e in evs["data"] if e["event_type"] == "top3_achievement"], evs["latest_event_id"]

        cursor = admin_client.get("/admin/event-center/api/state").get_json()["data"]["latest_event_id"]

        # 1. u1 outside Top 3 -> Rank #1 (NEW CHAMPION)
        _submit_flag(u1, ids[2], "f3")  # u1 = 300 (#1)
        t3, cursor = fetch_top3_since(cursor)
        assert len(t3) == 1
        assert t3[0]["subtype"] == "new_champion"
        assert t3[0]["payload"]["title"] == "NEW CHAMPION"
        assert t3[0]["payload"]["account_name"] == "u1"

        # 2. u2 outside Top 3 -> Rank #2 (TOP 2 ACHIEVED)
        _submit_flag(u2, ids[1], "f2")  # u2 = 200 (#2)
        t3, cursor = fetch_top3_since(cursor)
        assert len(t3) == 1
        assert t3[0]["subtype"] == "top_2"
        assert t3[0]["payload"]["title"] == "TOP 2 ACHIEVED"
        assert t3[0]["payload"]["account_name"] == "u2"

        # 3. u3 outside Top 3 -> Rank #3 (TOP 3 ACHIEVED)
        _submit_flag(u3, ids[0], "f1")  # u3 = 100 (#3)
        t3, cursor = fetch_top3_since(cursor)
        assert len(t3) == 1
        assert t3[0]["subtype"] == "top_3"
        assert t3[0]["payload"]["title"] == "TOP 3 ACHIEVED"
        assert t3[0]["payload"]["account_name"] == "u3"

        # 4. Score increases but rank does not change (u1 gets +100 -> 400, still #1)
        _submit_flag(u1, ids[0], "f1")
        t3, cursor = fetch_top3_since(cursor)
        assert t3 == []

        # 5. Teams inside Top 3 swap places (u2 gets +400 -> 600, swaps with u1 into #1)
        _submit_flag(u2, ids[3], "f4")
        t3, cursor = fetch_top3_since(cursor)
        assert t3 == []

        # 6. Tie-break: u4 gets 100 pts (ties u3 at 100, but u3 reached 100 earlier -> u4 is #4, NOT Top 3!)
        _submit_flag(u4, ids[0], "f1")
        t3, cursor = fetch_top3_since(cursor)
        assert t3 == []

        # 7. u4 climbs to #3 (200 pts > u3 100 pts) -> u4 triggers TOP 3 ACHIEVED, u3 drops to #4 (no drop alert!)
        _submit_flag(u4, ids[1], "f2")  # u4 = 300 (#3), u3 = 100 (#4)
        t3, cursor = fetch_top3_since(cursor)
        assert len(t3) == 1
        assert t3[0]["subtype"] == "top_3"
        assert t3[0]["payload"]["account_name"] == "u4"

        # 8. u5 jumps straight from unranked to #1 (600+500 = 1100) -> u5 triggers NEW CHAMPION, u4 drops out of Top 3 (#4)
        _submit_flag(u5, ids[4], "f5")  # u5 = 500 (#2 -> wait: u2=600, u5=500 -> u5 is #2, u1=400 #3, u4=300 #4)
        t3, cursor = fetch_top3_since(cursor)
        assert len(t3) == 1
        assert t3[0]["subtype"] == "top_2"
        assert t3[0]["payload"]["account_name"] == "u5"

        # Now u4 dropped out of Top 3! Have u4 solve Ch600 (300+600=900 -> #1) -> u4 returns to Top 3 -> NEW CHAMPION!
        _submit_flag(u4, ids[5], "f6")
        t3, cursor = fetch_top3_since(cursor)
        assert len(t3) == 1
        assert t3[0]["subtype"] == "new_champion"
        assert t3[0]["payload"]["account_name"] == "u4"
    finally:
        destroy_ctfd(app)


def test_bootstrap_does_not_flood_existing_data():
    # Populate database before plugin bootstrap (simulating installing plugin on live CTF)
    app = create_ctfd(enable_plugins=True)
    try:
        from CTFd.plugins.admin_event_center.models import AecEvent, AecFirstBlood, AecTop3State
        from CTFd.plugins.admin_event_center.services import bootstrap_initial_state

        with app.app_context():
            c1 = gen_challenge(db, name="PreChal", value=500)
            gen_flag(db, challenge_id=c1.id, content="preflag")
            u1 = gen_user(db, name="pre1", email="pre1@examplectf.com")
            u2 = gen_user(db, name="pre2", email="pre2@examplectf.com")

            # Simulate pre-existing solve/awards from before plugin was installed
            db.session.info["aec_internal"] = True
            try:
                gen_award(db, user_id=u1.id, value=300)
                gen_award(db, user_id=u2.id, value=200)
                s = Solves(user_id=u1.id, challenge_id=c1.id, ip="127.0.0.1", provided="preflag")
                db.session.add(s)
                AecFirstBlood.query.delete()
                AecTop3State.query.delete()
                AecEvent.query.delete()
                db.session.commit()
            finally:
                db.session.info.pop("aec_internal", None)

            c1_id = c1.id
            bootstrap_initial_state()

        admin_client = login_as_user(app, name="admin", password="password")
        state = admin_client.get("/admin/event-center/api/state").get_json()["data"]
        # Must NOT have emitted startup flood events
        assert state["recent_events"] == []
        assert len(state["top3"]) == 2

        # Second solver on PreChal must NOT trigger First Blood
        u2_client = login_as_user(app, name="pre2", password="password")
        assert _submit_flag(u2_client, c1_id, "preflag").get_json()["data"]["status"] == "correct"
        events = admin_client.get("/admin/event-center/api/events").get_json()["data"]
        assert [e for e in events if e["event_type"] == "first_blood"] == []
    finally:
        destroy_ctfd(app)


def test_dynamic_challenge_and_admin_reset_sync():
    app = create_ctfd(enable_plugins=True)
    try:
        admin_client = login_as_user(app, name="admin", password="password")
        with app.app_context():
            gen_user(db, name="dyn1", email="dyn1@examplectf.com", password="password")

        # Create dynamic challenge via API
        r_chal = admin_client.post(
            "/api/v1/challenges",
            json={
                "name": "DynPwn",
                "category": "Pwn",
                "description": "Dynamic",
                "state": "visible",
                "type": "dynamic",
                "initial": 500,
                "minimum": 100,
                "decay": 5,
                "function": "logarithmic",
            },
        )
        assert r_chal.status_code == 200
        chal_id = r_chal.get_json()["data"]["id"]
        with app.app_context():
            gen_flag(db, challenge_id=chal_id, content="dynflag")

        cursor = admin_client.get("/admin/event-center/api/state").get_json()["data"]["latest_event_id"]
        dyn1 = login_as_user(app, name="dyn1", password="password")
        assert _submit_flag(dyn1, chal_id, "dynflag").get_json()["data"]["status"] == "correct"

        events = admin_client.get(f"/admin/event-center/api/events?since_id={cursor}").get_json()["data"]
        fb = [e for e in events if e["event_type"] == "first_blood"]
        t3 = [e for e in events if e["event_type"] == "top3_achievement"]
        assert len(fb) == 1
        assert fb[0]["payload"]["challenge_name"] == "DynPwn"
        assert len(t3) == 1
        assert t3[0]["subtype"] == "new_champion"
        assert t3[0]["payload"]["score"] == 500

        # Admin resets submissions -> state resets cleanly and allows fresh First Blood
        admin_client.get("/admin/reset")
        with admin_client.session_transaction() as sess:
            nonce = sess["nonce"]
        r_reset = admin_client.post(
            "/admin/reset",
            data={"submissions": "y", "nonce": nonce},
            follow_redirects=False,
        )
        assert r_reset.status_code == 302

        cursor2 = admin_client.get("/admin/event-center/api/state").get_json()["data"]["latest_event_id"]
        assert _submit_flag(dyn1, chal_id, "dynflag").get_json()["data"]["status"] == "correct"
        events2 = admin_client.get(f"/admin/event-center/api/events?since_id={cursor2}").get_json()["data"]
        assert len([e for e in events2 if e["event_type"] == "first_blood"]) == 1
        assert len([e for e in events2 if e["event_type"] == "top3_achievement"]) == 1
    finally:
        destroy_ctfd(app)


def test_countdown_sync_and_end_time_update():
    app = create_ctfd(enable_plugins=True)
    try:
        future_end = int(time.time()) + 3600
        with app.app_context():
            set_config("end", str(future_end))

        admin_client = login_as_user(app, name="admin", password="password")
        st = admin_client.get("/admin/event-center/api/state").get_json()["data"]
        assert st["end_time"] == future_end
        assert abs(st["server_now"] - time.time()) < 5
        cursor = st["latest_event_id"]

        # Update End Time via official CTFd Config API
        new_end = future_end + 1800
        r_patch = admin_client.patch("/api/v1/configs", json={"end": str(new_end)})
        assert r_patch.status_code == 200

        # SSE/polling receives config_updated with new end_time
        evs = admin_client.get(f"/admin/event-center/api/events?since_id={cursor}").get_json()["data"]
        cfg_evs = [e for e in evs if e["event_type"] == "config_updated"]
        assert len(cfg_evs) == 1
        assert cfg_evs[0]["payload"]["end_time"] == new_end

        # Reloading state persists new end_time
        st2 = admin_client.get("/admin/event-center/api/state").get_json()["data"]
        assert st2["end_time"] == new_end
    finally:
        destroy_ctfd(app)


def test_multi_admin_settings_isolation_and_sse_stream():
    app = create_ctfd(enable_plugins=True)
    try:
        _create_second_admin(app, name="admin2", email="admin2@examplectf.com", password="password2")
        with app.app_context():
            c1 = gen_challenge(db, name="StreamChal", value=250)
            gen_flag(db, challenge_id=c1.id, content="streamflag")
            gen_user(db, name="runner", email="runner@examplectf.com", password="password")
            c1_id = c1.id

        a1 = login_as_user(app, name="admin", password="password")
        a2 = login_as_user(app, name="admin2", password="password2")

        # Independent settings per Admin
        r1 = a1.put(
            "/admin/event-center/api/settings",
            json={"fb_sound": False, "top3_notify": False, "cd_effects": False},
        )
        assert r1.status_code == 200
        s1 = r1.get_json()["data"]
        assert s1["fb_sound"] is False
        assert s1["top3_notify"] is False
        assert s1["cd_effects"] is False
        assert s1["fb_notify"] is True

        # Admin 2 remains unaffected
        s2 = a2.get("/admin/event-center/api/settings").get_json()["data"]
        assert s2["fb_sound"] is True
        assert s2["top3_notify"] is True
        assert s2["cd_effects"] is True

        # Admin 1 logs out and logs back in -> settings persist
        a1.get("/logout")
        a1_relogin = login_as_user(app, name="admin", password="password")
        s1_again = a1_relogin.get("/admin/event-center/api/settings").get_json()["data"]
        assert s1_again["fb_sound"] is False
        assert s1_again["top3_notify"] is False

        # Both admins see the same event via SSE stream with cursor deduplication
        cursor = a1_relogin.get("/admin/event-center/api/state").get_json()["data"]["latest_event_id"]
        runner = login_as_user(app, name="runner", password="password")
        assert _submit_flag(runner, c1_id, "streamflag").get_json()["data"]["status"] == "correct"

        sse1 = a1_relogin.get(f"/admin/event-center/stream?since_id={cursor}&once=1")
        sse2 = a2.get(f"/admin/event-center/stream?since_id={cursor}&once=1")
        assert sse1.status_code == 200
        assert sse2.status_code == 200
        body1 = sse1.get_data(as_text=True)
        body2 = sse2.get_data(as_text=True)
        assert "event: first_blood" in body1
        assert "event: first_blood" in body2
        assert "StreamChal" in body1
        assert "StreamChal" in body2

        # Reconnecting with updated Last-Event-ID does not replay delivered events
        latest_after = a1_relogin.get("/admin/event-center/api/state").get_json()["data"]["latest_event_id"]
        sse_reconn = a1_relogin.get(
            "/admin/event-center/stream?once=1",
            headers={"Last-Event-ID": str(latest_after)},
        )
        assert "event: first_blood" not in sse_reconn.get_data(as_text=True)
    finally:
        destroy_ctfd(app)
