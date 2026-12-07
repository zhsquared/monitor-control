# SPDX-License-Identifier: GPL-3.0-or-later
"""The Monitor Control window: the connected monitors and their brightness and contrast."""

import logging

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

from . import ddc  # noqa: E402
from .worker import Worker  # noqa: E402

log = logging.getLogger(__name__)

BRIGHTNESS = 0x10
CONTRAST = 0x12
# A monitor that was just plugged in or switched can take a few seconds to answer DDC/CI.
RESCAN_DELAY_S = 5
DOCK_HINT = "If it is connected through a dock, unplug and replug the dock's USB-C cable."


class LevelRow(Adw.ActionRow):
    """A row with a slider for one continuous VCP code, such as brightness."""

    def __init__(self, title: str, on_change):
        super().__init__(title=title)
        self._adjustment = Gtk.Adjustment(lower=0, upper=100, step_increment=1, page_increment=10)
        scale = Gtk.Scale(
            adjustment=self._adjustment,
            digits=0,
            draw_value=True,
            value_pos=Gtk.PositionType.RIGHT,
            hexpand=True,
            width_request=240,
        )
        self.add_suffix(scale)
        self._handler = self._adjustment.connect("value-changed", lambda adj: on_change(round(adj.get_value())))

    def show_value(self, value: ddc.VcpValue | None) -> None:
        """Shows a value read from the monitor without writing it back; hides the row if unsupported."""
        self.set_visible(value is not None)
        if value is None:
            return
        with self._adjustment.handler_block(self._handler):
            self._adjustment.set_upper(value.maximum)
            self._adjustment.set_value(value.current)


def _read_levels(bus: int) -> tuple[ddc.VcpValue | None, ddc.VcpValue | None]:
    return ddc.read(bus, BRIGHTNESS), ddc.read(bus, CONTRAST)


class MonitorWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application):
        super().__init__(application=app, title="Monitor Control", default_width=560, default_height=420)
        self._worker = Worker()
        self._displays: list[ddc.Display] = []
        self._current: ddc.Display | None = None
        self._rescan_source = 0

        self._picker = Gtk.DropDown(model=Gtk.StringList(), visible=False)
        self._picker_handler = self._picker.connect("notify::selected", self._on_pick)
        header = Adw.HeaderBar()
        header.pack_start(self._picker)

        self._banner = Adw.Banner(button_label="Try again")
        self._banner.connect("button-clicked", lambda _banner: self.rescan())

        self._stack = Gtk.Stack(vexpand=True)
        self._stack.add_named(self._searching_page(), "searching")
        self._stack.add_named(self._none_page(), "none")
        self._stack.add_named(self._monitor_page(), "monitor")

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        content.append(self._banner)
        content.append(self._stack)
        view = Adw.ToolbarView(content=content)
        view.add_top_bar(header)
        self.set_content(view)

        self._monitors = Gdk.Display.get_default().get_monitors()
        self._monitors_handler = self._monitors.connect("items-changed", self._on_monitors_changed)
        self.connect("close-request", self._on_close)
        self.rescan()

    def _searching_page(self) -> Gtk.Widget:
        spinner = Gtk.Spinner(spinning=True, width_request=32, height_request=32)
        return Adw.StatusPage(title="Looking for monitors", child=spinner)

    def _none_page(self) -> Gtk.Widget:
        retry = Gtk.Button(label="Try again", halign=Gtk.Align.CENTER, css_classes=["pill"])
        retry.connect("clicked", lambda _button: self.rescan())
        return Adw.StatusPage(
            title="No monitor with DDC/CI connected", icon_name="video-display-symbolic", child=retry
        )

    def _monitor_page(self) -> Gtk.Widget:
        self._brightness = LevelRow("Brightness", lambda value: self._write(BRIGHTNESS, value))
        self._contrast = LevelRow("Contrast", lambda value: self._write(CONTRAST, value))
        picture = Adw.PreferencesGroup(title="Picture")
        picture.add(self._brightness)
        picture.add(self._contrast)
        page = Adw.PreferencesPage()
        page.add(picture)
        return page

    def rescan(self) -> None:
        self._banner.set_revealed(False)
        if not self._displays:
            self._stack.set_visible_child_name("searching")
        self._worker.submit(ddc.detect, on_done=self._on_detected, on_error=self._on_error)

    def _on_detected(self, displays: list[ddc.Display]) -> None:
        self._displays = displays
        if not displays:
            self._current = None
            self._picker.set_visible(False)
            self._stack.set_visible_child_name("none")
            return
        # Keep the chosen monitor across rescans; its bus number can change when it is replugged.
        keep = next(
            (i for i, d in enumerate(displays) if self._current and (d.model, d.serial) == (self._current.model, self._current.serial)),
            0,
        )
        with self._picker.handler_block(self._picker_handler):
            self._picker.set_model(Gtk.StringList.new([f"{d.model} ({d.connector})" for d in displays]))
            self._picker.set_selected(keep)
        self._picker.set_visible(len(displays) > 1)
        self._show(displays[keep])

    def _on_pick(self, *_args) -> None:
        index = self._picker.get_selected()
        if index < len(self._displays):
            self._show(self._displays[index])

    def _show(self, display: ddc.Display) -> None:
        self._current = display
        self._worker.submit(
            _read_levels,
            display.bus,
            on_done=lambda levels: self._on_levels(display, levels),
            on_error=self._on_error,
        )

    def _on_levels(self, display: ddc.Display, levels) -> None:
        if display != self._current:
            return
        brightness, contrast = levels
        self._brightness.show_value(brightness)
        self._contrast.show_value(contrast)
        self._stack.set_visible_child_name("monitor")

    def _write(self, code: int, value: int) -> None:
        if self._current is None:
            return
        bus = self._current.bus
        self._worker.submit_latest(("write", bus, code), ddc.write, bus, code, value, on_error=self._on_error)

    def _on_error(self, error: Exception) -> None:
        if isinstance(error, ddc.DdcError):
            log.warning("%s", error)
            self._banner.set_title(f"The monitor stopped answering ({error}). {DOCK_HINT}")
        else:
            log.error("unexpected error: %r", error)
            self._banner.set_title(f"Unexpected error: {error}")
        self._banner.set_revealed(True)
        if not self._displays:
            self._stack.set_visible_child_name("none")

    def _on_monitors_changed(self, *_args) -> None:
        if self._rescan_source:
            GLib.source_remove(self._rescan_source)
        self._rescan_source = GLib.timeout_add_seconds(RESCAN_DELAY_S, self._rescan_after_change)

    def _rescan_after_change(self) -> bool:
        self._rescan_source = 0
        self.rescan()
        return GLib.SOURCE_REMOVE

    def _on_close(self, *_args) -> bool:
        if self._rescan_source:
            GLib.source_remove(self._rescan_source)
            self._rescan_source = 0
        self._monitors.disconnect(self._monitors_handler)
        self._worker.stop()
        return False
