#!/usr/bin/env bash
# Run in a clean full checkout of main. Do not run code supplied by contributors.
set -euo pipefail
if command -v python3 >/dev/null 2>&1 && python3 -c '' >/dev/null 2>&1; then
  PY=$(command -v python3)
elif command -v python >/dev/null 2>&1 && python -c '' >/dev/null 2>&1; then
  PY=$(command -v python)
else
  echo "python3 or python is required" >&2
  exit 1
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
"$PY" ppm.py
git commit -m "Publish daily pelican submissions"
