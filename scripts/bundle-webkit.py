#!/usr/bin/env python3
"""Bundle WebKitGTK's helper processes into an AppImage AppDir.

libwebkitgtk-6.0.so.4 spawns WebKitWebProcess, WebKitNetworkProcess and
WebKitGPUProcess as separate executables and loads its injected bundle from a
directory baked into the library at build time (for example
/usr/lib/x86_64-linux-gnu/webkitgtk-6.0). Release builds of WebKitGTK ignore
WEBKIT_EXEC_PATH, so that absolute path is the only place it looks. An
AppImage does not have it, and the bundled copy of the library is what runs:
without helpers the browser pane fails with "JavaScript evaluation failed".

This script:
  1. locates the host WebKit helper directory that matches libwebkitgtk,
  2. copies the helper executables and injected-bundle into
     AppDir/usr/lib/webkitgtk-6.0, giving the ELF files an $ORIGIN rpath so
     they load the AppImage's bundled libraries,
  3. rewrites the baked-in absolute path in the bundled library to a
     same-length fixed path (padding with '/'), so string offsets do not
     move,
  4. appends AppRun-hook lines that point that fixed path at the bundled
     directory for the current AppImage mount.

Idempotent: an AppDir whose library was already patched is accepted.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

# Fixed path baked into the bundled library. It must be no longer than the
# original path (shortest common layout: /usr/lib/webkitgtk-6.0, 23 chars).
FIXED_DIR = "/tmp/seance-webkit-6.0"
BUNDLED_REL = Path("usr/lib/webkitgtk-6.0")
HELPERS = ("WebKitWebProcess", "WebKitNetworkProcess", "WebKitGPUProcess")
REQUIRED_HELPERS = ("WebKitWebProcess", "WebKitNetworkProcess")
MARKER = "seance-fork: WebKit helper path"
PATH_RE = re.compile(rb"/[A-Za-z0-9._+/-]*/webkitgtk-6\.0")


def extract_paths(data: bytes) -> list[str]:
    seen: list[str] = []
    for match in PATH_RE.finditer(data):
        value = match.group(0).decode("utf-8", "replace")
        if value not in seen:
            seen.append(value)
    return seen


def is_helper_dir(path: Path) -> bool:
    return (path / "WebKitWebProcess").is_file()


def host_library_candidates() -> list[Path]:
    candidates: list[Path] = []
    try:
        libdir = subprocess.run(
            ["pkg-config", "--variable=libdir", "webkitgtk-6.0"],
            capture_output=True, text=True, check=False,
        ).stdout.strip()
        if libdir:
            candidates.append(Path(libdir) / "libwebkitgtk-6.0.so.4")
    except OSError:
        pass
    try:
        ldconfig = subprocess.run(
            ["ldconfig", "-p"], capture_output=True, text=True, check=False,
        ).stdout
        for line in ldconfig.splitlines():
            if "libwebkitgtk-6.0.so.4" in line and "=>" in line:
                candidates.append(Path(line.split("=>", 1)[1].strip()))
    except OSError:
        pass
    candidates.extend([
        Path("/usr/lib/x86_64-linux-gnu/libwebkitgtk-6.0.so.4"),
        Path("/lib/x86_64-linux-gnu/libwebkitgtk-6.0.so.4"),
        Path("/usr/lib/aarch64-linux-gnu/libwebkitgtk-6.0.so.4"),
        Path("/usr/lib64/libwebkitgtk-6.0.so.4"),
        Path("/usr/lib/libwebkitgtk-6.0.so.4"),
    ])
    return [path for path in candidates if path.is_file()]


def build_host_candidates() -> list[Path]:
    candidates: list[Path] = []
    try:
        libdir = subprocess.run(
            ["pkg-config", "--variable=libdir", "webkitgtk-6.0"],
            capture_output=True, text=True, check=False,
        ).stdout.strip()
        if libdir:
            candidates.append(Path(libdir) / "webkitgtk-6.0")
    except OSError:
        pass
    candidates.extend([
        Path("/usr/lib/x86_64-linux-gnu/webkitgtk-6.0"),
        Path("/usr/lib/aarch64-linux-gnu/webkitgtk-6.0"),
        Path("/usr/libexec/webkitgtk-6.0"),
        Path("/usr/lib64/webkitgtk-6.0"),
        Path("/usr/lib/webkitgtk-6.0"),
    ])
    return candidates


def find_host_helper_dir() -> Path:
    for lib in host_library_candidates():
        try:
            data = lib.read_bytes()
        except OSError:
            continue
        for value in extract_paths(data):
            candidate = Path(value)
            if is_helper_dir(candidate):
                return candidate
    for candidate in build_host_candidates():
        if is_helper_dir(candidate):
            return candidate
    raise SystemExit(
        "error: cannot find WebKitGTK helper processes (WebKitWebProcess). "
        "Install the WebKitGTK 6.0 runtime package for this build host."
    )


def find_bundled_library(appdir: Path) -> Path:
    direct = appdir / "usr" / "lib" / "libwebkitgtk-6.0.so.4"
    if direct.is_file():
        return direct
    for path in (appdir / "usr" / "lib").rglob("libwebkitgtk-6.0.so.4"):
        if path.is_file():
            return path
    raise SystemExit(f"error: {appdir} has no bundled libwebkitgtk-6.0.so.4")


def copy_helpers(appdir: Path, host_dir: Path) -> Path:
    for name in REQUIRED_HELPERS:
        if not (host_dir / name).is_file():
            raise SystemExit(f"error: {host_dir} is missing {name}")
    injected = host_dir / "injected-bundle" / "libwebkitgtkinjectedbundle.so"
    if not injected.is_file():
        raise SystemExit(f"error: {host_dir} is missing injected-bundle/{injected.name}")

    destination = appdir / BUNDLED_REL
    if destination.exists() or destination.is_symlink():
        if destination.is_dir() and not destination.is_symlink():
            shutil.rmtree(destination)
        else:
            destination.unlink()
    destination.mkdir(parents=True)

    for name in HELPERS:
        source = host_dir / name
        if not source.is_file():
            continue
        target = destination / name
        shutil.copy2(source, target, follow_symlinks=True)
        target.chmod(0o755)
        set_rpath(target, "$ORIGIN/..")

    shutil.copytree(host_dir / "injected-bundle", destination / "injected-bundle", symlinks=True)
    for bundle in (destination / "injected-bundle").glob("*.so*"):
        if bundle.is_file() and not bundle.is_symlink():
            set_rpath(bundle, "$ORIGIN/../..")
    return destination


def set_rpath(binary: Path, rpath: str) -> None:
    if shutil.which("patchelf") is None:
        raise SystemExit("error: patchelf is required to give WebKit helpers an rpath")
    result = subprocess.run(
        ["patchelf", "--set-rpath", rpath, str(binary)],
        capture_output=True, text=True, check=False,
    )
    if result.returncode != 0:
        raise SystemExit(f"error: patchelf failed on {binary}: {result.stderr.strip()}")


def patch_library(appdir: Path, host_dir: Path) -> None:
    library = find_bundled_library(appdir)
    data = library.read_bytes()
    paths = extract_paths(data)
    fixed_bytes = FIXED_DIR.encode()

    if fixed_bytes in data:
        print(f"{library}: WebKit helper path already relocated")
        return

    old_path = None
    for value in paths:
        candidate = Path(value)
        if candidate == host_dir:
            old_path = value
            break
    if old_path is None:
        for value in paths:
            if value.startswith("/"):
                old_path = value
                break
    if old_path is None:
        raise SystemExit(f"error: {library} has no baked WebKit helper path to relocate")

    old_bytes = old_path.encode()
    if len(FIXED_DIR) > len(old_bytes):
        raise SystemExit(
            f"error: fixed path {FIXED_DIR} is longer than baked path {old_path}"
        )
    # Keep the byte length identical so no offsets in the ELF move. Extra
    # slashes are valid path separators and preserve any /injected-bundle/
    # suffix stored after the same prefix.
    replacement = (FIXED_DIR + "/" * (len(old_bytes) - len(FIXED_DIR))).encode()
    count = data.count(old_bytes)
    if count == 0:
        raise SystemExit(f"error: {library} does not contain {old_path}")
    data = data.replace(old_bytes, replacement)
    library.write_bytes(data)
    print(f"{library}: relocated {count} occurrence(s) of {old_path} -> {FIXED_DIR}")


def patch_apprun_hook(appdir: Path) -> None:
    hook = appdir / "apprun-hooks" / "linuxdeploy-plugin-gtk.sh"
    if not hook.is_file():
        raise SystemExit(f"error: {hook} does not exist; run linuxdeploy --plugin gtk first")
    text = hook.read_text()
    if MARKER in text:
        return
    block = (
        f"\n# {MARKER}\n"
        f'ln -sfn "$APPDIR/usr/lib/webkitgtk-6.0" "{FIXED_DIR}"\n'
    )
    hook.write_text(text + block)


def main() -> int:
    if len(sys.argv) != 2:
        print(f"usage: {sys.argv[0]} <AppDir>", file=sys.stderr)
        return 2
    appdir = Path(sys.argv[1])
    if not appdir.is_dir():
        raise SystemExit(f"error: {appdir} is not a directory")
    host_dir = find_host_helper_dir()
    copy_helpers(appdir, host_dir)
    patch_library(appdir, host_dir)
    patch_apprun_hook(appdir)
    print(f"bundled WebKit helpers from {host_dir} into {appdir / BUNDLED_REL}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
