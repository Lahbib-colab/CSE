@echo off
rem Mode INTRANET : accessible depuis le reseau local (http://adresse-ip:8080), sans HTTPS.
cd /d "%~dp0"
set CSE_HOST=0.0.0.0
set CSE_PORT=8080
set CSE_SECURE_COOKIES=0
echo Adresse de cet ordinateur sur le reseau :
ipconfig ^| findstr /i "IPv4"
echo Les collegues ouvrent http://ADRESSE-IPV4:8080
py server.py
pause
