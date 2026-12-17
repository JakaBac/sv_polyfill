#!/bin/bash
# usage: quartus.sh <std|pro> <top> <files.f> <workdir> [ae|syn]
#   ae  = analysis & elaboration (default), syn = full synthesis
# Prints one result line; full log in <workdir>/run.log.
# Device: $QUARTUS_FAMILY (required) and $QUARTUS_DEVICE (optional, default AUTO).
T=$1; TOP=$2; FL=$(readlink -f "$3"); D=$4; MODE=${5:-ae}
: "${QUARTUS_FAMILY:?set QUARTUS_FAMILY to a device family supported by this Quartus edition}"
mkdir -p "$D" && cd "$D" || exit 1
{ echo "set_global_assignment -name FAMILY \"$QUARTUS_FAMILY\""; echo "set_global_assignment -name DEVICE ${QUARTUS_DEVICE:-AUTO}"; } > $TOP.qsf
if [ "$T" = std ]; then
  # $QUARTUS_STD = Quartus Std 25.1 .../quartus dir (else from PATH)
  [ -n "$QUARTUS_STD" ] && export PATH=$QUARTUS_STD/bin:$PATH
else
  # $QUARTUS_PRO = Quartus Pro .../quartus dir (else from PATH)
  [ -n "$QUARTUS_PRO" ] && export PATH=$QUARTUS_PRO/bin:$PATH
fi
echo "set_global_assignment -name TOP_LEVEL_ENTITY $TOP" >> $TOP.qsf
while read -r f; do [ -n "$f" ] && echo "set_global_assignment -name SYSTEMVERILOG_FILE $f" >> $TOP.qsf; done < "$FL"
echo "PROJECT_REVISION = \"$TOP\"" > $TOP.qpf
A=""; [ "$MODE" = ae ] && A="--analysis_and_elaboration"
if [ "$T" = std ]; then timeout 3600 quartus_map $TOP $A > run.log 2>&1; else timeout 3600 quartus_syn $TOP $A > run.log 2>&1; fi
rc=$?
e=$(grep -cE "^Error \(" run.log)
echo "$T $TOP rc=$rc errors=$e $(grep -m1 -E '^Error \(' run.log | cut -c1-220)"
