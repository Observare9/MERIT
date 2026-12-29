#!/bin/sh
# Launch from Finder or a shell, even if the folder name contains spaces.
cd -P "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null || ! python3 -E -s -B -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
  printf '%s\n' 'MERIT requires Python 3.11 or newer. Install Python and open this launcher again.' >&2
  exit 1
fi
exec python3 -E -s -B desktop.py "$@"
