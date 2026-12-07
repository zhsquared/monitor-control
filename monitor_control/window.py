# SPDX-License-Identifier: GPL-3.0-or-later
"""The Monitor Control window: the connected monitors, their brightness and contrast, and the U4320Q's layout."""

import logging

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

from . import ddc  # noqa: E402
from . import dell_u4320q as u4320q  # noqa: E402
from .layout_tiles import LayoutTile  # noqa: E402
from .worker import Worker  # noqa: E402

log = logging.getLogger(__name__)

BRIGHTNESS = 0x10
CONTRAST = 0x12
INPUT_CODES = list(u4320q.INPUT_NAMES)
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


Levels = tuple[ddc.VcpValue | None, ddc.VcpValue | None]


def _read_levels(bus: int) -> Levels:
    return ddc.read(bus, BRIGHTNESS), ddc.read(bus, CONTRAST)


def _read_display(display: ddc.Display) -> tuple[Levels, u4320q.State | None]:
    state = u4320q.read_state(display.bus) if display.model == u4320q.MODEL else None
    return _read_levels(display.bus), state


def _apply(bus: int, writes: list[tuple[int, int]]) -> tuple[Levels, u4320q.State]:
    state = u4320q.apply(bus, writes)
    # Brightness and contrast follow window 1's input, so they are read again after every change.
    return _read_levels(bus), state


class MonitorWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application):
        super().__init__(application=app, title="Monitor Control", default_width=560, default_height=420)
        self._worker = Worker()
        self._displays: list[ddc.Display] = []
        self._current: ddc.Display | None = None
        self._state: u4320q.State | None = None
        self._rescan_source = 0
        # True while controls are set from a read, so their signals don't write back to the monitor.
        self._syncing = False

        self._picker = Gtk.DropDown(model=Gtk.StringList(), visible=False)
        self._picker_handler = self._picker.connect("notify::selected", self._on_pick)
        self._busy = Gtk.Spinner(visible=False)
        header = Adw.HeaderBar()
        header.pack_start(self._picker)
        header.pack_end(self._busy)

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
        self._inputs_group = Adw.PreferencesGroup(title="Inputs", visible=False)
        self._input_rows: list[Adw.ComboRow] = []
        self._input_rows_layout: int | None = None
        page = Adw.PreferencesPage()
        page.add(self._layout_group_widget())
        page.add(self._inputs_group)
        page.add(self._pip_group_widget())
        page.add(picture)
        return page

    def _pip_group_widget(self) -> Adw.PreferencesGroup:
        self._large_pip = Adw.SwitchRow(title="Large window")
        self._large_pip.connect("notify::active", self._on_pip_size)
        move = Gtk.Button(label="Move", valign=Gtk.Align.CENTER)
        move.connect("clicked", lambda _button: self._apply_writes([(u4320q.LAYOUT, u4320q.PIP_NEXT_CORNER)]))
        corner = Adw.ActionRow(title="Move to next corner", subtitle="Clockwise; the monitor doesn't report the corner")
        corner.add_suffix(move)
        self._pip_group = Adw.PreferencesGroup(title="Picture-in-picture", visible=False)
        self._pip_group.add(self._large_pip)
        self._pip_group.add(corner)
        return self._pip_group

    def _layout_group_widget(self) -> Adw.PreferencesGroup:
        tiles = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE,
            homogeneous=True,
            min_children_per_line=2,
            max_children_per_line=4,
            column_spacing=6,
            row_spacing=6,
        )
        self._layout_buttons: dict[int, Gtk.ToggleButton] = {}
        first = None
        for layout in u4320q.LAYOUTS:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=4, margin_bottom=4)
            box.append(LayoutTile(layout.code))
            box.append(
                Gtk.Label(
                    label=layout.name,
                    wrap=True,
                    justify=Gtk.Justification.CENTER,
                    max_width_chars=14,
                    css_classes=["caption"],
                )
            )
            button = Gtk.ToggleButton(child=box)
            if first is None:
                first = button
            else:
                button.set_group(first)
            button.connect("toggled", self._on_layout_toggled, layout.code)
            tiles.append(button)
            self._layout_buttons[layout.code] = button
        self._layout_group = Adw.PreferencesGroup(title="Layout", visible=False)
        self._layout_group.add(tiles)
        return self._layout_group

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
            _read_display,
            display,
            on_done=lambda result: self._on_read(display, result),
            on_error=self._on_error,
        )

    def _on_read(self, display: ddc.Display, result: tuple[Levels, u4320q.State | None]) -> None:
        if display != self._current:
            return
        (brightness, contrast), state = result
        self._brightness.show_value(brightness)
        self._contrast.show_value(contrast)
        self._show_state(state)
        self._stack.set_visible_child_name("monitor")

    def _show_state(self, state: u4320q.State | None) -> None:
        """Sets the Dell controls from a state read from the monitor; hides them for other monitors."""
        self._state = state
        layout = state.layout if state else None
        self._layout_group.set_visible(state is not None)
        self._inputs_group.set_visible(layout is not None)
        self._pip_group.set_visible(state is not None and state.layout_code in (u4320q.PIP_SMALL, u4320q.PIP_LARGE))
        if state is None:
            return
        self._syncing = True
        try:
            for code, button in self._layout_buttons.items():
                button.set_active(code == state.layout_code)
            if layout is not None and layout.code != self._input_rows_layout:
                self._rebuild_input_rows(layout)
            for row, code in zip(self._input_rows, state.inputs):
                row.set_selected(INPUT_CODES.index(code) if code in INPUT_CODES else Gtk.INVALID_LIST_POSITION)
            self._large_pip.set_active(state.layout_code == u4320q.PIP_LARGE)
        finally:
            self._syncing = False

    def _rebuild_input_rows(self, layout: u4320q.Layout) -> None:
        for row in self._input_rows:
            self._inputs_group.remove(row)
        names = Gtk.StringList.new(list(u4320q.INPUT_NAMES.values()))
        self._input_rows = []
        for window, label in enumerate(layout.windows, start=1):
            row = Adw.ComboRow(title=label, model=names)
            row.connect("notify::selected", self._on_input_selected, window)
            self._inputs_group.add(row)
            self._input_rows.append(row)
        self._input_rows_layout = layout.code

    def _on_layout_toggled(self, button: Gtk.ToggleButton, code: int) -> None:
        if self._syncing or not button.get_active():
            return
        self._apply_writes([(u4320q.LAYOUT, code)])

    def _on_input_selected(self, row: Adw.ComboRow, _pspec, window: int) -> None:
        index = row.get_selected()
        if self._syncing or self._state is None or index >= len(INPUT_CODES):
            return
        self._apply_writes(u4320q.input_writes(self._state, window, INPUT_CODES[index]))

    def _on_pip_size(self, row: Adw.SwitchRow, _pspec) -> None:
        if self._syncing:
            return
        self._apply_writes([(u4320q.LAYOUT, u4320q.PIP_LARGE if row.get_active() else u4320q.PIP_SMALL)])

    def _apply_writes(self, writes: list[tuple[int, int]]) -> None:
        display = self._current
        if display is None:
            return
        self._set_busy(True)
        self._worker.submit(
            _apply,
            display.bus,
            writes,
            on_done=lambda result: self._on_applied(display, result),
            on_error=self._on_apply_error,
        )

    def _on_applied(self, display: ddc.Display, result: tuple[Levels, u4320q.State]) -> None:
        self._set_busy(False)
        self._on_read(display, result)

    def _on_apply_error(self, error: Exception) -> None:
        self._set_busy(False)
        # Put the controls back to the last state read, since the click already moved them.
        self._show_state(self._state)
        self._on_error(error)

    def _set_busy(self, busy: bool) -> None:
        self._busy.set_visible(busy)
        self._busy.set_spinning(busy)
        for group in (self._layout_group, self._inputs_group, self._pip_group):
            group.set_sensitive(not busy)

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
