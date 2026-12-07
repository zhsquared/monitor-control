# SPDX-License-Identifier: GPL-3.0-or-later
import subprocess

import pytest

from monitor_control import ddc

# Recorded on a ThinkPad with its own panel and a Dell U4320Q, ddcutil 1.4.1.
DETECT = """\
Invalid display
   I2C bus:          /dev/i2c-12
   DRM connector:    card1-eDP-1
   Monitor:          AUO::

Display 1
   I2C bus:          /dev/i2c-13
   DRM connector:    card1-DP-1
   Monitor:          DEL:DELL U4320Q:C3HXYG3
"""

RAW_60 = """\
Getting data for non-table VCP code 0x60 - Input Source:
Raw value: opcode=0x60, mh=0x00, ml=0x0e, sh=0x11, sl=0x0f, max_val=14 (0x000e), cur_val=4367 (0x110f)
VCP code 0x60 (Input Source                  ): DisplayPort-1 (sl=0x0f)
"""

RAW_E8 = """\
Getting data for non-table VCP code 0xe8 - Manufacturer Specific:
Raw value: opcode=0xe8, mh=0xff, ml=0xff, sh=0x6d, sl=0xf1, max_val=65535 (0xffff), cur_val=28145 (0x6df1)
VCP code 0xe8 (Manufacturer Specific         ): mh=0xff, ml=0xff, sh=0x6d, sl=0xf1
"""

UNSUPPORTED = "VCP code 0xe4 (Manufacturer Specific         ): Unsupported feature code\n"
NO_MONITOR = "No monitor detected on bus /dev/i2c-13\n"


class FakeRun:
    """Stands in for subprocess.run and records the command it was given."""

    def __init__(self, stdout="", stderr="", error=None, returncode=0):
        self.stdout, self.stderr, self.error, self.returncode = stdout, stderr, error, returncode
        self.args = None

    def __call__(self, args, **kwargs):
        self.args = args
        if self.error:
            raise self.error
        return subprocess.CompletedProcess(args, self.returncode, self.stdout, self.stderr)


def test_parse_detect_skips_the_laptop_panel():
    assert ddc.parse_detect(DETECT) == [
        ddc.Display(bus=13, connector="card1-DP-1", manufacturer="DEL", model="DELL U4320Q", serial="C3HXYG3")
    ]


def test_parse_detect_without_output():
    assert ddc.parse_detect("") == []


def test_parse_raw_input_source():
    value = ddc.parse_raw(RAW_60, 0x60)
    assert value == ddc.VcpValue(mh=0x00, ml=0x0E, sh=0x11, sl=0x0F)
    assert value.current == 0x110F
    assert value.maximum == 14


def test_parse_raw_dell_code():
    assert ddc.parse_raw(RAW_E8, 0xE8).current == 0x6DF1


def test_parse_raw_unsupported_code():
    assert ddc.parse_raw(UNSUPPORTED, 0xE4) is None


def test_parse_raw_no_monitor():
    with pytest.raises(ddc.DdcError, match="No monitor detected"):
        ddc.parse_raw(NO_MONITOR, 0x60)


def test_parse_raw_answer_for_another_code():
    with pytest.raises(ddc.DdcError, match="asked for VCP E8"):
        ddc.parse_raw(RAW_60, 0xE8)


def test_parse_raw_unexpected_output():
    with pytest.raises(ddc.DdcError, match="VCP 60: something else"):
        ddc.parse_raw("something else\n", 0x60)


def test_read_runs_one_getvcp():
    run = FakeRun(stdout=RAW_60)
    assert ddc.read(13, 0x60, run).current == 0x110F
    assert run.args == ["ddcutil", "--bus", "13", "getvcp", "60", "--verbose"]


def test_read_sees_errors_on_stderr():
    with pytest.raises(ddc.DdcError):
        ddc.read(13, 0x60, FakeRun(stderr=NO_MONITOR))


def test_detect_runs_ddcutil():
    run = FakeRun(stdout=DETECT)
    assert [d.bus for d in ddc.detect(run)] == [13]
    assert run.args == ["ddcutil", "detect", "--brief"]


def test_missing_ddcutil():
    with pytest.raises(ddc.DdcError, match="not installed"):
        ddc.detect(FakeRun(error=FileNotFoundError()))


def test_ddcutil_timeout():
    with pytest.raises(ddc.DdcError, match="longer than"):
        ddc.read(13, 0x60, FakeRun(error=subprocess.TimeoutExpired("ddcutil", ddc.TIMEOUT_S)))


def test_write_brightness():
    run = FakeRun()
    ddc.write(13, 0x10, 20, run)
    assert run.args == ["ddcutil", "--bus", "13", "--noverify", "--maxtries", "1,3,3", "setvcp", "10", "0x14"]


def test_write_two_bytes():
    run = FakeRun()
    ddc.write(13, 0x60, 0x110F, run)
    assert run.args[-3:] == ["setvcp", "60", "0x110F"]


def test_write_failure_is_an_error():
    failed = "Setting value failed for feature e8, rc=DDCRC_RETRIES(-3007): maximum retries exceeded\n"
    with pytest.raises(ddc.DdcError, match="setting VCP E8 to 0x4B71 failed: Setting value failed"):
        ddc.write(13, 0xE8, 0x4B71, FakeRun(stdout=failed, returncode=1))


def test_write_without_monitor():
    with pytest.raises(ddc.DdcError, match="No monitor detected"):
        ddc.write(13, 0x10, 20, FakeRun(stdout=NO_MONITOR, returncode=1))


RAW_E9 = "Raw value: opcode=0xe9, mh=0x00, ml=0xff, sh=0x00, sl=0x24, max_val=255 (0x00ff), cur_val=36 (0x0024)\n"


class Outputs:
    """Stands in for subprocess.run, answering each call with the next output in a list."""

    def __init__(self, *outputs):
        self.outputs = list(outputs)
        self.calls = 0

    def __call__(self, args, **kwargs):
        self.calls += 1
        return subprocess.CompletedProcess(args, 0, self.outputs.pop(0), "")


class FakeTime:
    def __init__(self):
        self.now = 0.0

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def wait(run, timeout_s=30):
    time = FakeTime()
    return ddc.wait_for_answer(13, 0xE9, timeout_s, run, sleep=time.sleep, clock=time.clock), time.now


def test_wait_for_answer_at_once():
    value, waited = wait(Outputs(RAW_E9))
    assert (value.current, waited) == (0x24, 0)


def test_wait_for_answer_after_silent_reads():
    run = Outputs(NO_MONITOR, NO_MONITOR, NO_MONITOR, RAW_E9)
    value, waited = wait(run)
    assert (value.current, waited, run.calls) == (0x24, 3, 4)


def test_wait_for_answer_gives_up():
    with pytest.raises(ddc.DdcError, match=r"didn't answer within 3 s \(No monitor detected"):
        wait(Outputs(*[NO_MONITOR] * 5), timeout_s=3)


def test_wait_for_answer_on_an_unsupported_code():
    with pytest.raises(ddc.DdcError, match="doesn't support VCP E9"):
        wait(Outputs(UNSUPPORTED))
