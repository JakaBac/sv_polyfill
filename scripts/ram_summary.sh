#!/bin/bash
# usage: ram_summary.sh <quartus project dir>  -> "<ram> <type> <depth>x<width>" per inferred RAM
R=$(ls $1/*.map.rpt $1/output_files/*.syn.rpt $1/*.syn.rpt 2>/dev/null | head -1)
awk '/; .*RAM Summary/{f=1} f' "$R" | grep -E "ALTDPRAM_INSTANCE|ALTSYNCRAM|auto_generated" | grep -E "; (MLAB|M20K|M10K|AUTO) " \
 | awk -F';' '{n=$2; gsub(/ /,"",n); sub(/\|[a-z_0-9]*:auto_generated.*/,"",n); sub(/.*\|/,"",n); gsub(/ /,"",$3);gsub(/ /,"",$5);gsub(/ /,"",$6); print n, $3, $5"x"$6}' | sort
