@echo off
rem Mode INTERNET : ecoute en local uniquement ; un tunnel ou reverse proxy HTTPS le publie.
rem Exemple (autre fenetre) : cloudflared tunnel --url http://localhost:8080
cd /d "%~dp0"
set CSE_HOST=127.0.0.1
set CSE_PORT=8080
set CSE_SECURE_COOKIES=1
py server.py
pause
