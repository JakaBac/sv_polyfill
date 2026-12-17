#!/bin/bash
# usage: taxi_corpus.sh <std|pro|none> [tb ...]
#   Polyfills each taxi testbench's sources (target quartus-std-25.1) into
#   work/taxi/<name>/src (<name> = tb path without /tb/, '/' -> '.', e.g.
#   axis.taxi_axis_fifo; many example designs share the tb name fpga_core) and runs analysis & elaboration with the given Quartus
#   (std = polyfilled in Std 25.1, pro = original in Pro 26.1, none = polyfill only).
R=$(cd "$(dirname "$0")/.." && pwd); TAXI=${TAXI:?set TAXI to a checkout of https://github.com/fpganinja/taxi}
PY=${PYTHON:-python3}  # a Python with pyslang installed
Q=$1; shift
TBS=${@:-axis/tb/taxi_axis_adapter axis/tb/taxi_axis_arb_mux axis/tb/taxi_axis_async_fifo axis/tb/taxi_axis_fifo axis/tb/taxi_axis_register axis/tb/taxi_axis_switch dma/tb/taxi_dma_client_axis_sink dma/tb/taxi_dma_if_axi dma/tb/taxi_dma_if_pcie_us dma/tb/taxi_dma_psdpram pcie/tb/taxi_pcie_axil_master pcie/tb/taxi_pcie_msix_axil}
for TB in $TBS; do
  N=$(echo $TB | sed 's#/tb/#/#; s#/#.#g'); W=$R/work/taxi/$N; mkdir -p $W
  mapfile -t L < <($PY -I $R/scripts/taxi_resolve.py $TAXI $TB)
  TOP=${L[0]}
  printf '%s\n' "${L[@]:1}" > $W/orig.f
  echo $TOP > $W/top
  $PY -m sv_polyfill.cli -t quartus-std-25.1 -o $W/src -f $W/orig.f > $W/polyfill.log 2>&1 || { echo "$N polyfill FAILED: $(tail -3 $W/polyfill.log)"; continue; }
  case $Q in
    std) $R/scripts/quartus.sh std $TOP $W/src/files.f $W/std ae | sed "s/^/$N: /" ;;
    pro) $R/scripts/quartus.sh pro $TOP $W/orig.f $W/pro ae | sed "s/^/$N: /" ;;
    none) echo "$N polyfill ok: $(tail -1 $W/polyfill.log)" ;;
  esac
done
