# SPDX-License-Identifier: GPL-3.0-or-later
"""Small drawings of the U4320Q's layouts for the layout picker."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Graphene, Gtk  # noqa: E402

# Window rectangles as (x, y, width, height) fractions of the screen, window 1 first.
RECTS: dict[int, tuple[tuple[float, float, float, float], ...]] = {
    0x00: ((0, 0, 1, 1),),
    # The PIP corner can't be read, so the small window is drawn at the top left, where PIP starts.
    0x21: ((0, 0, 1, 1), (0.05, 0.08, 0.26, 0.26)),
    0x22: ((0, 0, 1, 1), (0.05, 0.08, 0.42, 0.42)),
    0x24: ((0, 0, 0.5, 1), (0.5, 0, 0.5, 1)),
    0x34: ((0, 0, 1 / 3, 1), (1 / 3, 0, 1 / 3, 1), (2 / 3, 0, 1 / 3, 1)),
    0x33: ((0, 0, 1, 0.5), (0.5, 0.5, 0.5, 0.5), (0, 0.5, 0.5, 0.5)),
    0x32: ((0.5, 0, 0.5, 1), (0, 0.5, 0.5, 0.5), (0, 0, 0.5, 0.5)),
    0x41: ((0, 0, 0.5, 0.5), (0.5, 0, 0.5, 0.5), (0.5, 0.5, 0.5, 0.5), (0, 0.5, 0.5, 0.5)),
}

WIDTH, HEIGHT = 96, 54  # 16:9, like the monitor
GAP = 2


class LayoutTile(Gtk.Widget):
    """Draws one layout in the theme's text color: window 1 light, the others darker."""

    def __init__(self, code: int):
        super().__init__()
        self._rects = RECTS[code]
        self.set_size_request(WIDTH, HEIGHT)

    def do_snapshot(self, snapshot: Gtk.Snapshot) -> None:
        width, height = self.get_width(), self.get_height()
        for index, (x, y, w, h) in enumerate(self._rects):
            color = self.get_color()
            # The stronger alpha keeps a PIP window visible on top of window 1.
            color.alpha = 0.3 if index == 0 else 0.6
            rect = Graphene.Rect().init(
                x * width + GAP / 2, y * height + GAP / 2, w * width - GAP, h * height - GAP
            )
            snapshot.append_color(color, rect)
