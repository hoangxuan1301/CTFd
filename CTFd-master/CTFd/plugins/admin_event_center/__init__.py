from CTFd.plugins import (
    register_admin_plugin_menu_bar,
    register_admin_plugin_script,
    register_admin_plugin_stylesheet,
    register_plugin_script,
    register_plugin_stylesheet,
)
from CTFd.plugins.migrations import upgrade

from . import models  # noqa: F401
from .hooks import register_hooks
from .routes import aec_bp, public_theme_bp
from .services import bootstrap_initial_state


def load(app):
    upgrade(plugin_name="admin_event_center")
    app.register_blueprint(aec_bp)
    app.register_blueprint(public_theme_bp)

    # Public & platform-wide CyberWarfare visual theme (no Admin Event Center data)
    register_plugin_stylesheet("/platform-theme/assets/cyberwarfare_theme.css")
    register_plugin_script("/platform-theme/assets/cyberwarfare_theme.js")
    register_admin_plugin_stylesheet("/platform-theme/assets/cyberwarfare_theme.css")
    register_admin_plugin_script("/platform-theme/assets/cyberwarfare_theme.js")

    # Admin-only Event Center HUD, alerts, sounds & countdown
    register_admin_plugin_stylesheet(
        "/admin/event-center/assets/css/event_center.css"
    )
    register_admin_plugin_script("/admin/event-center/assets/js/event_center.js")
    register_admin_plugin_menu_bar("Event Center", "/admin/event-center")

    bootstrap_initial_state()
    register_hooks(app)
