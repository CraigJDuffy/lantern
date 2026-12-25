#!/bin/sh
# Runs all tests. They need Python 3.8 or newer, ffmpeg for the helper, and Node.js for the names of files (a Mac can do without).
cd "$(dirname "$0")/.." || exit 1
bad=0; PY=${PYTHON:-python3}; JS=$(command -v node || ls /System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc 2>/dev/null)
for t in names names-real; do if [ -n "$JS" ]; then "$JS" "tests/$t.js" | tee /dev/stderr | grep -qE ' 0 (failed|not)$' || bad=1; else echo "tests/$t.js: skipped, no Node.js"; fi; done 2>&1
for t in sync history login door phone remote calendar subtitles; do "$PY" -B "tests/test_$t.py" || bad=1; done
[ $bad = 0 ] && echo "All fine." || echo "Something is wrong, see above."
exit $bad
