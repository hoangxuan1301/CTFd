import datetime
import json

from CTFd.models import db


class AecFirstBlood(db.Model):
    __tablename__ = "aec_first_bloods"

    id = db.Column(db.Integer, primary_key=True)
    challenge_id = db.Column(
        db.Integer,
        db.ForeignKey("challenges.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    solve_id = db.Column(
        db.Integer,
        db.ForeignKey("submissions.id", ondelete="SET NULL"),
        nullable=True,
    )
    account_id = db.Column(db.Integer, nullable=False)
    user_id = db.Column(db.Integer, nullable=True)
    team_id = db.Column(db.Integer, nullable=True)
    account_name = db.Column(db.String(255), nullable=False)
    user_name = db.Column(db.String(255), nullable=True)
    challenge_name = db.Column(db.String(255), nullable=False)
    solved_at = db.Column(db.DateTime, nullable=False)
    created_at = db.Column(
        db.DateTime, default=datetime.datetime.utcnow, nullable=False
    )


class AecTop3State(db.Model):
    __tablename__ = "aec_top3_state"

    id = db.Column(db.Integer, primary_key=True)
    initialized = db.Column(db.Boolean, default=False, nullable=False)
    top3_json = db.Column(db.Text, default="[]", nullable=False)
    updated_at = db.Column(
        db.DateTime, default=datetime.datetime.utcnow, nullable=False
    )

    def get_top3(self):
        try:
            data = json.loads(self.top3_json or "[]")
            return data if isinstance(data, list) else []
        except (TypeError, ValueError):
            return []

    def set_top3(self, items):
        self.top3_json = json.dumps(items)
        self.updated_at = datetime.datetime.utcnow()


class AecEvent(db.Model):
    __tablename__ = "aec_events"

    id = db.Column(db.Integer, primary_key=True)
    event_type = db.Column(db.String(32), nullable=False, index=True)
    subtype = db.Column(db.String(32), nullable=True)
    payload_json = db.Column(db.Text, nullable=False)
    created_at = db.Column(
        db.DateTime, default=datetime.datetime.utcnow, nullable=False, index=True
    )

    def get_payload(self):
        try:
            return json.loads(self.payload_json or "{}")
        except (TypeError, ValueError):
            return {}

    def to_dict(self):
        return {
            "id": self.id,
            "event_type": self.event_type,
            "subtype": self.subtype,
            "payload": self.get_payload(),
            "created_at": self.created_at.isoformat() + "Z",
        }


class AecAdminSetting(db.Model):
    __tablename__ = "aec_admin_settings"

    SETTING_FIELDS = (
        "fb_notify",
        "fb_sound",
        "fb_anim",
        "top3_notify",
        "top3_sound",
        "top3_anim",
        "cd_enabled",
        "cd_sound",
        "cd_effects",
    )

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    fb_notify = db.Column(db.Boolean, default=True, nullable=False)
    fb_sound = db.Column(db.Boolean, default=True, nullable=False)
    fb_anim = db.Column(db.Boolean, default=True, nullable=False)
    top3_notify = db.Column(db.Boolean, default=True, nullable=False)
    top3_sound = db.Column(db.Boolean, default=True, nullable=False)
    top3_anim = db.Column(db.Boolean, default=True, nullable=False)
    cd_enabled = db.Column(db.Boolean, default=True, nullable=False)
    cd_sound = db.Column(db.Boolean, default=True, nullable=False)
    cd_effects = db.Column(db.Boolean, default=True, nullable=False)
    updated_at = db.Column(
        db.DateTime, default=datetime.datetime.utcnow, nullable=False
    )

    @classmethod
    def defaults(cls):
        return {field: True for field in cls.SETTING_FIELDS}

    def to_dict(self):
        return {field: bool(getattr(self, field)) for field in self.SETTING_FIELDS}
