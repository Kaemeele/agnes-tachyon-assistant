@echo off
cd /d "%~dp0"

powershell -NoProfile -Command "try { $c = New-Object System.Net.Sockets.TcpClient('127.0.0.1', 9880); $c.Close(); exit 0 } catch { exit 1 }"
if %errorlevel% equ 0 goto launch_agnes

start "GPT-SoVITS API" /min cmd /c "cd /d C:\GPT-SoVITS && runtime\python.exe api_v2.py -a 0.0.0.0 -p 9880 -c GPT_SoVITS/configs/tts_infer.yaml"

:wait_port
timeout /t 2 /nobreak >nul
powershell -NoProfile -Command "try { $c = New-Object System.Net.Sockets.TcpClient('127.0.0.1', 9880); $c.Close(); exit 0 } catch { exit 1 }"
if %errorlevel% neq 0 goto wait_port

:launch_agnes
start "" ".venv\Scripts\pythonw.exe" main.py
