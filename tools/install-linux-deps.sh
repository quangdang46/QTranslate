#!/usr/bin/env bash
# Install the SYSTEM libraries QTranslate needs on Linux (B6).
#
# PySide6 wheels bundle Qt, but a minimal install (stock Ubuntu 24.04
# server/container, minimal Debian) still lacks the libraries Qt's xcb
# platform plugin and the clipboard/hotkey paths link against. Without
# them `python -I start_qt.py` dies at `import PySide6.QtGui` with
# `ImportError: libEGL.so.1` or "Could not load the Qt platform plugin
# xcb" -- before any window opens.
#
#   sudo bash tools/install-linux-deps.sh
#
# Debian/Ubuntu only: other distros print the equivalent package list
# and exit 0 without installing anything.
set -u

PKGS="libegl1 libgl1 libopengl0 libxkbcommon0 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-shape0 libxcb-xfixes0 libdbus-1-3 libfontconfig1 xclip"

if command -v apt-get >/dev/null 2>&1; then
    if [ "$(id -u)" -ne 0 ]; then
        SUDO="sudo"
    else
        SUDO=""
    fi
    echo "Installing QTranslate system dependencies (Debian/Ubuntu):"
    echo "  $PKGS"
    $SUDO apt-get update
    $SUDO apt-get install -y $PKGS
    echo "Done. Retry: python -I start_qt.py"
    exit 0
fi

cat <<'EOF'
No apt-get found -- install the equivalents for your distro:
  Debian/Ubuntu: libegl1 libgl1 libopengl0 libxkbcommon0 libxkbcommon-x11-0
    libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0
    libxcb-shape0 libxcb-xfixes0 libdbus-1-3 libfontconfig1 xclip
  Fedora: mesa-libEGL mesa-libGL libxkbcommon libxkbcommon-x11 xcb-util-cursor
    dbus fontconfig xclip
  Arch: mesa libxkbcommon libxkbcommon-x11 xcb-util-cursor dbus fontconfig xclip
EOF
exit 0
