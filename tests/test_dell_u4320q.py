# SPDX-License-Identifier: GPL-3.0-or-later
import subprocess

import pytest

from monitor_control import ddc
from monitor_control import dell_u4320q as u

DP1, DP2, HDMI1, HDMI2, USBC = 0x0F, 0x13, 0x11, 0x12, 0x1B


# E8 values logged while the user changed the bottom windows of the four-quadrant layout;
# window 2 stayed on HDMI-1 throughout.
@pytest.mark.parametrize(
    ("e8", "window_3", "window_4"),
    [
        (0x49F1, DP1, HDMI2),
        (0x6DF1, DP1, USBC),
        (0x3DF1, DP1, DP1),
        (0x45F1, DP1, HDMI1),
        (0x4B71, USBC, HDMI2),
        (0x4A31, HDMI1, HDMI2),
        (0x4A51, HDMI2, HDMI2),
        (0x4DF1, DP1, DP2),
        (0x4E71, DP2, DP2),
    ],
)
def test_split_e8_matches_the_input_log(e8, window_3, window_4):
    assert u.split_e8(e8) == (HDMI1, window_3, window_4)


def test_split_60():
    assert u.split_60(0x110F) == (DP1, HDMI1)
    assert u.split_60(0x1112) == (HDMI2, HDMI1)


def test_two_side_by_side():
    state = u.state_from(0x24, 0x110F, 0x4B71)
    assert state.layout.name == "Two side by side"
    assert dict(zip(state.layout.windows, state.inputs)) == {"Left": DP1, "Right": HDMI1}


def test_three_columns_use_window_3_for_the_right():
    state = u.state_from(0x34, 0x110F, 0x4B71)
    assert dict(zip(state.layout.windows, state.inputs)) == {"Left": DP1, "Center": HDMI1, "Right": USBC}


def test_four_quadrants():
    state = u.state_from(0x41, 0x110F, 0x4B71)
    assert dict(zip(state.layout.windows, state.inputs)) == {
        "Top left": DP1,
        "Top right": HDMI1,
        "Bottom right": USBC,
        "Bottom left": HDMI2,
    }


def test_window_2_comes_from_e8_when_60_disagrees():
    # On the monitor, E8 = 4B72 put HDMI-2 in the right half while 60 still read 1111.
    state = u.state_from(0x24, 0x1111, 0x4B72)
    assert state.inputs == (HDMI1, HDMI2)


def test_unknown_layout_keeps_all_inputs():
    state = u.state_from(0x99, 0x110F, 0x4B71)
    assert state.layout is None
    assert state.inputs == (DP1, HDMI1, USBC, HDMI2)


def test_layout_table():
    codes = [layout.code for layout in u.LAYOUTS]
    assert len(codes) == len(set(codes)) == 8
    assert all(1 <= len(layout.windows) <= 4 for layout in u.LAYOUTS)


def test_input_names():
    assert u.input_name(USBC) == "USB-C"
    assert u.input_name(0x01) == "unknown input 01"


def raw(code, sh, sl, mh=0x00, ml=0xFF):
    return f"Raw value: opcode=0x{code:02x}, mh=0x{mh:02x}, ml=0x{ml:02x}, sh=0x{sh:02x}, sl=0x{sl:02x}\n"


class FakeMonitor:
    """Answers getvcp calls from a table of VCP code to ddcutil output."""

    def __init__(self, answers):
        self.answers = answers

    def __call__(self, args, **kwargs):
        code = int(args[args.index("getvcp") + 1], 16)
        return subprocess.CompletedProcess(args, 0, self.answers[code], "")


def test_read_state():
    monitor = FakeMonitor({0xE9: raw(0xE9, 0x00, 0x24), 0x60: raw(0x60, 0x11, 0x0F), 0xE8: raw(0xE8, 0x4B, 0x71)})
    state = u.read_state(13, monitor)
    assert (state.layout_code, state.inputs) == (0x24, (DP1, HDMI1))


