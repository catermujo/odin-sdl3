#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
TARGET="${1:-all}"
if [ "$#" -gt 0 ]; then
    shift
fi

case "$TARGET" in
    iossim)
        exec python3 "$SCRIPT_DIR/build.py" --target iossim "$@"
        ;;
    ios)
        exec python3 "$SCRIPT_DIR/build.py" --target ios "$@"
        ;;
    android)
        exec python3 "$SCRIPT_DIR/build.py" --target android "$@"
        ;;
    all)
        python3 "$SCRIPT_DIR/build.py" --target iossim "$@"
        exec python3 "$SCRIPT_DIR/build.py" --target android "$@"
        ;;
    *)
        echo "Usage: $0 [iossim|ios|android|all] [build.py args...]" >&2
        exit 1
        ;;
esac
