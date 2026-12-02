#!/usr/bin/env bash
# Start (or restart) the SIE CPU server on the VM. Bound to the VM's localhost only;
# reach it from your laptop with scripts/vm/tunnel.sh. Usage: scripts/vm/start_sie.sh [ssh-alias]
set -euo pipefail
VM="${1:-${WOW_VM:-deskline-01}}"
IMAGE="ghcr.io/superlinked/sie-server:latest-cpu-default"
ssh "$VM" bash -s <<REMOTE
set -euo pipefail
docker rm -f sie >/dev/null 2>&1 || true
docker run -d --name sie --restart unless-stopped \
  -p 127.0.0.1:8090:8080 --memory 24g \
  -v sie-hf-cache:/app/.cache/huggingface \
  "$IMAGE" >/dev/null
for i in \$(seq 1 60); do curl -sf http://127.0.0.1:8090/readyz >/dev/null && { echo "SIE ready on $VM:127.0.0.1:8090"; exit 0; }; sleep 2; done
echo "SIE did not become ready; see: ssh $VM docker logs sie" >&2; exit 1
REMOTE
