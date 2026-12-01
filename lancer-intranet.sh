#!/bin/sh
# Mode INTRANET : accessible depuis le réseau local (http://<adresse-ip>:8080), sans HTTPS.
cd "$(dirname "$0")"
export CSE_HOST=0.0.0.0 CSE_PORT="${CSE_PORT:-8080}" CSE_SECURE_COOKIES=0
IP=$(hostname -I 2>/dev/null | awk '{print $1}')
echo "Intranet : http://${IP:-<adresse-ip-de-cet-ordinateur>}:$CSE_PORT"
exec python3 server.py
