#!/bin/bash
# Called only by the transaction-enabled Compose overlay.
set -euo pipefail
umask 077
key=/data/rs-key/internal
if [ ! -s "$key" ]; then
  openssl rand -base64 756 > "$key.tmp"
  mv -f "$key.tmp" "$key"
fi
chown mongodb:mongodb "$key"
chmod 400 "$key"
exec /usr/local/bin/docker-entrypoint.sh mongod --replSet gramRs --keyFile "$key" --bind_ip_all
