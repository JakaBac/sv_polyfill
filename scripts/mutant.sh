#!/bin/bash
# usage: mutant.sh <case dir> <file basename> <sed expression> <tag>
# Copies <case dir>/wrapsrc to <case dir>/mut-<tag>, applies the sed
# expression to one file (must change exactly that file), and runs the
# equivalence check against the original; the check is expected to FAIL.
D=$1; F=$2; E=$3; TAG=$4; R=$(cd "$(dirname "$0")/.." && pwd)
M=$D/mut-$TAG; mkdir -p $M
cp $D/wrapsrc/*.sv $M/
sed -i "$E" $M/$F
if cmp -s $D/wrapsrc/$F $M/$F; then echo "mutant $TAG: sed did not change $F"; exit 2; fi
diff $D/wrapsrc/$F $M/$F | sed 's/^/    /' | cut -c1-160
sed "s#$D/wrapsrc/#$M/#" $D/wrapsrc/files.f | sed "s#$(readlink -f $D)/wrapsrc/#$(readlink -f $M)/#" > $M/files.f
res=$($R/scripts/equiv.sh $D/wrap.f $M/files.f syn_$(cat $D/top) $M/eq)
echo "mutant $TAG: $res" | cut -c1-200
