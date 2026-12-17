#!/bin/bash
# usage: equiv.sh <gold.f> <gate.f> <top> <workdir> [seq]
# Formal equivalence of two SystemVerilog file sets (same top) with Yosys +
# yosys-slang: per side read_slang, prep -flatten, memory_map, opt_clean;
# then equiv_make / equiv_simple / equiv_induct / equiv_status -assert.
GOLD=$(readlink -f $1); GATE=$(readlink -f $2); TOP=$3; D=$4; SEQ=${5:-5}
# yosys with the slang plugin from PATH, or from $OSS_CAD_SUITE/bin;
# $SLANG_ARGS: extra read_slang options (e.g. --unroll-limit=100000)
[ -n "$OSS_CAD_SUITE" ] && export PATH=$OSS_CAD_SUITE/bin:$PATH
mkdir -p $D && cd $D || exit 1
cat > eq.ys <<EOT
read_slang -F $GOLD --top $TOP $SLANG_ARGS
prep -flatten -top $TOP
memory_map
opt_clean
rename $TOP gold
design -stash gold
read_slang -F $GATE --top $TOP $SLANG_ARGS
prep -flatten -top $TOP
memory_map
opt_clean
rename $TOP gate
design -stash gate
design -copy-from gold -as gold gold
design -copy-from gate -as gate gate
equiv_make gold gate equiv
hierarchy -top equiv
async2sync
equiv_simple -seq $SEQ
equiv_induct -seq $SEQ
equiv_status -assert
EOT
start=$(date +%s)
timeout 7200 yosys -m slang -q -l eq.log eq.ys > /dev/null 2>&1
rc=$?
t=$(( $(date +%s) - start ))
st=$(grep -E "Found [0-9]+ \\\$equiv cells|Of those cells|unproven" eq.log | tr -s ' ' | tr '\n' ' ')
if [ $rc = 0 ]; then echo "PASS ${t}s $st"; else echo "FAIL rc=$rc ${t}s $st $(grep -m1 -i 'error' eq.log | cut -c1-200)"; fi
