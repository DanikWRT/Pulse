@echo off
cd /d "%~dp0"
python -B -c "import urllib.request as u;u.urlopen('http://127.0.0.1:8767/feed',timeout=2)" 2>nul
if not errorlevel 1 goto ready
start "Ritm" /min python -B ritm.py
timeout /t 3 /nobreak >nul
:ready
start "" http://127.0.0.1:8767/
