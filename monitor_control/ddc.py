# SPDX-License-Identifier: GPL-3.0-or-later
"""Find monitors and read their VCP codes through the ddcutil command line."""

import re
import subprocess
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
        raise DdcError(text.strip().splitlines()[-1])
    raw = _RAW.search(text)
    if raw:
        if int(raw["op"], 16) != code:
            raise DdcError(f"asked for VCP {code:02X}, ddcutil answered for {raw['op'].upper()}")
        return VcpValue(*(int(raw[k], 16) for k in ("mh", "ml", "sh", "sl")))
    if "Unsupported feature code" in text:
        return None
    last = text.strip().splitlines()[-1] if text.strip() else "no output"
    raise DdcError(f"VCP {code:02X}: {last}")


def _ddcutil(args: list[str], run: Runner) -> str:
    try:
        result = run([DDCUTIL, *args], capture_output=True, text=True, check=False, timeout=TIMEOUT_S)
    except FileNotFoundError as e:
        raise DdcError("ddcutil is not installed") from e
    except subprocess.TimeoutExpired as e:
        raise DdcError(f"ddcutil {' '.join(args)} took longer than {TIMEOUT_S} s") from e
    # ddcutil prints some errors to stdout and some to stderr.
    return result.stdout + result.stderr


def detect(run: Runner = subprocess.run) -> list[Display]:
    return parse_detect(_ddcutil(["detect", "--brief"], run))


def read(bus: int, code: int, run: Runner = subprocess.run) -> VcpValue | None:
    # One code per call: an unsupported code stops a getvcp call that lists several.
    return parse_raw(_ddcutil(["--bus", str(bus), "getvcp", f"{code:02X}", "--verbose"], run), code)
