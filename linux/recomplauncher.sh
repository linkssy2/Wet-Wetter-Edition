#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
export RECOMPLAUNCHER=1
case "${1:-}" in
    prepare) exec python3 -I -B -u "$here/setup.py" "$@" ;;
    launch) shift; exec python3 -I -B -u "$here/frontend.py" --play "$@" ;;
    *) echo "Expected prepare or launch." >&2; exit 2 ;;
esac
