# Monitor Control

A window for Linux that controls a Dell U4320Q monitor the way Dell Display and Peripheral Manager does: pick a picture-by-picture or picture-in-picture layout, then the input for each window, plus brightness and contrast. It talks to the monitor through [ddcutil](https://www.ddcutil.com/).

Status: early. The window shows each connected monitor's brightness and contrast. For a U4320Q it also picks the layout, the input of each window, and the picture-in-picture size and corner.

## Requirements

- Python 3.12
- PyGObject with GTK 4 and libadwaita 1.4 or later. On Ubuntu 24.04 they come from apt: `sudo apt install python3-gi gir1.2-adw-1`.
- `ddcutil`, with access to the monitor's I2C bus. On Ubuntu: `sudo apt install ddcutil`.

## Install

```
./install.sh
```

copies the app to `~/.local/opt/monitor-control-<version>/`, adds `~/.local/bin/monitor-control`, and puts "Monitor Control" with its icon in the app grid; from there it can be pinned to the dock. If the dock shows a gear instead of the icon, log out and back in. Run it again after pulling changes. `./install.sh --uninstall` removes it.

## Run from the clone

```
python3 -m monitor_control
```

The window looks for monitors that answer DDC/CI, and again a few seconds after a monitor is plugged in or unplugged. Moving a slider writes the new value to the monitor.

## Check the monitor

```
python3 -m monitor_control.check
```

prints each monitor that answers DDC/CI, its brightness and contrast, and for a U4320Q the layout and the input in each window:

```
DELL U4320Q on /dev/i2c-13 (card1-DP-1)
  Brightness 20, contrast 40
  Layout: Two side by side (E9 = 24)
    Left: DisplayPort-1
    Right: HDMI-1
```

## Tests

```
python3 -m pytest
```

The tests use recorded `ddcutil` output, so they need no monitor.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
