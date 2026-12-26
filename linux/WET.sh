#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [ -f "$here/support/payload/linux/frontend.py" ]; then here="$here/support/payload/linux"; fi
case "${1:-}" in
    --prepare|--verify-files|--verify-source|--ready)
        action=${1#--}
        shift
        exec python3 -I -B -u "$here/setup.py" "$action" "$@" ;;
    *) exec python3 -I -B -u "$here/frontend.py" "$@" ;;
esac
