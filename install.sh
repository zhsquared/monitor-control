#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Install Monitor Control for the current user, or remove it: ./install.sh [--uninstall]
set -eu

APP_ID=io.github.zhsquared.MonitorControl
here=$(cd "$(dirname "$0")" && pwd)
opt="$HOME/.local/opt"
launcher="$HOME/.local/bin/monitor-control"
apps="$HOME/.local/share/applications"
hicolor="$HOME/.local/share/icons/hicolor"
icons="$hicolor/scalable/apps"

refresh_app_list() {
    if [ -d "$apps" ] && command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database "$apps"
    fi
    # GNOME Shell trusts an existing icon-theme.cache, which another app may have left here;
    # until the cache is rebuilt, the dock shows a gear instead of a new icon.
    if [ -d "$hicolor" ] && command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -f -t -q "$hicolor"
    fi
}

remove() {
    rm -rf "$opt"/monitor-control-*
    rm -f "$launcher" "$apps/$APP_ID.desktop" "$icons/$APP_ID.svg"
}

if [ "${1:-}" = "--uninstall" ]; then
    remove
    refresh_app_list
    echo "Removed Monitor Control."
    exit 0
fi

version=$(sed -n 's/^version = "\(.*\)"$/\1/p' "$here/pyproject.toml")
if [ -z "$version" ]; then
    echo "install.sh: no version in $here/pyproject.toml" >&2
    exit 1
fi
target="$opt/monitor-control-$version"

# Replaces every installed version, so only one copy is ever on disk.
remove
mkdir -p "$target" "$(dirname "$launcher")" "$apps" "$icons"
cp -r "$here/monitor_control" "$target/"
find "$target" -name __pycache__ -type d -prune -exec rm -rf {} +

cat > "$launcher" <<EOF
#!/bin/sh
PYTHONPATH="$target\${PYTHONPATH:+:\$PYTHONPATH}" exec python3 -m monitor_control "\$@"
EOF
chmod +x "$launcher"

# The full path, since the GNOME session's PATH may not include ~/.local/bin.
sed "s|@LAUNCHER@|$launcher|" "$here/data/$APP_ID.desktop" > "$apps/$APP_ID.desktop"
cp "$here/data/$APP_ID.svg" "$icons/$APP_ID.svg"
refresh_app_list
echo "Installed Monitor Control $version. Open it from Activities: search for Monitor Control."