def test_read_state_on_another_monitor():
    unsupported = "Unsupported feature code\n"
    monitor = FakeMonitor({0xE9: unsupported, 0x60: raw(0x60, 0x00, 0x0F), 0xE8: unsupported})
    with pytest.raises(ddc.DdcError, match="doesn't support VCP E9, E8"):
        u.read_state(13, monitor)


STATE_24 = u.state_from(0x24, 0x1111, 0x4B71)


@pytest.mark.parametrize(
    ("window", "code", "expected"),
    [
        (1, HDMI2, [(0x60, 0x1112)]),
        (2, HDMI2, [(0xE8, 0x4B72)]),
        (3, DP2, [(0xE8, 0x4A71)]),
        (4, USBC, [(0xE8, 0x6F71)]),
    ],
)
def test_input_writes(window, code, expected):
    assert u.input_writes(STATE_24, window, code) == expected


@pytest.mark.parametrize("e8", [0x49F1, 0x6DF1, 0x3DF1, 0x4E71])
@pytest.mark.parametrize("window", [2, 3, 4])
def test_input_writes_change_only_their_window(e8, window):
    [(_, value)] = u.input_writes(u.state_from(0x41, 0x110F, e8), window, DP2)
    expected = list(u.split_e8(e8))
    expected[window - 2] = DP2
    assert u.split_e8(value) == tuple(expected)


def test_input_writes_reject_unknown_inputs_and_windows():
    with pytest.raises(ValueError, match="unknown input 01"):
        u.input_writes(STATE_24, 1, 0x01)
    with pytest.raises(ValueError, match="no window 5"):
        u.input_writes(STATE_24, 5, HDMI2)


class ScriptedMonitor:
    """A fake U4320Q: a write changes its register, then the monitor stays silent for `silence` reads."""

    def __init__(self, registers, silence=2, write_reports_failure=False):
        self.registers = dict(registers)
        self.silence = silence
        self.silent_reads_left = 0
        self.write_reports_failure = write_reports_failure
        self.writes = []

    def __call__(self, args, **kwargs):
        if "setvcp" in args:
            i = args.index("setvcp")
            code, value = int(args[i + 1], 16), int(args[i + 2], 16)
            self.writes.append((code, value))
            self.registers[code] = value
            self.silent_reads_left = self.silence
            if self.write_reports_failure:
                failed = "Setting value failed for feature e8, rc=DDCRC_RETRIES(-3007): maximum retries exceeded\n"
                return subprocess.CompletedProcess(args, 1, failed, "")
            return subprocess.CompletedProcess(args, 0, "", "")
        code = int(args[args.index("getvcp") + 1], 16)
        if self.silent_reads_left:
            self.silent_reads_left -= 1
            return subprocess.CompletedProcess(args, 1, "No monitor detected on bus /dev/i2c-13\n", "")
        value = self.registers[code]
        return subprocess.CompletedProcess(args, 0, raw(code, value >> 8, value & 0xFF), "")


class FakeTime:
    def __init__(self):
        self.now = 0.0

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def test_apply_waits_for_the_monitor_and_reads_back():
    monitor = ScriptedMonitor({0xE9: 0x24, 0x60: 0x1111, 0xE8: 0x4B71}, silence=2)
    time = FakeTime()
    state = u.apply(13, [(u.LAYOUT, 0x41)], monitor, sleep=time.sleep, clock=time.clock)
    assert monitor.writes == [(0xE9, 0x41)]
    assert state.layout.name == "Four quadrants"
    assert time.now == 2


def test_apply_trusts_the_read_back_over_a_failed_write():
    monitor = ScriptedMonitor({0xE9: 0x24, 0x60: 0x1111, 0xE8: 0x4B71}, silence=1, write_reports_failure=True)
    time = FakeTime()
    state = u.apply(13, u.input_writes(STATE_24, 2, HDMI2), monitor, sleep=time.sleep, clock=time.clock)
    assert state.inputs == (HDMI1, HDMI2)
