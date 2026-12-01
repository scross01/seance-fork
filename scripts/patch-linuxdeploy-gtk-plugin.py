#!/usr/bin/env python3
"""Patch linuxdeploy-plugin-gtk for uutils cp compatibility.

The plugin bundles directories with `cp --parents`, relying on GNU cp behavior:
the destination path is constructed under the target directory and, because the
plugin pre-creates it with `mkdir -p`, the directory contents are merged into
it. uutils' cp (0.12.0, shipped as `/usr/bin/cp` by some distributions)
resolves the constructed destination back to the source and aborts with
"X and X are the same file", which fails `make appimage` while installing
GLib schemas.

Rewrite the two copy helpers to build the destination path explicitly and copy
the directory contents (e.g. `cp src/. -a --target-directory=dest`), which
behaves identically under GNU and uutils cp.

Idempotent: running it again on an already patched script is a no-op.
"""

import re
import sys

MARKER = "seance-fork: uutils cp"

COPY_TREE = """\
copy_tree() {
    # seance-fork: uutils cp mishandles `--parents` for directory sources, so
    # build the destination path explicitly.
    local src=("${@:1:$#-1}")
    local dst="${*:$#}"

    for elem in "${src[@]}"; do
        local target="${dst::-1}$elem"
        mkdir -p "$target"
        cp "$elem/." --archive --target-directory="$target" $verbose
    done
}
"""

COPY_LIB_TREE = """\
copy_lib_tree() {
    # The source lib directory could be /usr/lib, /usr/lib64, or /usr/lib/x86_64-linux-gnu
    # Therefore, when copying lib directories, we need to transform that target path
    # to a consistent /usr/lib
    # seance-fork: uutils cp mishandles `--parents` for directory sources, so
    # build the destination path explicitly.
    local src=("${@:1:$#-1}")
    local dst="${*:$#}"

    for elem in "${src[@]}"; do
        local target="${dst::-1}${elem/$LD_GTK_LIBRARY_PATH//usr/lib}"
        mkdir -p "$target"
        cp "$elem/." --archive --target-directory="$target" $verbose
    done
}
"""

FUNCTIONS = {
    "copy_tree": COPY_TREE,
    "copy_lib_tree": COPY_LIB_TREE,
}


def main() -> int:
    if len(sys.argv) != 2:
        print(f"usage: {sys.argv[0]} <linuxdeploy-plugin-gtk.sh>", file=sys.stderr)
        return 2

    path = sys.argv[1]
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError as err:
        print(f"error: cannot read {path}: {err}", file=sys.stderr)
        return 1

    if MARKER in text:
        print(f"{path}: already patched for uutils cp")
        return 0

    for name, replacement in FUNCTIONS.items():
        pattern = re.compile(rf"^{name}\(\) \{{\n.*?^\}}\n", re.MULTILINE | re.DOTALL)
        if not pattern.search(text):
            print(
                f"error: {path}: could not find {name}(); the upstream plugin changed "
                "shape and this uutils cp workaround needs updating",
                file=sys.stderr,
            )
            return 1
        text = pattern.sub(lambda _match, r=replacement: r, text, count=1)

    try:
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
    except OSError as err:
        print(f"error: cannot write {path}: {err}", file=sys.stderr)
        return 1

    print(f"{path}: patched copy helpers for uutils cp")
    return 0


if __name__ == "__main__":
    sys.exit(main())
