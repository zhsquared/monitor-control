# SPDX-License-Identifier: GPL-3.0-or-later
"""Open the window: python3 -m monitor_control"""

import sys

import gi

gi.require_version("Adw", "1")
from gi.repository import Adw  # noqa: E402

from .window import MonitorWindow  # noqa: E402

APP_ID = "io.github.zhsquared.MonitorControl"


def _on_activate(app: Adw.Application) -> None:
    # A second launch activates the running instance, which raises its window.
    window = app.get_active_window() or MonitorWindow(app)
    window.present()


def main() -> int:
    app = Adw.Application(application_id=APP_ID)
    app.connect("activate", _on_activate)
    return app.run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
