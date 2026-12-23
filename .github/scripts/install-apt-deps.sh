#!/usr/bin/env bash
set -euo pipefail

# Chrome is not a build or test dependency; its apt index can block updates.
sudo rm -f /etc/apt/sources.list.d/google-chrome.list /etc/apt/sources.list.d/google-chrome.sources
sudo apt-get update

packages=(
  libgtk-4-dev
  libadwaita-1-dev
  libwebkitgtk-6.0-dev
  libnotify-dev
  libcanberra-dev
  libx11-dev
  libwayland-dev
  libegl-dev
  libgl-dev
  libfontconfig-dev
  libfreetype-dev
  libharfbuzz-dev
  libonig-dev
  inotify-tools
  pkg-config
  openssl
  xdotool
  x11-xkb-utils
  openbox
  zsh
  xvfb
)

if [ "${1:-}" = "--with-release" ]; then
  packages+=(
    ncurses-bin
    librsvg2-common
    libgdk-pixbuf2.0-bin
    libglib2.0-bin
    glib-networking
    libfuse2t64
    patchelf
    desktop-file-utils
    appstream
    file
    zsync
    squashfs-tools
    python3-pil
  )
fi

sudo apt-get install -y "${packages[@]}"
