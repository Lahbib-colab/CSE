#!/bin/sh
# Mode INTERNET : le serveur n'écoute que sur cet ordinateur ; un tunnel ou reverse proxy HTTPS le publie.
# Exemple de tunnel gratuit (autre terminal) :  cloudflared tunnel --url http://localhost:8080
cd "$(dirname "$0")"
export CSE_HOST=127.0.0.1 CSE_PORT="${CSE_PORT:-8080}" CSE_SECURE_COOKIES=1
echo "Serveur local : http://127.0.0.1:$CSE_PORT  (à publier en HTTPS, voir GUIDE-INSTALLATION.md)"
exec python3 server.py
