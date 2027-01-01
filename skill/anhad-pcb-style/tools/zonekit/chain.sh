#!/bin/bash
# chain.sh IN.kicad_pcb OUTDIR [SPEC.json] : tangent, pools, tangent round the vias, voronoi. Result OUTDIR/4_finished.kicad_pcb
set -e; D=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd); I=$1; O=$2; S=${3:+--spec $3}; [ -n "$O" ] || { sed -n 2p "$0"; exit 1; }; mkdir -p "$O"
Z() { c=$1; i=$2; o=$3; shift 3; echo "== $c -> $o"; python3 "$D/../zonekit.py" "$c" "$i" -o "$O/$o.kicad_pcb" $S "$@"; }
Z tangent "$I" 1_tangent
Z pools "$O/1_tangent.kicad_pcb" 2_pools
Z tangent "$O/2_pools.kicad_pcb" 3_tangent_vias --set vias=true
Z voronoi "$O/3_tangent_vias.kicad_pcb" 4_finished
