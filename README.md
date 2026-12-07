# Monitor Control

A window for Linux that controls a Dell U4320Q monitor the way Dell Display and Peripheral Manager does: pick a picture-by-picture or picture-in-picture layout, then the input for each window, plus brightness and contrast. It talks to the monitor through [ddcutil](https://www.ddcutil.com/).

Status: early. The code reads the monitor's state; the window comes next.

## Requirements

- Python 3.12
- `ddcutil`, with access to the monitor's I2C bus. On Ubuntu: `sudo apt install ddcutil`.

## Tests

```
python3 -m pytest
```

The tests use recorded `ddcutil` output, so they need no monitor.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
