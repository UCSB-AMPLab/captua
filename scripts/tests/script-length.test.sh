#!/bin/bash
# Checks that no file under scripts/ is longer than 1,000 lines (NEH-299).
#
#   bash scripts/tests/script-length.test.sh
#
# A script that reaches the limit is split into parts it loads with `.`, as
# update.sh loads captua-names.sh: flat siblings named for the script and the
# concern. The suites and fixtures in scripts/tests/ are outside the limit: a
# suite follows the script it covers. Images and other binary files are not
# counted.
#
# Version: 0.5.0

set -u

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS="$(dirname "$HERE")"
LIMIT=1000

PASS=0
FAIL=0
CHECKED=0

while IFS= read -r file; do
    # grep -I treats a binary file as having no match; an empty text file has
    # no line to match either, and no length to check.
    grep -qI '' "$file" 2>/dev/null || continue
    CHECKED=$((CHECKED + 1))
    lines="$(wc -l < "$file" | tr -d ' ')"
    name="scripts/${file#"$SCRIPTS"/}"
    if [ "$lines" -le "$LIMIT" ]; then
        PASS=$((PASS + 1))
    else
        FAIL=$((FAIL + 1)); echo "  FAIL  $name has $lines lines (limit $LIMIT)"
    fi
done < <(find "$SCRIPTS" -type f -not -path "$HERE/*" -not -path '*/__pycache__/*' | LC_ALL=C sort)

# A search that found nothing would otherwise report success with nothing
# checked.
if [ "$CHECKED" -eq 0 ]; then
    FAIL=$((FAIL + 1)); echo "  FAIL  no files found under $SCRIPTS"
else
    echo "  ok    $PASS of $CHECKED files are at most $LIMIT lines"
fi

echo ""
echo "$PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
