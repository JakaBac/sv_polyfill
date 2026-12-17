#!/bin/bash
# usage: variant.sh <case dir> <tag> [-G NAME=VALUE ...]
# Equivalence check of one parameter variant: generates the wrapper with the
# given overrides, polyfills, runs equiv.sh.  Results in <case dir>/var-<tag>.
D=$(readlink -f $1); TAG=$2; shift 2; R=$(cd "$(dirname "$0")/.." && pwd)
PY=${PYTHON:-python3}  # a Python with pyslang installed
TOP=$(cat $D/top); V=$D/var-$TAG; mkdir -p $V
$PY $R/scripts/mkwrap.py $D/orig.f $V/syn_$TOP.sv "$@" > /dev/null || { echo "$TAG: mkwrap failed"; exit 1; }
{ echo $V/syn_$TOP.sv; tail -n +2 $D/orig.f; } > $V/wrap.f
(cd $R && $PY -m sv_polyfill.cli -t quartus-std-25.1 -o $V/src -f $V/wrap.f > /dev/null) || { echo "$TAG: polyfill failed"; exit 1; }
echo "$(basename $D) [$TAG $*]: $($R/scripts/equiv.sh $V/wrap.f $V/src/files.f syn_$TOP $V/eq)" | cut -c1-260
