#!/usr/bin/env bash
# Run inside the EC2 SSM shell as root. No secrets or full docker inspect.
set -euo pipefail
echo "=== Host resource snapshot ==="
uptime
free -m
df -h /opt/ledgerworks
echo "=== LedgerWorks container CPU and memory ==="
mapfile -t containers < <(docker ps --filter label=com.docker.compose.project=ledgerworks-cloud --format '{{.Names}}')
if (( ${#containers[@]} == 0 )); then
    echo "No running LedgerWorks containers"; exit 1
fi
docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.MemPerc}}' "${containers[@]}"
echo "=== System availability ==="
curl -fsS --max-time 10 http://127.0.0.1:8080/health/ready
echo
