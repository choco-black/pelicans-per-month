#!/usr/bin/env bash
# Run in a clean full checkout of main. Do not run code supplied by contributors.
set -euo pipefail
PY=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1 \
     && "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
    PY=$(command -v "$candidate")
    break
  fi
done
if [ -z "$PY" ]; then
  echo "Python 3.11+ (python3 or python) is required" >&2
  exit 1
fi
if ! git show-ref --verify --quiet refs/remotes/origin/submissions; then
  echo "No submissions branch yet"
  exit 0
fi
incoming=$(git rev-parse refs/remotes/origin/submissions)
if git merge-base --is-ancestor "$incoming" HEAD; then
  echo "No pending submissions"
  exit 0
fi
git config user.name 'github-actions[bot]'
git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
git merge --no-ff --no-commit "$incoming"
# Only accept newly added, paired regular files. Validate before materializing
# a release or pushing either ref. Never take workflow/code edits from intake.
"$PY" -I - <<'PY'
import re,subprocess
raw = subprocess.check_output(['git','diff','--cached','--raw','--no-renames','-z']).split(b'\0')
pairs = {}
for header,path in zip(raw[:-1:2],raw[1::2],strict=True):
    _,mode,_,_,status = header.split()
    match = re.fullmatch(rb'submissions/([a-z0-9-]{1,39}_[0-9]{8}T[0-9]{6}Z)/(metadata.json|pelican.html)',path)
    if mode != b'100644' or status != b'A' or not match:
        raise SystemExit('Unexpected change on intake branch. Inspect manually.')
    pairs.setdefault(match[1],set()).add(match[2])
if any(len(files)!=2 for files in pairs.values()):
    raise SystemExit('Incomplete submission')
PY
# Honors PPM_EVAL_CACHE_DIR when set, warming the cache only for new submissions.
"$PY" scripts/ppm.py
git commit -m "Publish daily pelican submissions"
