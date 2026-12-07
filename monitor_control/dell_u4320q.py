# SPDX-License-Identifier: GPL-3.0-or-later
"""Layouts and window inputs of the Dell U4320Q, decoded from its Dell-only VCP codes.

E9 selects the layout. The low byte of 60 is window 1's input; E8 packs windows 2, 3 and 4.
"""

import logging
import subprocess
import time
from dataclasses import dataclass

from . import ddc

log = logging.getLogger(__name__)

MODEL = "DELL U4320Q"

LAYOUT = 0xE9
INPUT_1 = 0x60
INPUTS_2_3_4 = 0xE8

PIP_SMALL = 0x21
PIP_LARGE = 0x22
# A command written to E9: it moves the PIP window one corner clockwise, and E9 then reads back
# the PIP layout. No code reports the corner.
PIP_NEXT_CORNER = 0x02

# Where each window's 5-bit input code sits in E8.
_E8_SHIFT = {2: 0, 3: 5, 4: 10}

# In the order the input drop-downs list them.
INPUT_NAMES: dict[int, str] = {
    0x0F: "DisplayPort-1",
    0x13: "DisplayPort-2",
    0x11: "HDMI-1",
    0x12: "HDMI-2",
    0x1B: "USB-C",
}


@dataclass(frozen=True)
class Layout:
    code: int
    name: str
    windows: tuple[str, ...]


# Labels are listed by window number, not screen position: window 2 sits bottom right in 33
# and bottom left in 32, and window 3 is bottom right in the quadrants.
LAYOUTS: tuple[Layout, ...] = (
    Layout(0x00, "Off", ("Full screen",)),
    Layout(0x21, "PIP small", ("Full screen", "Small window")),
    Layout(0x22, "PIP large", ("Full screen", "Large window")),
    Layout(0x24, "Two side by side", ("Left", "Right")),
    Layout(0x34, "Three columns", ("Left", "Center", "Right")),
    Layout(0x33, "Wide on top, two below", ("Top", "Bottom right", "Bottom left")),
    Layout(0x32, "Tall on the right, two on the left", ("Right", "Bottom left", "Top left")),
    Layout(0x41, "Four quadrants", ("Top left", "Top right", "Bottom right", "Bottom left")),
)

_LAYOUTS_BY_CODE = {layout.code: layout for layout in LAYOUTS}


@dataclass(frozen=True)
class State:
    layout_code: int
    layout: Layout | None
    inputs: tuple[int, ...]
    # As read, so a write can change one window and copy every other bit back unchanged.
    raw_60: int
    raw_e8: int


def layout_for(code: int) -> Layout | None:
    return _LAYOUTS_BY_CODE.get(code)


def input_name(code: int) -> str:
    return INPUT_NAMES.get(code, f"unknown input {code:02X}")


def split_60(value: int) -> tuple[int, int]:
    """Return the low byte, window 1's input, and the high byte.

    The high byte ignores writes and stops matching window 2 once window 2 changes through E8.
    """
    return value & 0xFF, value >> 8 & 0xFF


def split_e8(value: int) -> tuple[int, int, int]:
    """Return the inputs of windows 2, 3 and 4: 5-bit codes at bits 0, 5 and 10."""
    return value & 0x1F, value >> 5 & 0x1F, value >> 10 & 0x1F


def state_from(e9: int, v60: int, e8: int) -> State:
    """Decode the layout and the input of each window it shows; an unknown layout keeps all four inputs."""
    layout = layout_for(e9)
    window_1, _ = split_60(v60)
    window_2, window_3, window_4 = split_e8(e8)
    inputs = (window_1, window_2, window_3, window_4)
    count = len(layout.windows) if layout else len(inputs)
    return State(layout_code=e9, layout=layout, inputs=inputs[:count], raw_60=v60, raw_e8=e8)


def input_writes(state: State, window: int, code: int) -> list[tuple[int, int]]:
    """Return the (VCP code, value) writes that put input `code` in `window` (1 to 4)."""
    if code not in INPUT_NAMES:
        raise ValueError(f"unknown input {code:02X}")
    if window == 1:
        return [(INPUT_1, state.raw_60 & 0xFF00 | code)]
    if window not in _E8_SHIFT:
        raise ValueError(f"the U4320Q has no window {window}")
    shift = _E8_SHIFT[window]
    return [(INPUTS_2_3_4, state.raw_e8 & ~(0x1F << shift) | code << shift)]


def read_state(bus: int, run: ddc.Runner = subprocess.run) -> State:
    values = {code: ddc.read(bus, code, run) for code in (LAYOUT, INPUT_1, INPUTS_2_3_4)}
    missing = [f"{code:02X}" for code, value in values.items() if value is None]
    if missing:
        raise ddc.DdcError(f"the monitor on bus {bus} doesn't support VCP {', '.join(missing)}")
    return state_from(values[LAYOUT].current, values[INPUT_1].current, values[INPUTS_2_3_4].current)


def apply(
    bus: int,
    writes: list[tuple[int, int]],
    run: ddc.Runner = subprocess.run,
    sleep=time.sleep,
    clock=time.monotonic,
) -> State:
    """Send each write, wait for the monitor to answer again, then read back the state it ended in."""
    for code, value in writes:
        try:
            ddc.write(bus, code, value, run)
        except ddc.DdcError as e:
            # An E8 write once reported failure and still took effect, so the read-back decides.
            log.warning("%s", e)
        ddc.wait_for_answer(bus, LAYOUT, run=run, sleep=sleep, clock=clock)
    return read_state(bus, run)
