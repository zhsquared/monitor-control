# SPDX-License-Identifier: GPL-3.0-or-later
"""Print each monitor's state: python3 -m monitor_control.check"""

import sys

from . import ddc
from . import dell_u4320q as u4320q

BRIGHTNESS = 0x10
CONTRAST = 0x12


def _level(value: ddc.VcpValue | None) -> str:
    return "not supported" if value is None else str(value.current)


def describe(display: ddc.Display) -> list[str]:
    lines = [f"{display.model} on /dev/i2c-{display.bus} ({display.connector})"]
    brightness = ddc.read(display.bus, BRIGHTNESS)
    contrast = ddc.read(display.bus, CONTRAST)
    lines.append(f"  Brightness {_level(brightness)}, contrast {_level(contrast)}")
    if display.model != u4320q.MODEL:
        return lines
    state = u4320q.read_state(display.bus)
    if state.layout is None:
        lines.append(f"  Layout: unknown (E9 = {state.layout_code:02X})")
        labels = [f"Window {n}" for n in range(1, len(state.inputs) + 1)]
    else:
        lines.append(f"  Layout: {state.layout.name} (E9 = {state.layout_code:02X})")
        labels = list(state.layout.windows)
    lines += [f"    {label}: {u4320q.input_name(code)}" for label, code in zip(labels, state.inputs)]
    return lines


def main() -> int:
    try:
        displays = ddc.detect()
    except ddc.DdcError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if not displays:
        print("No monitor with DDC/CI connected")
        return 0
    status = 0
    for display in displays:
        try:
            print("\n".join(describe(display)))
        except ddc.DdcError as e:
            print(f"{display.model} on /dev/i2c-{display.bus}: {e}", file=sys.stderr)
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
