#!/usr/bin/env bash
# Forward the VM's SIE server to http://127.0.0.1:8090 on this machine (background, idempotent).
# Then: export SIE_BASE_URL=http://127.0.0.1:8090   Stop: scripts/vm/tunnel.sh stop
set -euo pipefail
VM="${WOW_VM:-deskline-01}"
SOCK="/tmp/wow-sie-tunnel-$VM.sock"
if [[ "${1:-}" == "stop" ]]; then ssh -S "$SOCK" -O exit "$VM" 2>/dev/null || true; exit 0; fi
if ssh -S "$SOCK" -O check "$VM" 2>/dev/null; then echo "tunnel already up"; exit 0; fi
ssh -fNM -S "$SOCK" -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -L 127.0.0.1:8090:127.0.0.1:8090 "$VM"
curl -sf http://127.0.0.1:8090/readyz >/dev/null && echo "tunnel up: SIE at http://127.0.0.1:8090"
