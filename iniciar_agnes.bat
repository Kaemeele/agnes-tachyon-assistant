@echo off
cd /d "%~dp0"

powershell -NoProfile -Command "try { $c = New-Object System.Net.Sockets.TcpClient('127.0.0.1', 9881); $c.Close(); exit 0 } catch { exit 1 }"
if %errorlevel% equ 0 goto launch_agnes

start "Agnes F5-TTS Server" /min cmd /c "cd /d "%~dp0" && .venv\Scripts\python.exe tts_server.py"

:wait_port
timeout /t 2 /nobreak >nul
powershell -NoProfile -Command "try { $c = New-Object System.Net.Sockets.TcpClient('127.0.0.1', 9881); $c.Close(); exit 0 } catch { exit 1 }"
if %errorlevel% neq 0 goto wait_port

:launch_agnes
start "" ".venv\Scripts\pythonw.exe" main.py
