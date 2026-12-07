# SPDX-License-Identifier: GPL-3.0-or-later
"""Find monitors and read their VCP codes through the ddcutil command line."""

import re
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass

DDCUTIL = "ddcutil"
TIMEOUT_S = 30

Runner = Callable[..., subprocess.CompletedProcess]


class DdcError(Exception):
    """The bus has no monitor, or ddcutil failed for a reason other than an unsupported code."""


@dataclass(frozen=True)
class Display:
    bus: int
    connector: str
    manufacturer: str
    model: str
    serial: str


@dataclass(frozen=True)
class VcpValue:
    mh: int
    ml: int
    sh: int
    sl: int

    @property
    def current(self) -> int:
        return self.sh << 8 | self.sl

    @property
    def maximum(self) -> int:
        return self.mh << 8 | self.ml


_RAW = re.compile(
    r"Raw value: opcode=0x(?P<op>[0-9a-f]{2}), mh=0x(?P<mh>[0-9a-f]{2}), ml=0x(?P<ml>[0-9a-f]{2}), "
    r"sh=0x(?P<sh>[0-9a-f]{2}), sl=0x(?P<sl>[0-9a-f]{2})"
)
_BUS = re.compile(r"/dev/i2c-(\d+)")


def parse_detect(text: str) -> list[Display]:
    """Parse `ddcutil detect --brief` into the displays that answer DDC/CI."""
    displays = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = block.splitlines()
        # "Invalid display" blocks, such as a laptop's own panel, don't speak DDC/CI.
        if not lines or not lines[0].startswith("Display "):
            continue
        fields = {}
        for line in lines[1:]:
            key, sep, value = line.partition(":")
            if sep:
                fields[key.strip()] = value.strip()
        bus = _BUS.fullmatch(fields.get("I2C bus", ""))
        if not bus:
            continue
        manufacturer, _, rest = fields.get("Monitor", "").partition(":")
        model, _, serial = rest.partition(":")
        displays.append(
            Display(
                bus=int(bus[1]),
                connector=fields.get("DRM connector", ""),
                manufacturer=manufacturer,
                model=model,
                serial=serial,
            )
        )
    return displays


def parse_raw(text: str, code: int) -> VcpValue | None:
    """Parse `ddcutil getvcp <code> --verbose`; None means the monitor doesn't support the code."""
    if "No monitor detected" in text:
        raise DdcError(_last_line(text))
    raw = _RAW.search(text)
    if raw:
        if int(raw["op"], 16) != code:
            raise DdcError(f"asked for VCP {code:02X}, ddcutil answered for {raw['op'].upper()}")
        return VcpValue(*(int(raw[k], 16) for k in ("mh", "ml", "sh", "sl")))
    if "Unsupported feature code" in text:
        return None
    raise DdcError(f"VCP {code:02X}: {_last_line(text)}")


def _last_line(text: str) -> str:
    return text.strip().splitlines()[-1] if text.strip() else "no output"


def _ddcutil(args: list[str], run: Runner) -> tuple[int, str]:
    try:
        result = run([DDCUTIL, *args], capture_output=True, text=True, check=False, timeout=TIMEOUT_S)
    except FileNotFoundError as e:
        raise DdcError("ddcutil is not installed") from e
    except subprocess.TimeoutExpired as e:
        raise DdcError(f"ddcutil {' '.join(args)} took longer than {TIMEOUT_S} s") from e
    # ddcutil prints some errors to stdout and some to stderr.
    return result.returncode, result.stdout + result.stderr


def detect(run: Runner = subprocess.run) -> list[Display]:
    _, output = _ddcutil(["detect", "--brief"], run)
    return parse_detect(output)


def read(bus: int, code: int, run: Runner = subprocess.run) -> VcpValue | None:
    # One code per call: an unsupported code stops a getvcp call that lists several.
    _, output = _ddcutil(["--bus", str(bus), "getvcp", f"{code:02X}", "--verbose"], run)
    return parse_raw(output, code)


def write(bus: int, code: int, value: int, run: Runner = subprocess.run) -> None:
    # The U4320Q goes quiet while it applies a change, so a retry or an immediate read-back
    # only adds traffic; through a USB-C dock, that traffic has coincided with DDC/CI hanging.
    args = ["--bus", str(bus), "--noverify", "--maxtries", "1,3,3", "setvcp", f"{code:02X}", f"0x{value:X}"]
    returncode, output = _ddcutil(args, run)
    if "No monitor detected" in output:
        raise DdcError(_last_line(output))
    if returncode != 0:
        raise DdcError(f"setting VCP {code:02X} to 0x{value:X} failed: {_last_line(output)}")


def wait_for_answer(
    bus: int,
    code: int,
    timeout_s: float = 30,
    run: Runner = subprocess.run,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> VcpValue:
    """Reads `code` once a second until the monitor answers; raises DdcError after `timeout_s`.

    The U4320Q stops answering for a few seconds while it applies a layout or input change.
    """
    deadline = clock() + timeout_s
    while True:
        try:
            value = read(bus, code, run)
        except DdcError as e:
            silence = e
        else:
            if value is None:
                raise DdcError(f"the monitor on bus {bus} doesn't support VCP {code:02X}")
            return value
        if clock() >= deadline:
            raise DdcError(f"the monitor on bus {bus} didn't answer within {timeout_s:g} s ({silence})")
        sleep(1)
