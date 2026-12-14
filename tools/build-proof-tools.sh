#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
#
# Builds the certificate checkers that U2b (route A) uses, at the versions
# pinned in the fork's docs/third-party.md (kirimasim-formal 2e6dd928):
#
#   AIGER tools  039ec1a  aigsim, aigsplit, aigtocnf (and the library)
#   Certifaiger  b540f0c  version 10.4.1, compiled against that library
#   Kissat       8af8e56  rel-4.0.4
#
# All three are MIT-licensed. They are fetched into DIR and built there;
# nothing is added to this repository. Pass DIR to analyze as
# PROOF_TOOLS=DIR or --proof-tools DIR.
#
#   tools/build-proof-tools.sh DIR
#
# Needs git, make, a C compiler (cc) and a C++23 compiler (c++). DIR must
# not exist yet, so an earlier build is never mixed with this one.
set -euo pipefail

AIGER_URL=https://github.com/arminbiere/aiger
AIGER_COMMIT=039ec1a2cc37d3093ac35c4b6df65336b346f409
CERTIFAIGER_URL=https://github.com/Froleyks/certifaiger
CERTIFAIGER_COMMIT=b540f0c595f07fc4e66c2f7e12de9ad97ce56888
CERTIFAIGER_VERSION=10.4.1
KISSAT_URL=https://github.com/arminbiere/kissat
KISSAT_COMMIT=8af8e56f174b778aef3aa45af9f739b2a5f492c2

if [ "$#" -ne 1 ]; then
  echo "使い方: $0 DIR" >&2
  exit 2
fi
dir=$1
if [ -e "$dir" ]; then
  echo "build-proof-tools: $dir は既にあります。新しいディレクトリを指定してください" >&2
  exit 2
fi
for tool in git make cc c++; do
  command -v "$tool" >/dev/null || { echo "build-proof-tools: $tool がありません" >&2; exit 2; }
done
jobs=$( (getconf _NPROCESSORS_ONLN || echo 2) 2>/dev/null )

mkdir -p "$dir"
dir=$(cd "$dir" && pwd)

fetch() {  # name url commit
  git clone --quiet "$2" "$dir/$1"
  git -C "$dir/$1" -c advice.detachedHead=false checkout --quiet "$3"
  local head
  head=$(git -C "$dir/$1" rev-parse HEAD)
  if [ "$head" != "$3" ]; then
    echo "build-proof-tools: $1 が固定版 $3 ではありません（$head）" >&2
    exit 3
  fi
  [ -f "$dir/$1/LICENSE" ] || { echo "build-proof-tools: $1 に LICENSE がありません" >&2; exit 3; }
}

echo "== AIGER tools ($AIGER_COMMIT)"
fetch aiger "$AIGER_URL" "$AIGER_COMMIT"
(cd "$dir/aiger" && ./configure.sh >/dev/null && make -j"$jobs" aigsim aigsplit aigtocnf >/dev/null)

echo "== Certifaiger ($CERTIFAIGER_COMMIT)"
fetch certifaiger "$CERTIFAIGER_URL" "$CERTIFAIGER_COMMIT"
# The fork's one-line build does not work with Apple clang, for two reasons
# (docs/notes/u2a-investigation-2026-12-14.ja.md): -std=c++23 is applied to
# aiger.c as well, so the C library is compiled on its own first; and
# -I ../aiger lets AIGER's file `version` hide the C++ header <version>, so
# only aiger.h is put on the include path.
mkdir -p "$dir/aiger-include" "$dir/certifaiger/bin"
cp "$dir/aiger/aiger.h" "$dir/aiger-include/aiger.h"
cc -O2 -DNDEBUG -c "$dir/aiger/aiger.c" -o "$dir/aiger-include/aiger.o"
c++ -std=c++23 -O2 -DNDEBUG -DVERSION="\"$CERTIFAIGER_VERSION\"" \
  -DGITID="\"$(git -C "$dir/certifaiger" rev-parse --short HEAD)\"" \
  -I "$dir/aiger-include" "$dir/certifaiger/src/certifaiger.cpp" "$dir/aiger-include/aiger.o" \
  -o "$dir/certifaiger/bin/certifaiger"

echo "== Kissat ($KISSAT_COMMIT)"
fetch kissat "$KISSAT_URL" "$KISSAT_COMMIT"
(cd "$dir/kissat" && ./configure >/dev/null && make -j"$jobs" >/dev/null)

echo "== 確認"
for path in certifaiger/bin/certifaiger aiger/aigsim aiger/aigsplit aiger/aigtocnf kissat/build/kissat; do
  [ -x "$dir/$path" ] || { echo "build-proof-tools: $path ができていません" >&2; exit 3; }
  if command -v shasum >/dev/null; then
    printf '%s  %s\n' "$(shasum -a 256 "$dir/$path" | cut -d' ' -f1)" "$path"
  else
    printf '%s  %s\n' "$(sha256sum "$dir/$path" | cut -d' ' -f1)" "$path"
  fi
done
"$dir/kissat/build/kissat" --version
echo "PROOF_TOOLS=$dir"
