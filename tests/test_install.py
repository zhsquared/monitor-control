# SPDX-License-Identifier: GPL-3.0-or-later
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
APP_ID = "io.github.zhsquared.MonitorControl"


def install(home, *args):
    env = dict(os.environ, HOME=str(home))
    return subprocess.run(
        ["sh", str(REPO / "install.sh"), *args], env=env, capture_output=True, text=True, check=True
    )


def installed(home):
    local = home / ".local"
    return {
        "copies": sorted((local / "opt").glob("monitor-control-*")),
        "launcher": local / "bin" / "monitor-control",
        "desktop": local / "share" / "applications" / f"{APP_ID}.desktop",
        "icon": local / "share" / "icons" / "hicolor" / "scalable" / "apps" / f"{APP_ID}.svg",
    }


def test_install_then_uninstall(tmp_path):
    install(tmp_path)
    files = installed(tmp_path)
    [copy] = files["copies"]
    assert (copy / "monitor_control" / "window.py").is_file()
    assert not list(copy.rglob("__pycache__"))
    assert os.access(files["launcher"], os.X_OK)
    assert str(copy) in files["launcher"].read_text()
    assert f'Exec="{files["launcher"]}"' in files["desktop"].read_text()
    assert files["icon"].is_file()

    install(tmp_path, "--uninstall")
    files = installed(tmp_path)
    assert files["copies"] == []
    assert not any(files[name].exists() for name in ("launcher", "desktop", "icon"))


def test_reinstall_replaces_the_copy(tmp_path):
    install(tmp_path)
    [copy] = installed(tmp_path)["copies"]
    stale = copy / "monitor_control" / "stale.py"
    stale.write_text("")
    install(tmp_path)
    assert not stale.exists()


def test_launcher_file_is_named_after_the_app_id():
    # GNOME ties a Wayland window to the launcher whose file name matches its application ID.
    assert f'APP_ID = "{APP_ID}"' in (REPO / "monitor_control" / "__main__.py").read_text()
    assert (REPO / "data" / f"{APP_ID}.desktop").is_file()


@pytest.mark.skipif(shutil.which("gtk-update-icon-cache") is None, reason="gtk-update-icon-cache not installed")
def test_icon_cache_lists_the_icon_after_install_and_drops_it_after_uninstall(tmp_path):
    cache = tmp_path / ".local" / "share" / "icons" / "hicolor" / "icon-theme.cache"
    install(tmp_path)
    assert APP_ID.encode() in cache.read_bytes()
    install(tmp_path, "--uninstall")
    # With no icons left, gtk-update-icon-cache removes the cache instead of writing an empty one.
    assert not cache.exists() or APP_ID.encode() not in cache.read_bytes()


@pytest.mark.skipif(shutil.which("desktop-file-validate") is None, reason="desktop-file-utils not installed")
def test_installed_launcher_file_is_valid(tmp_path):
    install(tmp_path)
    desktop = installed(tmp_path)["desktop"]
    result = subprocess.run(["desktop-file-validate", str(desktop)], capture_output=True, text=True)
    assert (result.returncode, result.stdout + result.stderr) == (0, "")
