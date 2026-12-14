#!/usr/bin/env bash
# Local check for U0 to U2b: the unit tests, then the scan of the example plan.
# Usage: ./check.sh [new output directory]   (default: runs/check-<UTC time>-<pid>)
# PYTHON selects the interpreter; KIRIMASIM enables the tests with a real simulator,
# FORK with it the analyze tests with the real kirimasim-formal fork, NATIVE the native checker,
# and PROOF_TOOLS (with FORK and KIRIMASIM) the proof tests with the pinned certificate checkers.
set -euo pipefail
cd "$(dirname "$0")"
python="${PYTHON:-python3}"
out="${1:-runs/check-$(date -u +%Y%m%dT%H%M%SZ)-$$}"
if [[ -e "$out" ]]; then
  echo "check.sh: 出力先 ${out} は既にあります。新しいディレクトリを指定してください" >&2
  exit 2
fi
"$python" --version
PYTHONDONTWRITEBYTECODE=1 "$python" -m unittest discover -s tests -v
"$python" tests/run_example_scan.py "$out"
echo "check.sh: すべて合格しました（出力 ${out}）"
