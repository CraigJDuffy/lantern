#!/bin/sh
# Starts one of Lantern's services with the first Python that works: Homebrew's if there is one, otherwise the one from Apple's developer tools.
# install.sh puts a copy of this next to each service, so a Homebrew update that moves or removes Python can't stop them for good.
for p in ${LANTERN_PYTHONS:-/opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3}; do
  if [ "$p" = /usr/bin/python3 ] && ! xcode-select -p >/dev/null 2>&1; then continue; fi      # without the developer tools this one only opens a dialog
  "$p" -c 'import sys, ssl, json; sys.exit(sys.version_info < (3, 8))' 2>/dev/null && exec "$p" "$@"
done
echo "No working Python 3 found. Install one with: brew install python" >&2
sleep 60; exit 1
